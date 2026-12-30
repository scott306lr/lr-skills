"""What papers cite that S2 has no references for.

Crossref is asked first, and arXiv for the papers it has no list of. Crossref sends the
lists of forty papers in one request, and most of their entries have a DOI, by which S2
sends five hundred papers in one. arXiv wants 3 s between two pages, a page is one
paper, and S2 has to be asked for most entries by title, one request each. Its lists are
the more complete ones, as every entry has a title. But hardly a paper is in both: of
225 without a list in three surveys 188 had a DOI and none was on arXiv (seen
2026-12-29).

An entry becomes a paper by its DOI or arXiv id, or by its title when a paper of the
survey has that. What Crossref and arXiv answered is kept in the folder."""

from __future__ import annotations

import hashlib
import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Protocol, TypedDict, cast
from urllib.error import HTTPError

from paper_survey.folder import Answer
from paper_survey.s2 import MALFORMED, NOT_FOUND
from paper_survey.service import Service, UnansweredError
from paper_survey.titles import TELLING_TITLE, normal_title
from paper_survey.world import NO_ANSWER, USER_AGENT, save_text, saved_json, warn

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

    from paper_survey.folder import Survey
    from paper_survey.papers import ListState, Paper
    from paper_survey.s2 import S2, S2Paper
    from paper_survey.world import World

_ARXIV_ID = re.compile(
    r"(?:arxiv[:.]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", re.IGNORECASE
)
# An entry is worth a request to S2 when its title has so many letters and digits.
_WORTH_ASKING = 16


@dataclass(frozen=True)
class _Reference:
    """One entry of a reference list. What it does not state is ""."""

    title: str
    ident: str  # as S2 takes it, "DOI:..." or "ARXIV:..."


# By the id of the paper. None when the service did not answer for it.
_Lists = dict[str, "list[_Reference] | None"]


class _Source(Protocol):
    """A service that has reference lists."""

    name: ClassVar[ListState]
    # Whether S2 is asked for an entry without an id by its title.
    asks_titles: ClassVar[bool]

    def lists(self, papers: Sequence[Paper]) -> Iterator[_Lists]:
        """The lists of those of these papers that the service may have, each once. One
        that it does not have is empty. What comes at a time is looked up in S2 at once
        and entered, so give all that few requests bring together, and what takes long
        for each paper one by one."""
        ...


def bibliographies(
    papers: Sequence[Paper], survey: Survey, world: World, client: S2
) -> Iterator[list[Answer]]:
    """What each of these papers cites, S2 having no references for them. Enter the
    answers before taking the next, which go by the titles that the survey then has."""
    left = {paper.id: paper for paper in papers}
    unanswered: set[str] = set()
    # The lists that led to no paper at all, by the first who had one. Another may have
    # one that does.
    fruitless: dict[str, Answer] = {}
    sources: list[_Source] = [
        _Crossref(world, survey.files.cache),
        _Arxiv(world, survey.files.cache),
    ]
    for source in sources:
        for lists in source.lists(list(left.values())):
            unanswered |= {pid for pid, entries in lists.items() if entries is None}
            known = {pid: entries for pid, entries in lists.items() if entries}
            answers: list[Answer] = []
            for answer in _look_up(known, survey, client, source):
                if answer.found or answer.held:
                    answers.append(answer)
                    del left[answer.source]
                else:
                    _ = fruitless.setdefault(answer.source, answer)
            if answers:
                warn(f"  {source.name} had the references of {len(answers)} paper(s)")
                yield answers
    last = [
        Answer(pid, "backward", [], reference_list="unanswered")
        if pid in unanswered
        else fruitless.get(pid, Answer(pid, "backward", [], reference_list="none"))
        for pid in left
    ]
    if last:
        yield last


def _look_up(
    lists: Mapping[str, Sequence[_Reference]],
    survey: Survey,
    client: S2,
    source: _Source,
) -> Iterator[Answer]:
    """What these lists name: S2 records, and the ids of papers that the survey has by
    the same title, which S2 need not be asked for."""
    if not lists:
        return
    idents = [ref.ident for entries in lists.values() for ref in entries if ref.ident]
    records = client.known(list(dict.fromkeys(idents)))
    by_title = {normal_title(p.title): p.id for p in survey.papers.values()}
    # One list may give the DOI of what another names by title alone.
    came = {normal_title(p.get("title") or ""): p for p in records.values()}
    for pid, entries in lists.items():
        found: dict[str, S2Paper] = {}
        held: list[str] = []
        left_out = 0
        for ref in entries:
            title = normal_title(ref.title)
            is_telling = len(title) >= TELLING_TITLE
            record = records.get(ref.ident)
            if not record and is_telling:
                record = came.get(title)
            if not record and is_telling and title in by_title:
                held.append(by_title[title])
                continue
            is_worth_it = source.asks_titles and len(title) >= _WORTH_ASKING
            if not (record or ref.ident) and is_worth_it:
                record = client.match(ref.title)
            if record:
                found[record["paperId"]] = record
            else:
                left_out += 1
        yield Answer(
            pid,
            "backward",
            list(found.values()),
            reference_list=source.name,
            held=held,
            left_out=left_out,
        )


# -- Crossref ----------------------------------------------------------------
class _Entry(TypedDict, total=False):
    """An entry of a reference list, of what is used here."""

    DOI: str


# "article-title" is no name for a field of a class.
_Titles = TypedDict("_Titles", {"article-title": str, "volume-title": str}, total=False)


class _Work(TypedDict, total=False):
    DOI: str
    reference: list[_Entry]


class _Works(TypedDict, total=False):
    message: dict[str, list[_Work]]


_DOI = re.compile(r"10\.\d{4,9}/\S+")
_TURN = 1.1  # seconds
_TRIES = 4
# So many lists take 200 to 300 KB and up to 6 s, of the 30 that we wait.
_PACK = 40
# The DOIs that arXiv gives are DataCite's, and Crossref does not know them.
_ARXIV_DOI = "10.48550/"


class _Crossref:
    """Crossref, where publishers register their papers, with the reference lists. They
    are open and need no key.

    Without an email in the request we are in its public pool, which allows one request
    for a list of works per second, and one at a time. That is on its pages, and in the
    X-Rate-Limit and X-Concurrency-Limit headers of each answer, read 2026-12-29:
    https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/
    An address would bring the faster pool, and it is not ours to send. Crossref also
    asks to keep answers, to select only the fields that are wanted, and to slow down
    after a 429."""

    name: ClassVar[ListState] = "Crossref"
    # That is a request for each, and four in ten entries have no DOI: a thousand for 80
    # lists. S2 refuses many of them when it is busy.
    asks_titles: ClassVar[bool] = False

    def __init__(self, world: World, cache: Path) -> None:
        self._service: Service = Service(world, "crossref", _TURN, _TRIES, alone=True)
        self._cache: Path = cache

    def lists(self, papers: Sequence[Paper]) -> Iterator[_Lists]:
        dois = {p.id: p.doi.lower() for p in papers if p.doi}
        dois = {pid: d for pid, d in dois.items() if not d.startswith(_ARXIV_DOI)}
        waiting = [
            doi for doi in dict.fromkeys(dois.values()) if self._kept(doi) is None
        ]
        packs = [waiting[i : i + _PACK] for i in range(0, len(waiting), _PACK)]
        while packs:
            pack = packs.pop()
            try:
                self._ask(pack)
            except HTTPError as e:
                if e.code != MALFORMED:
                    warn(f"  Crossref refused to answer: HTTP {e.code}")
                    break
                # One DOI that it cannot read, as with a comma in it, spoils the pack.
                half = len(pack) // 2
                if half:
                    packs += [pack[half:], pack[:half]]
                else:
                    self._keep(pack[0], {})
            except UnansweredError as e:
                warn(f"  no answer from Crossref: {e}")
                break
        yield {pid: self._kept(doi) for pid, doi in dois.items()}

    def _ask(self, dois: Sequence[str]) -> None:
        """Ask for the lists of these papers, and keep them."""
        asked = {
            "filter": ",".join(f"doi:{doi}" for doi in dois),
            "select": "DOI,reference",
            "rows": len(dois),
        }
        address = f"api.crossref.org/works?{urllib.parse.urlencode(asked)}"
        answer = self._service.ask(address, None, {"User-Agent": USER_AGENT})
        works = cast("_Works", answer).get("message", {}).get("items")
        if works is None:
            why = "it sent something else than works"
            raise UnansweredError(why, is_busy=False)
        by_doi = {work.get("DOI", "").lower(): work for work in works}
        for doi in dois:
            self._keep(doi, by_doi.get(doi, {}))

    def _file(self, doi: str) -> Path:
        name = hashlib.sha1(doi.encode(), usedforsecurity=False).hexdigest()
        return self._cache / f"crossref-{name}"  # no .json, as no answer of S2

    def _keep(self, doi: str, work: _Work) -> None:
        """Keep what Crossref has of a paper, which may be nothing."""
        save_text(self._file(doi), json.dumps(work))

    def _kept(self, doi: str) -> list[_Reference] | None:
        """The list of a paper, or None when Crossref did not answer for it yet."""
        work = cast("_Work | None", saved_json(self._file(doi)))
        if work is None:
            return None
        return [_as_reference(entry) for entry in work.get("reference") or []]


def _as_reference(entry: _Entry) -> _Reference:
    titles = cast("_Titles", cast("object", entry))
    title = titles.get("article-title") or titles.get("volume-title") or ""
    doi = _DOI.match(entry.get("DOI", "").strip().lower())
    if doi and not doi.group().startswith(_ARXIV_DOI):
        return _Reference(title, f"DOI:{doi.group()}")
    arxiv = _ARXIV_ID.search(" ".join(map(str, entry.values())))
    return _Reference(title, f"ARXIV:{arxiv.group(1)}" if arxiv else "")


# -- arXiv -------------------------------------------------------------------
_PAUSE = 3  # seconds: it asks automated clients for one request in that time
# After so many pages in a row without an answer the rest is not asked for. One page
# alone may be at fault.
_GIVE_UP = 3
_BIBITEM = re.compile(
    r'<li id="bib\.bib\d+" class="ltx_bibitem[^"]*">(.*?)</li>', re.DOTALL
)
_END_OF_PAGE = "</html>"
_BIBBLOCK = re.compile(r'<span class="ltx_bibblock[^"]*">')


class _Arxiv:
    """The HTML pages that arXiv makes of papers, which end with their bibliography."""

    name: ClassVar[ListState] = "arXiv"
    # Most entries have no id, and there are few such papers.
    asks_titles: ClassVar[bool] = True

    def __init__(self, world: World, cache: Path) -> None:
        self._world: World = world
        self._cache: Path = cache

    def lists(self, papers: Sequence[Paper]) -> Iterator[_Lists]:
        missed = 0
        for paper in papers:
            if paper.arxiv:
                page = self._kept(paper.arxiv)
                if page is None and missed < _GIVE_UP:
                    page = self._ask(paper.arxiv)
                    missed = missed + 1 if page is None else 0
                yield {paper.id: None if page is None else _entries(page)}

    def _file(self, arxiv_id: str) -> Path:
        return self._cache / f"arxiv-html-{arxiv_id.replace('/', '_')}.html"

    def _kept(self, arxiv_id: str) -> str | None:
        """The page of a paper that is in the cache, if there is one."""
        file = self._file(arxiv_id)
        if not file.is_file():
            return None
        page = file.read_text(encoding="utf-8", errors="replace")
        # else half a page, left by a run that was killed
        return page if _END_OF_PAGE in page else None

    def _ask(self, arxiv_id: str) -> str | None:
        """The HTML rendering of a paper; "" when arXiv has none (no LaTeX source, or
        conversion failed), None when it did not answer."""
        self._world.wait(_PAUSE)
        agent = {"User-Agent": USER_AGENT}
        try:
            answer = self._world.fetch(f"arxiv.org/html/{arxiv_id}", None, agent)
        except HTTPError as e:
            return "" if e.code == NOT_FOUND else None
        except NO_ANSWER:
            return None
        page = answer.decode("utf-8", errors="replace")
        if _BIBITEM.search(page):  # a page without a bibliography may gain one later
            save_text(self._file(arxiv_id), page)
        return page


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _entries(page: str) -> list[_Reference]:
    """The entries of a LaTeXML bibliography. The title is the `ltx_bib_title`
    block when the style marks one, else the second block (authors, then title, in
    natbib styles)."""
    out: list[_Reference] = []
    for item in _BIBITEM.finditer(page):
        entry = item.group(1)
        blocks = _BIBBLOCK.split(entry)[1:]
        titled = [b for b in blocks if "ltx_bib_title" in b] or blocks[1:]
        title = _text(titled[0]).rstrip(" .,") if titled else ""
        arxiv = _ARXIV_ID.search(entry)
        if title or arxiv:
            out.append(_Reference(title, f"ARXIV:{arxiv.group(1)}" if arxiv else ""))
    return out
