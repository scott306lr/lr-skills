"""What papers cite that S2 has no references for: from the bibliography of their
arXiv HTML page (kept in the folder).

An entry of a bibliography becomes a paper by its arXiv id, all of them in one request
to S2; a title that a paper of the survey has is that paper; and S2 is asked for the
other titles, one by one."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.error import HTTPError

from paper_survey.folder import Answer
from paper_survey.s2 import NOT_FOUND
from paper_survey.titles import normal_title
from paper_survey.world import NO_ANSWER, save_text, warn

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

    from paper_survey.folder import ListState, Paper, Survey
    from paper_survey.s2 import S2, S2Paper
    from paper_survey.world import World

_BIBITEM = re.compile(
    r'<li id="bib\.bib\d+" class="ltx_bibitem[^"]*">(.*?)</li>', re.DOTALL
)
_END_OF_PAGE = "</html>"
_BIBBLOCK = re.compile(r'<span class="ltx_bibblock[^"]*">')
_ARXIV_ID = re.compile(
    r"(?:arxiv[:.]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", re.IGNORECASE
)
# arXiv asks automated clients for at most one request per 3 s.
_ARXIV_PAUSE = 3
# An entry of a bibliography is worth a request to S2 when its title has so many letters
# and digits.
_WORTH_ASKING = 16


@dataclass(frozen=True)
class Reference:
    """One entry of a bibliography. What it does not state is ""."""

    title: str
    arxiv: str


def _arxiv_page(world: World, arxiv_id: str, cache: Path) -> str | None:
    """The arXiv HTML rendering of a paper, cached on disk; "" when arXiv has
    none (no LaTeX source, or conversion failed), None when it did not answer."""
    cached = cache / f"arxiv-html-{arxiv_id.replace('/', '_')}.html"
    if cached.is_file():
        page = cached.read_text(encoding="utf-8", errors="replace")
        if _END_OF_PAGE in page:  # else half a page, left by a run that was killed
            return page
    world.wait(_ARXIV_PAUSE)
    agent = {"User-Agent": "paper-survey (Python urllib)"}
    try:
        answer = world.fetch(f"arxiv.org/html/{arxiv_id}", None, agent)
    except HTTPError as e:
        return "" if e.code == NOT_FOUND else None
    except NO_ANSWER:
        return None
    page = answer.decode("utf-8", errors="replace")
    if _BIBITEM.search(page):  # a page without a bibliography may gain one later
        save_text(cached, page)
    return page


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _entries(page: str) -> list[Reference]:
    """The entries of a LaTeXML bibliography. The title is the `ltx_bib_title`
    block when the style marks one, else the second block (authors, then title, in
    natbib styles)."""
    out: list[Reference] = []
    for item in _BIBITEM.finditer(page):
        entry = item.group(1)
        blocks = _BIBBLOCK.split(entry)[1:]
        titled = [b for b in blocks if "ltx_bib_title" in b] or blocks[1:]
        title = _text(titled[0]).rstrip(" .,") if titled else ""
        arxiv = _ARXIV_ID.search(entry)
        if title or arxiv:
            out.append(Reference(title, arxiv.group(1) if arxiv else ""))
    return out


def _listed(client: S2, survey: Survey, page: str) -> tuple[list[S2Paper], list[str]]:
    """What the bibliography of an arXiv HTML page names: S2 records, and the ids of
    papers that the survey has by the same title, which S2 need not be asked for.
    Entries that resolve to nothing are dropped."""
    by_title = {normal_title(p.title): p.id for p in survey.papers.values()}
    bibliography = _entries(page)
    found = client.batch([f"ARXIV:{b.arxiv}" for b in bibliography if b.arxiv])
    held: list[str] = []
    for b in bibliography:
        title = normal_title(b.title)
        if b.arxiv or len(title) < _WORTH_ASKING:
            continue
        if title in by_title:
            held.append(by_title[title])
            continue
        if p := client.match(b.title):
            found.append(p)
    return list({p["paperId"]: p for p in found}.values()), held


def bibliographies(
    papers: Sequence[Paper], survey: Survey, world: World, client: S2
) -> Iterator[Answer]:
    """What each of these papers cites, S2 having no references for them. Enter each
    answer before taking the next, which goes by the titles that the survey then has."""
    for paper in papers:
        state: ListState = "none"
        found: list[S2Paper] = []
        held: list[str] = []
        page = ""
        if paper.arxiv:
            page = _arxiv_page(world, paper.arxiv, survey.files.cache)
        if page is None:
            state = "unanswered"
        elif page:
            found, held = _listed(client, survey, page)
        if found or held:
            state = "arXiv"
            warn(
                f"  {len(found) + len(held)} references from the arXiv page of:",
                paper.title,
            )
        yield Answer(paper.id, "backward", found, state, held)
