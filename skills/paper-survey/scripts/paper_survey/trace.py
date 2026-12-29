"""Trace the citations of papers: the step that widens the survey.

  backward: papers the sources CITE      (their references: foundations)
  forward:  papers that CITE the sources (who built on them: latest progress)

What it finds waits on the frontier for triage. Citations are recorded both ways, so
that candidates can be ranked by how many papers in the survey they are tied to.

S2 often has no references yet for a fresh arXiv preprint (referenceCount 0).
For such a source, backward tracing falls back to the bibliography of its
arXiv HTML page (cached in the folder): arXiv ids found there resolve through
/paper/batch, a title that a paper of the survey has is that paper, and the
other entries resolve through a title match that must be >= 0.9 similar. The
summary counts the sources that had no references either way.

A source that arXiv did not answer for is marked as traced too, so that the survey
can converge on a machine that arXiv never answers; the summary ends with the
command that asks again.

A run goes on record as a round if it is evidence of how much is still unseen: a source
was traced for the first time and answered for, or a new citation came up.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.error import HTTPError

from paper_survey.folder import (
    DIRECTIONS,
    TO_TRACE,
    Answer,
    Paper,
    Survey,
    SurveyError,
)
from paper_survey.s2 import NOT_FOUND, S2, Links, S2Error, S2Paper
from paper_survey.status import say_search
from paper_survey.titles import normal_title, title_similarity
from paper_survey.world import NO_ANSWER, World, next_step, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from paper_survey.folder import Direction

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
# A title match is S2's guess: it counts from this similarity, and is not asked for
# at all when the title is too short to tell papers apart.
_SAME_TITLE = 0.9
_TELLING_TITLE = 16
_TITLES_SHOWN = 5


@dataclass(frozen=True)
class Reference:
    """One entry of a bibliography. What it does not state is ""."""

    title: str
    arxiv: str


def fetch_arxiv_html(world: World, arxiv_id: str, cache: Path) -> str | None:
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


def parse_bibliography(page: str) -> list[Reference]:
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
    bibliography = parse_bibliography(page)
    found = client.batch([f"ARXIV:{b.arxiv}" for b in bibliography if b.arxiv])
    held: list[str] = []
    for b in bibliography:
        title = normal_title(b.title)
        if b.arxiv or len(title) < _TELLING_TITLE:
            continue
        if title in by_title:
            held.append(by_title[title])
            continue
        p = client.match(b.title)
        if p and title_similarity(p.get("title") or "", b.title) >= _SAME_TITLE:
            found.append(p)
    return list({p["paperId"]: p for p in found}.values()), held


def _bibliography(survey: Survey, world: World, client: S2, source: Paper) -> Answer:
    """What a paper cites from its arXiv page, if it has one."""
    found: list[S2Paper] | None = []
    held: list[str] = []
    if source.arxiv:
        page = fetch_arxiv_html(world, source.arxiv, survey.files.cache)
        if page is None:
            found = None
        else:
            found, held = _listed(client, survey, page)
    if found or held:
        warn(
            f"      no S2 references; {len(found or []) + len(held)} from the arXiv",
            "HTML bibliography",
        )
    return Answer(source.id, "backward", found, from_arxiv=True, held=held)


def _say_unanswered(survey: Survey, sources: Sequence[Paper]) -> None:
    """Name the sources arXiv did not answer for, and how to ask again. After the
    round nothing in the survey remembers them."""
    if sources:
        say(
            f"arXiv did not answer for {len(sources)} paper(s) without S2 references:",
            "; ".join(map(_label, sources)),
        )
        again = ("--direction", "backward", "--from", *(p.id for p in sources))
        say(next_step("asks arXiv again", "trace", survey.dir, *again))


def _links(source: Paper, way: Direction) -> Links:
    if way == "backward":
        return Links(source.id, "references", source.references)
    return Links(source.id, "citations", source.cites)


def _label(p: Paper) -> str:
    return (p.title or p.id)[:50]


def trace(
    survey: Survey,
    world: World,
    direction: Literal["backward", "forward", "both"],
    named: Sequence[str],
    limit: int,
    max_cite: int,
) -> int:
    """Trace the papers `named`, or when none are those of grade TO_TRACE and up that
    were not traced yet. A paper that is named is traced even if it was before, or is a
    hub: cited by more than `max_cite`. At most `limit` papers are entered per source
    and direction. When S2 stops answering its S2Error goes to the caller, and the same
    call then goes on with the round."""
    by_default = sorted(survey.graded(TO_TRACE), key=lambda p: p.id)
    sources = survey.find_all(named) or by_default
    if not sources:
        first = next_step("says what comes before that", "status", survey.dir)
        msg = f"nothing to trace: no paper of grade {TO_TRACE} and up yet\n{first}"
        raise SurveyError(msg)

    ways: list[Direction] = [w for w in DIRECTIONS if direction in (w, "both")]
    # Hub guard: never expand FROM generic canon, whose huge citer pool is off-topic
    # and pollutes the graph. Hubs still count in the ranking, for little. (Inciteful
    # degree-cap idiom.)
    hubs = [p.id for p in sources if p.cites > max_cite and not named]
    survey.skip_hubs(hubs)
    done = survey.open_round.traced  # by a run that was cut short
    skipped = 0  # sources traced in an earlier round, nothing left to do
    # What this round already finished is done; what an earlier round traced is skipped
    # unless it is named.
    todo: dict[str, list[Direction]] = {
        source.id: [
            way
            for way in ways
            if source.id not in hubs
            and (source.id, way) not in done
            and (named or way not in source.traced)
        ]
        for source in sources
    }
    client = S2(world, survey.files.cache)
    answers = client.links(
        [_links(source, way) for source in sources for way in todo[source.id]], limit
    )
    came: dict[Links, list[S2Paper]] = {}
    # What came at once is entered at once, before anything is waited for.
    to_enter: list[Answer] = []

    def enter() -> None:
        if to_enter:
            survey.add_traces(to_enter)
            to_enter.clear()

    warn(f"tracing {direction} from {len(sources)} paper(s)")
    for i, source in enumerate(sources, 1):
        if source.id in hubs:
            warn(
                f"  [{i}/{len(sources)}] skipped, as {source.cites} papers cite it:",
                f"{_label(source)}  (name it to trace it: {survey.short_id(source)})",
            )
            continue
        if not todo[source.id]:
            skipped += not any((source.id, w) in done for w in ways)
            continue
        title = (source.title or source.id)[:60]
        warn(f"  [{i}/{len(sources)}] {title}  ({'+'.join(todo[source.id])})")
        try:
            for way in todo[source.id]:
                links = _links(source, way)
                if links not in came:
                    enter()
                    came = dict(next(answers))
                found = came.pop(links)
                if found or way == "forward":
                    to_enter.append(Answer(source.id, way, found))
                    continue
                if source.arxiv:
                    enter()
                to_enter.append(_bibliography(survey, world, client, source))
        except S2Error:
            so_far = survey.open_round
            say(
                f"round {so_far.number} is unfinished: {so_far.sources} paper(s)",
                "traced so far",
            )
            raise

    enter()
    closed = survey.close_round(direction, skipped=skipped, hubs=len(hubs))
    if not closed.is_evidence:
        say(
            f"nothing new: {skipped + closed.sources} paper(s) traced before,",
            f"{len(hubs)} hub(s) skipped (>{max_cite} cites). No round recorded.",
        )
        if closed.unanswered:
            _say_unanswered(survey, closed.unanswered)
        else:
            say("Tracing a paper again reads the same answers.")
        say_search(survey)
        return 0

    say(
        f"round {closed.number}: {closed.sources} paper(s) traced, {skipped} already",
        f"traced, {len(hubs)} hub(s) skipped (>{max_cite} cites)",
    )
    say(
        f"  {closed.found} citing or cited papers seen, {closed.new} of them new;",
        f"{closed.new_citations} new citations",
    )
    if closed.without_references:
        none, lost = len(closed.without_references), closed.lost
        names = "; ".join(map(_label, lost[:_TITLES_SHOWN]))
        say(
            f"  {none} paper(s) had no S2 references: {none - len(lost)}",
            "recovered from the arXiv HTML bibliography,",
            f"{len(lost)} still without"
            + (f": {names}" if lost else "")
            + (" …" if len(lost) > _TITLES_SHOWN else ""),
        )
    _say_unanswered(survey, closed.unanswered)
    say_search(survey)
    return 0
