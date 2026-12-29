"""Semantic Scholar Graph API client: stdlib only, on-disk cache, backoff.

Key resolution order:
  1. $S2_API_KEY
  2. ~/.config/s2/api_key   (a bare key or a dotenv-style `S2_API_KEY=...` line;
                             whitespace-stripped)
  3. keyless (public endpoint; rate-limited past use for a survey, so `check`
     fails without a key)

Responses are cached under <cache_dir>/<sha1>.json keyed by method+url+body,
so re-runs never refetch. When one request asks for many papers, what it says of
each is kept as the answer to the request for that paper alone. Delete the cache
dir to force a refresh. Only `S2.holding` asks again on another day.

A key that cannot be right is never sent: the first answer that is not in the
cache fails with what is wrong with it. No message ever holds the key.

Rate: S2 gives a key 1 request per second across all endpoints, and may throttle
further "during periods of heavy use" (semanticscholar.org/product/api, read
2026-12-29). That page and its tutorial ask for batch requests, and say nothing of
backoff. The last release notes, of 2024-11, required it to be exponential:
https://github.com/allenai/s2-folks/blob/d68255265f2bd65c1ba0f33e6f1da845cf9b6996/API_RELEASE_NOTES.md
`Service` paces the requests of every process on this machine.

Waiting does not prevent a 429. On 2026-12-29 S2 gave one to 10 of 17 requests that
were 2 to 10 s apart, of every kind and without a Retry-After. So what counts is to
send few: ask for many papers in one request wherever S2 can answer so.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypedDict, cast
from urllib.error import HTTPError

from paper_survey.service import Service, UnansweredError
from paper_survey.titles import same_title
from paper_survey.world import (
    NO_ANSWER,
    PLUGIN,
    World,
    save_text,
    saved_json,
    say,
    warn,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from paper_survey.terms import Terms

ADDRESS = "api.semanticscholar.org/graph/v1"

# Fields we pull for every paper node. Kept in one place so the survey folder
# and every fetch stay in sync.
PAPER_FIELDS = (
    "paperId,title,year,publicationDate,abstract,venue,publicationVenue,citationCount,"
    "referenceCount,influentialCitationCount,authors,externalIds,url,tldr"
)
# The /references and /citations endpoints reject `tldr` (400). Use a
# tldr-free set there; the abstract still comes through for Pass-1 triage.
LINKED_FIELDS = PAPER_FIELDS.replace(",tldr", "")
AUTHOR_FIELDS = "name,affiliations,hIndex,paperCount,url"

# A key allows 1 request per second; be a hair slower.
TURN_SECONDS = 1.1
# Eight attempts back off for up to ~3 minutes in all: S2 was seen to 429 a keyed
# client for longer than the half minute six attempts covered.
MAX_TRIES = 8
# And so many for what a command can do without: nobody should wait minutes for it.
FEW_TRIES = 2
MALFORMED, FORBIDDEN, NOT_FOUND = 400, 403, 404


# The links of many papers in one request. S2 refuses one whose answer would take more
# than 10 MB, and a link takes 2.1 to 2.7 KB (seen 2026-12), so ROOM leaves a third of
# that free. It also returns 9999 citations at most over all papers of a request. It
# does not say so then: the papers after that have none. An answer with fewer has all
# that S2 gives, also for a paper with fewer links than S2 counts, or null for them
# where the publisher withholds the references, as for 8 of 10 papers in some fields.
# The endpoint of such a paper said the same each time (115 of 115, seen 2026-12).
ROOM = 2500
MOST_CITATIONS = 9999
# A count is from when S2 last sent the paper, so leave some room for what came since.
# This also keeps a request to 250 ids, of the 500 allowed.
_GROWTH = 10
# So many records of papers or authors, without links, are not more than 10 MB. So when
# S2 refuses no more than these, it is for their ids.
_NOT_TOO_MUCH = 100
# The ids of papers that one request may have.
_MOST_IDS = 500
# The most cited, and the newest, that `S2.holding` gives: what comes in one answer.
OF_A_KIND = 1000
# The links of one paper come in pages of at most so many.
_PAGE = 1000


# The records S2 sends, named as it names them. A field nobody asked for is
# missing, so read any but paperId with .get().
class S2Author(TypedDict):
    authorId: str | None
    name: str | None


class S2Paper(TypedDict):
    paperId: str
    title: str | None
    year: int | None
    # As 2024-05-03. For an arXiv paper this is the day it was sent in, also once S2
    # knows the printed version. It was of the same `year` for all 428 of 500 papers
    # that had one, and all 258 from arXiv had (seen 2026-12).
    publicationDate: str | None
    abstract: str | None
    venue: str | None
    citationCount: int | None
    referenceCount: int | None
    influentialCitationCount: int | None
    authors: list[S2Author] | None
    externalIds: dict[str, str] | None
    url: str | None
    tldr: dict[str, str] | None


class S2Profile(TypedDict):
    authorId: str | None
    name: str | None
    affiliations: list[str] | None
    hIndex: int | None
    paperCount: int | None
    url: str | None


class _SearchPage(TypedDict, total=False):
    data: list[S2Paper]
    next: int


class _BulkPage(TypedDict, total=False):
    total: int
    token: str | None  # asks for the next page, None when there is none
    data: list[S2Paper]


@dataclass(frozen=True)
class Holding:
    """The papers that hold some terms, or the best known and the newest of them."""

    date: str  # the day on which S2 was asked
    total: int  # as S2 has it, and the lists may not agree with it
    is_all: bool  # whether `most_cited` are all of them, and there are no `newest`
    most_cited: list[S2Paper]
    newest: list[S2Paper]  # the latest date first, and last those without one


class _LinkPage(TypedDict, total=False):
    data: list[dict[str, S2Paper | None]] | None
    next: int


class _Linked(TypedDict, total=False):
    """A paper with its links, or the part of them that was asked for."""

    referenceCount: int | None
    citationCount: int | None
    references: list[S2Paper] | None
    citations: list[S2Paper] | None


@dataclass(frozen=True)
class Links:
    """What a paper cites, or what cites it."""

    paper: str  # its paperId
    way: Literal["references", "citations"]
    count: int  # how many S2 said there are when it last sent the paper; 0 if unknown


# By the way of the links: where S2 says how many there are, and what it calls the paper
# at the other end when it sends them page by page.
_COUNT: dict[str, Literal["referenceCount", "citationCount"]] = {
    "references": "referenceCount",
    "citations": "citationCount",
}
_OTHER_END = {"references": "citedPaper", "citations": "citingPaper"}


class S2Error(RuntimeError):
    """A request without an answer. `code` is the HTTP status when S2 refused this one,
    and None when the next request would fare no better: the retry budget ran out
    (rate limit, network) or the key is wrong."""

    def __init__(self, msg: str, code: int | None = None) -> None:
        super().__init__(msg)
        self.code: int | None = code


# -- the key ---------------------------------------------------------------
KEY_HELP = (
    "\nHow to get a key and where to put it is under "
    f"'Set up your Semantic Scholar key' in\n  {PLUGIN / 'README.md'}"
)
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{20,64}")
_NOT_IN_A_KEY = re.compile(r"[^A-Za-z0-9_-]")
_ASSIGNMENT = re.compile(
    r"""^\s*(?:export\s+)?S2_API_KEY\s*=\s*(['"]?)(.*?)\1\s*$""", re.MULTILINE
)


def key_file(world: World) -> Path:
    return world.home / ".config" / "s2" / "api_key"


def load_api_key(world: World) -> tuple[str, str]:
    """The key and where it came from. The key is "" when there is none."""
    key = world.env.get("S2_API_KEY", "").strip()
    if key:
        return key, "$S2_API_KEY"
    path = key_file(world)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    # Either a bare key or a line a shell could source.
    line = _ASSIGNMENT.search(text)
    return (line.group(2) if line else text).strip(), str(path)


def key_problem(key: str, source: str) -> str | None:
    """Describe why a key cannot be valid, or None if its shape is plausible.
    S2 keys use letters, digits, '-' and '_'; anything else is usually paste debris
    (zsh's '%' no-newline marker, quotes, a trailing 'export ...')."""
    if not key or _KEY_SHAPE.fullmatch(key):
        return None
    bad = sorted({m.group() for m in _NOT_IN_A_KEY.finditer(key)})
    if bad:
        found = f"contains the character(s) {', '.join(map(repr, bad))}"
        return f"key from {source} {found}; S2 keys use only a-z, 0-9, '-' and '_'"
    return f"key from {source} has length {len(key)}; S2 keys are 20-64 characters"


# -- identifiers and requests ---------------------------------------------
_ARXIV_REF = re.compile(
    (
        r"(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/|arxiv:)?"
        r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?$"
    ),
    re.IGNORECASE,
)
_DOI_REF = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$", re.IGNORECASE
)


def paper_ref(ident: str) -> str:
    """The id S2's paper endpoint takes for an arXiv id or URL ('2606.13705',
    'arXiv:2606.13705v2', 'hep-th/9901001', 'https://arxiv.org/abs/…'), a DOI
    or its URL ('10.1000/x', 'doi:10.1000/x', 'https://doi.org/10.1000/x'), or
    anything it already understands (a paperId, 'CorpusId:…', 'ACL:…')."""
    ident = ident.strip()
    m = _ARXIV_REF.match(ident)
    if m:
        return f"ARXIV:{m.group(1)}"
    m = _DOI_REF.match(ident)
    if m:
        return f"DOI:{m.group(1)}"
    return ident


@dataclass(frozen=True)
class _Request:
    path: str
    params: Mapping[str, str | int]
    body: object = None  # to POST; without one it is a GET
    # The day for which its answer counts, "" when it does not change with the days.
    day: str = ""

    @property
    def address(self) -> str:
        return f"{ADDRESS}{self.path}?{urllib.parse.urlencode(self.params)}"

    @property
    def file_name(self) -> str:
        """Where its answer is kept in the cache. The name does not say that the dates
        were asked for, so that the answers from before they were still count."""
        sent = json.dumps(self.body, sort_keys=True) if self.body else ""
        address = self.address.replace("publicationDate%2C", "")
        request = f"{'POST' if self.body else 'GET'} https://{address} {sent}{self.day}"
        name = hashlib.sha1(request.encode(), usedforsecurity=False).hexdigest()
        return f"{name}.json"


def _paper_request(ref: str) -> _Request:
    """What asks for one paper by itself."""
    path = f"/paper/{urllib.parse.quote(ref, safe=':/')}"
    return _Request(path, {"fields": PAPER_FIELDS})


def _phrases(terms: Terms) -> str:
    """These terms in the query language of S2, each as a phrase."""
    return " + ".join(
        '("' + '" | "'.join(thing) + '")'
        for thing in (terms.thing, terms.second)
        if thing
    )


# -- the links of many papers in one request --------------------------------
def _page_request(links: Links, offset: int, limit: int) -> _Request:
    """What asks for links of one paper by itself, from `offset` on."""
    params: dict[str, str | int] = {
        "fields": LINKED_FIELDS,
        "limit": min(limit - offset, _PAGE),
        "offset": offset,
    }
    return _Request(f"/paper/{links.paper}/{links.way}", params)


def _first_page(links: Links, found: Sequence[S2Paper] | None, limit: int) -> _LinkPage:
    """What S2 answers to the first `_page_request` for a paper with all these links,
    or with None when they are withheld."""
    if found is None:
        return {"data": None}
    size = min(limit, _PAGE)
    page: _LinkPage = {"data": [{_OTHER_END[links.way]: p} for p in found[:size]]}
    if len(found) > size:
        page["next"] = size
    return page


def _sent(links: Links, paper: _Linked | None) -> list[S2Paper] | None:
    """The papers at the other end that came with a paper, None if S2 withholds them."""
    return paper.get(links.way) if paper else None


class _Packs:
    """Which links to ask for together, by how many S2 should send. Counts may be wrong
    or missing, so an answer may be cut off or too much. What it lacks then is asked for
    again."""

    def __init__(self, asked: Iterable[Links]) -> None:
        self._waiting: dict[Links, int] = {links: links.count for links in asked}
        self._room: int = ROOM

    def _weight(self, links: Links) -> int:
        return self._waiting[links] + _GROWTH

    def pack(self, first: Links) -> list[Links]:
        """What to ask for in one request, `first` among it. Empty when that has come,
        or is to be asked for by itself: a page would not hold it, nothing fits beside
        it, or S2 did not have the paper."""
        if first not in self._waiting:
            return []
        pack = [first]
        room = self._room - self._weight(first)
        if self._waiting[first] <= _PAGE:
            for links, count in self._waiting.items():
                weight = self._weight(links)
                is_other = links.way == first.way and links != first
                if is_other and count <= _PAGE and weight <= room:
                    pack.append(links)
                    room -= weight
        if len(pack) == 1:
            del self._waiting[first]
            return []
        return pack

    def came(
        self, pack: Sequence[Links], answer: Sequence[_Linked | None]
    ) -> Iterator[tuple[Links, list[S2Paper] | None]]:
        """Those of the pack that came, each with the papers at the other end, or None
        if S2 withholds them. `answer` has what S2 sent for each, None for a paper that
        it does not have, and is empty when it would have been too much."""
        got = sum(len(_sent(*each) or []) for each in zip(pack, answer, strict=False))
        is_cut = not answer or got >= MOST_CITATIONS
        if is_cut:
            # What is missing goes into smaller packs, in the end one by one.
            self._room = sum(map(self._weight, pack)) // 2
        for links, paper in zip(pack, answer, strict=False):
            papers = _sent(links, paper)
            count = (paper.get(_COUNT[links.way]) if paper else None) or 0
            if is_cut and count > len(papers or []):
                self._waiting[links] = count
                continue
            del self._waiting[links]
            if paper:
                yield links, papers


# -- the client ------------------------------------------------------------
class S2:
    def __init__(
        self, world: World, cache_dir: Path | None = None, tries: int = MAX_TRIES
    ) -> None:
        """Without a `cache_dir` nothing is kept. `tries` is as in `Service`."""
        self._world: World = world
        self._tries: int = tries
        self._service: Service = Service(world, "s2", TURN_SECONDS, tries)
        self._cache_dir: Path | None = cache_dir
        self._key: str
        self._key_source: str
        self._key, self._key_source = load_api_key(world)

    def _refusal(self, e: HTTPError, address: str) -> S2Error:
        """The error for an answer that no retry will change."""
        if e.code == FORBIDDEN and self._key:
            msg = f"S2 rejected the API key from {self._key_source} (403).{KEY_HELP}"
            return S2Error(msg)
        msg = f"HTTP {e.code} for https://{address}"
        with contextlib.suppress(*NO_ANSWER):  # its text may be cut off
            msg += f": {e.read().decode(errors='replace')[:200]}"
        return S2Error(msg, code=e.code)

    def _busy_advice(self) -> str:
        """What to do when S2 refuses every request for now."""
        if self._key:
            return (
                "It is busy, and nothing is wrong with your key: a wrong one gets a "
                "403. Run this again later."
            )
        return f"It mostly is too busy for those without a key.{KEY_HELP}"

    def _kept(self, request: _Request) -> object | None:
        """The answer in the cache, or None when there is none."""
        if not self._cache_dir:
            return None
        return saved_json(self._cache_dir / request.file_name)

    def _keep(self, request: _Request, answer: object) -> None:
        if self._cache_dir:
            save_text(self._cache_dir / request.file_name, json.dumps(answer))

    def _answer(self, request: _Request) -> object:
        """S2's answer, from the cache when it has given one before."""
        answer = self._kept(request)
        if answer is None:
            answer = self._ask(request)
            self._keep(request, answer)
        return answer

    def _ask(self, request: _Request) -> object:
        """S2's answer of now."""
        problem = key_problem(self._key, self._key_source)
        if problem:
            msg = f"{problem}.{KEY_HELP}"
            raise S2Error(msg)
        data = json.dumps(request.body).encode() if request.body else None
        headers = {"Accept": "application/json"}
        if data:
            headers["Content-Type"] = "application/json"
        if self._key:
            headers["x-api-key"] = self._key
        try:
            return self._service.ask(request.address, data, headers)
        except HTTPError as e:
            raise self._refusal(e, request.address) from e
        except UnansweredError as e:
            advice = "See whether this machine is online, then run this again."
            if e.is_busy:
                advice = self._busy_advice()
            msg = (
                f"Semantic Scholar did not answer in {self._tries} tries, the last one "
                f"{e}. {advice}"
            )
            raise S2Error(msg) from e

    def search(self, query: str, limit: int, year: str | None = None) -> list[S2Paper]:
        """Relevance search. `year` accepts S2 ranges like '2019-' or '2018-2022'."""
        out: list[S2Paper] = []
        while len(out) < limit:
            params: dict[str, str | int] = {
                "query": query,
                "limit": min(limit - len(out), 100),
                "offset": len(out),
                "fields": PAPER_FIELDS,
            }
            if year:
                params["year"] = year
            page = cast("_SearchPage", self._answer(_Request("/paper/search", params)))
            data = page.get("data") or []
            out.extend(data)
            if not page.get("next") or not data:
                break
        return out

    def holding(self, terms: Terms, year: str | None = None) -> Holding:
        """The papers that have these terms in the title or the abstract, up to 1000
        that are cited most and the 1000 newest, in at most two requests. `year` is as
        in `search`. What S2 answered on another day does not count, as it may have
        newer papers since."""
        day = self._world.today()

        def page(sort: str) -> _BulkPage:
            params: dict[str, str | int] = {
                "query": _phrases(terms),
                "sort": f"{sort}:desc",
                "fields": LINKED_FIELDS,  # this endpoint has no tldr either
            }
            if year:
                params["year"] = year
            request = _Request("/paper/search/bulk", params, day=day)
            return cast("_BulkPage", self._answer(request))

        first = page("citationCount")
        most_cited = first.get("data") or []
        is_all = not first.get("token")
        newest = [] if is_all else page("publicationDate").get("data") or []
        return Holding(day, first.get("total") or 0, is_all, most_cited, newest)

    def lookup(self, idents: Sequence[str]) -> list[S2Paper | None]:
        """The record for each arXiv id, DOI or S2 id (see paper_ref), None where S2
        has no such paper. Each is kept as the answer about that id alone, so what is
        asked for beside it next time does not matter."""
        found = self._records(idents, again=True)
        return [found.get(ident) for ident in idents]

    def known(self, idents: Sequence[str]) -> dict[str, S2Paper]:
        """The records of those of these papers that S2 has, by the id asked for. It is
        not asked again for one that it does not have. So this is for ids that nobody
        typed, of which some always lead nowhere."""
        return self._records(idents, again=False)

    def _records(self, idents: Sequence[str], *, again: bool) -> dict[str, S2Paper]:
        """The records that S2 has of these. `again` asks also for those that it did not
        have before, and does not keep that it has none."""
        requests = {ident: _paper_request(paper_ref(ident)) for ident in idents}
        found = {ident: self._kept(request) for ident, request in requests.items()}
        missing = [
            ident
            for ident, record in found.items()
            if record is None or (again and not record)
        ]
        refs = [paper_ref(ident) for ident in missing]
        records = self._batch("/paper/batch", refs, PAPER_FIELDS, _MOST_IDS, self._ask)
        for ident, record in zip(missing, records, strict=True):
            found[ident] = record
            if record or not again:
                self._keep(requests[ident], record or {})
        return {
            ident: cast("S2Paper", record) for ident, record in found.items() if record
        }

    def _batch(
        self,
        path: str,
        ids: Sequence[str],
        fields: str,
        size: int,
        ask: Callable[[_Request], object],
    ) -> Iterator[object]:
        """POST ids `size` at a time, yielding for each its record, or None when S2
        does not know it."""
        for i in range(0, len(ids), size):
            some = ids[i : i + size]
            try:
                answer = ask(_Request(path, {"fields": fields}, {"ids": some}))
            except S2Error as e:
                if e.code != MALFORMED:
                    raise
                if len(some) > _NOT_TOO_MUCH:
                    half = (len(some) + 1) // 2
                    yield from self._batch(path, some, fields, half, ask)
                    continue
                # Of what we send only the ids vary, so S2 can make nothing of them,
                # and will not the next time.
                warn(f"  S2 took none of {len(some)} id(s): {e}")
                answer = [None] * len(some)
            yield from cast("list[object]", answer)

    def batch(self, ids: Sequence[str], fields: str = PAPER_FIELDS) -> list[S2Paper]:
        """Records for many papers at once; ids S2 does not know are dropped."""
        records = self._batch("/paper/batch", ids, fields, _MOST_IDS, self._answer)
        return cast("list[S2Paper]", list(filter(None, records)))

    def dates(self, ids: Sequence[str]) -> Iterator[dict[str, str | None]]:
        """The `publicationDate` of each of these papers by its id, None for one that S2
        has none for or does not have. They come as many at a time as one request
        brings, and are not kept."""
        for start in range(0, len(ids), _MOST_IDS):
            some = ids[start : start + _MOST_IDS]
            records = self._batch(
                "/paper/batch", some, "publicationDate", _MOST_IDS, self._ask
            )
            yield {
                pid: cast("S2Paper", record).get("publicationDate") if record else None
                for pid, record in zip(some, records, strict=True)
            }

    def author_batch(self, ids: Sequence[str]) -> list[S2Profile]:
        """Profiles for many author ids at once; unknown ids are dropped."""
        profiles = self._batch("/author/batch", ids, AUTHOR_FIELDS, 1000, self._answer)
        return cast("list[S2Profile]", list(filter(None, profiles)))

    def match(self, title: str) -> S2Paper | None:
        """The paper with this title, or None. S2 answers with its best guess, which
        may have another title, or with 404 for no match and 400 for a title it cannot
        search."""
        request = _Request(
            "/paper/search/match", {"query": title, "fields": PAPER_FIELDS}
        )
        try:
            page = cast("_SearchPage", self._answer(request))
        except S2Error as e:
            if e.code in (MALFORMED, NOT_FOUND):
                return None
            raise
        for guess in page.get("data") or []:
            if guess.get("paperId") and same_title(guess.get("title") or "", title):
                return guess
        return None

    def links(
        self, asked: Sequence[Links], limit: int
    ) -> Iterator[list[tuple[Links, list[S2Paper]]]]:
        """Each of these links, in the order asked, with up to `limit` papers at the
        other end, in S2's own order. There are none when S2 withholds them or no longer
        has the paper. They come as many at a time as are there before S2 has to be
        asked for the next.

        The links of many papers come in one request where that brings all of them, and
        are kept as the answers to the requests for one paper each. So whatever S2 has
        answered is not asked for again, whichever papers are asked for next."""
        packs = _Packs(
            links for links in asked if self._kept_page(links, limit) is None
        )
        pages: dict[Links, _LinkPage] = {}
        there: list[tuple[Links, list[S2Paper]]] = []
        for links in asked:
            page = pages.pop(links, None) or self._kept_page(links, limit)
            goes_on = page and page.get("next") and limit > _PAGE
            if there and (page is None or goes_on):
                yield there
                there = []
            while pack := packs.pack(links):
                for one, found in packs.came(pack, self._ask_together(pack)):
                    pages[one] = _first_page(one, found, limit)
                    self._keep(_page_request(one, 0, limit), pages[one])
            page = page or pages.pop(links, None)
            there.append((links, self._read(links, limit, page)))
        if there:
            yield there

    def _kept_page(self, links: Links, limit: int) -> _LinkPage | None:
        """The first page of these links, if it is in the cache."""
        return cast("_LinkPage | None", self._kept(_page_request(links, 0, limit)))

    def _ask_together(self, pack: Sequence[Links]) -> list[_Linked | None]:
        """What S2 has of each paper of a pack; nothing at all if that is too much."""
        way = pack[0].way
        fields = [_COUNT[way], *(f"{way}.{name}" for name in LINKED_FIELDS.split(","))]
        ids = [links.paper for links in pack]
        request = _Request("/paper/batch", {"fields": ",".join(fields)}, {"ids": ids})
        try:
            return cast("list[_Linked | None]", self._ask(request))
        except S2Error as e:
            if e.code != MALFORMED:
                raise
            return []

    def _read(self, links: Links, limit: int, page: _LinkPage | None) -> list[S2Paper]:
        """Page through the links of one paper, from the first page if that is here."""
        papers: list[S2Paper] = []
        got = 0
        while got < limit:
            if page is None:
                request = _page_request(links, got, limit)
                try:
                    page = cast("_LinkPage", self._answer(request))
                except S2Error as e:
                    if e.code != NOT_FOUND:
                        raise
                    warn(f"  S2 has no such paper: {e}")
                    break
            rows = page.get("data") or []
            others = (row.get(_OTHER_END[links.way]) for row in rows)
            papers += [p for p in others if p and p.get("paperId")]
            got += len(rows)
            if not rows or not page.get("next"):
                break
            page = None
        return papers


def cached_records(cache_dir: Path) -> Iterator[S2Paper | S2Profile]:
    """Every record of a paper and every profile of an author in the answers cached
    there, whatever request brought it. The same one may come up more than once, with
    different fields."""
    for path in sorted(cache_dir.glob("*.json")):
        answer = saved_json(path)
        rows = [answer]
        if isinstance(answer, list):
            rows = cast("list[object]", answer)
        elif isinstance(answer, dict) and "paperId" not in answer:
            page = cast("dict[str, object]", answer)
            rows = cast("list[object]", page.get("data") or [])
        links = [cast("dict[str, S2Paper]", r) for r in rows if isinstance(r, dict)]
        for link in links:
            itself = cast("S2Paper", cast("object", link))
            for record in (itself, link.get("citedPaper"), link.get("citingPaper")):
                if record and (record.get("paperId") or "authorId" in record):
                    yield record


# -- checking the key --------------------------------------------------------
def check(world: World) -> int:
    """Say whether S2 accepts the key, and if not, why."""
    key, _ = load_api_key(world)
    if not key:
        # A survey makes thousands of requests; the keyless pool answers
        # most of them 429.
        warn(f"FAIL: no S2 API key in $S2_API_KEY or {key_file(world)}.{KEY_HELP}")
        return 1
    try:
        _ = S2(world).search("attention is all you need", limit=1)
    except S2Error as e:
        warn(f"FAIL: {e}")
        return 1
    say("OK: S2 accepts the key")
    return 0
