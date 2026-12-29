"""Trace the citation graph out from the keep-pile: the survey's expansion step.

  backward: papers the sources CITE      (their references → foundations)
  forward:  papers that CITE the sources (who built on them → latest progress)

  python3 trace.py DIR --direction both            # from all keep-pile papers
  python3 trace.py DIR --direction forward --from ID1 ID2
  python3 trace.py DIR --direction backward --limit 200

Prints a SATURATION metric: of the papers this trace surfaced, the fraction
already in the graph. High saturation (new traces keep pointing back to papers
you've already seen) is the signal to stop expanding: you've found the core.

New candidates land as pass 0 (untriaged) for the next Pass-1 sweep. Edges are
recorded both ways so worksheet.py can rank candidates by how many keep-pile
papers connect to them (co-citation).

S2 often has no references yet for a fresh arXiv preprint (referenceCount 0).
For such a source, backward tracing falls back to the bibliography of its
arXiv HTML page (cached in DIR/.cache): arXiv ids found there resolve through
/paper/batch, the other entries through a title match that must be >= 0.9
similar. The summary counts the sources that had no references either way.

A source that arXiv did not answer for is marked as traced too, so that the survey
can converge on a machine that arXiv never answers; the summary ends with the
command that asks again.

A run goes on record as a round if it is evidence of how much is still unseen: a source
was traced for the first time and answered for, or a new citation came up.
"""

from __future__ import annotations

import argparse
import html
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast
from urllib.error import HTTPError

from folder import (
    DIRECTIONS,
    Paper,
    Survey,
    SurveyError,
    normal_title,
    title_similarity,
)
from s2 import NOT_FOUND, S2, S2Error, S2Paper
from world import NO_ANSWER, World, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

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
    agent = {"User-Agent": "paper-survey trace.py (stdlib urllib)"}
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


def arxiv_references(client: S2, page: str) -> list[S2Paper]:
    """S2 records for the bibliography of an arXiv HTML page. Entries that resolve
    to nothing are dropped."""
    bibliography = parse_bibliography(page)
    found = client.batch([f"ARXIV:{b.arxiv}" for b in bibliography if b.arxiv])
    for b in bibliography:
        if b.arxiv or len(normal_title(b.title)) < _TELLING_TITLE:
            continue
        p = client.match(b.title)
        if p and title_similarity(p.get("title") or "", b.title) >= _SAME_TITLE:
            found.append(p)
    return list({p["paperId"]: p for p in found}.values())


def _from_arxiv(
    world: World, client: S2, cache: Path, source: Paper
) -> list[S2Paper] | None:
    """What a paper cites, from its arXiv page: [] when it has none, None when arXiv
    did not answer."""
    page = fetch_arxiv_html(world, source.arxiv, cache) if source.arxiv else ""
    if page is None:
        return None
    found = arxiv_references(client, page)
    if found:
        warn(
            f"      no S2 references; {len(found)} from the arXiv HTML bibliography",
        )
    return found


def _sources(survey: Survey, tokens: Sequence[str]) -> list[Paper]:
    """The papers named, each once, or every keep when none are."""
    if not tokens:
        return sorted(survey.decided("keep"), key=lambda p: p.id)
    named: dict[str, Paper] = {}
    for token in tokens:
        try:
            paper = survey.find(token)
        except SurveyError as e:
            warn(f"warning: {e}, skipped")
        else:
            named[paper.id] = paper
    return list(named.values())


class _Args(Protocol):
    dir: str
    direction: str
    sources: list[str]
    limit: int
    force: bool
    max_cite: int


def say_unanswered(d: str, sources: Sequence[Paper]) -> None:
    """Name the sources arXiv did not answer for, and how to ask again. After the
    round nothing in the survey remembers them."""
    if not sources:
        return
    again = ["trace.py", d, "--direction", "backward", "--force", "--from"]
    say(
        f"arXiv did not answer for {len(sources)} source(s) without S2 references:",
        f"{'; '.join(map(_label, sources))}. To ask again, once no round is",
        f"unfinished: `{shlex.join([*again, *(p.id for p in sources)])}`",
    )


def _label(p: Paper) -> str:
    return (p.title or p.id)[:50]


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="backward/forward citation trace")
    _ = ap.add_argument("dir")
    _ = ap.add_argument("--direction", choices=[*DIRECTIONS, "both"], default="both")
    _ = ap.add_argument(
        "--from",
        dest="sources",
        nargs="*",
        default=[],
        help="explicit source paperIds; default = all keep-pile papers",
    )
    _ = ap.add_argument(
        "--limit",
        type=int,
        default=1000,
        help="max references/citations to pull per source paper",
    )
    _ = ap.add_argument(
        "--force",
        action="store_true",
        help="re-trace sources already traced (default: skip them)",
    )
    _ = ap.add_argument(
        "--max-cite",
        type=int,
        default=5000,
        help=(
            "skip tracing FROM any source above this citation count (generic canon "
            "explodes the graph with off-topic papers; consume hubs as down-weighted "
            "features instead). 0 disables."
        ),
    )
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    try:
        survey = Survey.open(Path(args.dir), world)
    except SurveyError as e:
        warn(str(e))
        return 1
    sources = _sources(survey, args.sources)
    if not sources:
        warn(
            "no source papers (keep-pile empty and no --from given).",
            "Triage some papers to decision=keep first.",
        )
        return 1

    ways = [w for w in DIRECTIONS if args.direction in (w, "both")]
    # Hub guard: never expand FROM generic canon, whose huge citer pool is off-topic
    # and pollutes the graph. Consume hubs as down-weighted features (worksheet IDF
    # ranking) instead. (Inciteful degree-cap idiom.)
    hubs = [
        p.id
        for p in sources
        if args.max_cite and p.cites > args.max_cite and not args.force
    ]
    survey.skip_hubs(hubs)
    done = survey.open_round.traced  # by a run that was cut short
    skipped = 0  # sources traced in an earlier round, nothing left to do
    client = S2(world, survey.files.cache)
    warn(
        f"tracing {args.direction} from {len(sources)} source paper(s)"
        + ("…" if args.force else " (skipping already-traced)…")
    )
    for i, source in enumerate(sources, 1):
        if source.id in hubs:
            warn(
                f"  [{i}/{len(sources)}] SKIP hub ({source.cites}c > {args.max_cite}):",
                f"{_label(source)}  (--force or --max-cite 0 to override)",
            )
            continue
        # What this round already finished is done; what an earlier round traced
        # is skipped unless --force.
        todo = [
            w
            for w in ways
            if (source.id, w) not in done and (args.force or w not in source.traced)
        ]
        if not todo:
            skipped += not any((source.id, w) in done for w in ways)
            continue
        title = (source.title or source.id)[:60]
        warn(f"  [{i}/{len(sources)}] {title}  ({'+'.join(todo)})")
        try:
            if "backward" in todo:
                refs = list(client.references(source.id, limit=args.limit))
                if refs:
                    survey.add_trace(source.id, "backward", refs)
                else:
                    found = _from_arxiv(world, client, survey.files.cache, source)
                    survey.add_bibliography(source.id, found)
            if "forward" in todo:
                citers = list(client.citations(source.id, limit=args.limit))
                survey.add_trace(source.id, "forward", citers)
        except S2Error as e:
            warn(f"stopped: {e}")
            so_far = survey.open_round
            say(
                f"round {so_far.number} is unfinished: {so_far.sources} source(s)",
                "traced so far. Re-run to resume; the round is recorded when a run",
                "gets through.",
            )
            say_unanswered(args.dir, so_far.unanswered)
            return 1

    closed = survey.close_round(args.direction, skipped=skipped, hubs=len(hubs))
    if not closed.is_evidence:
        say(
            f"nothing new: {skipped + closed.sources} source(s) traced before,",
            f"{len(hubs)} hub-skipped (>{args.max_cite}c). No round recorded.",
        )
        if closed.unanswered:
            say_unanswered(args.dir, closed.unanswered)
        else:
            say(
                "Tracing a paper again reads the same answers. Add new keeps, or",
                "--max-cite 0 to expand hubs.",
            )
        return 0

    hub_note = f", {len(hubs)} hub(s) skipped (>{args.max_cite}c)" if hubs else ""
    say(
        f"\ntrace done (round {closed.number}): {closed.sources}",
        f"source(s) traced, {skipped} already-traced{hub_note} — {closed.found}",
        f"refs/cites seen, {closed.new} new papers, {closed.new_citations} new edges",
    )
    if closed.without_references:
        none, lost = len(closed.without_references), closed.lost
        names = "; ".join(map(_label, lost[:_TITLES_SHOWN]))
        say(
            f"{none} source(s) had no S2 references: {none - len(lost)}",
            "recovered from the arXiv HTML bibliography,",
            f"{len(lost)} still without backward edges"
            + (f": {names}" if lost else "")
            + (" …" if len(lost) > _TITLES_SHOWN else ""),
        )
    say_unanswered(args.dir, closed.unanswered)
    say(
        f"raw-paper saturation = {closed.saturation} (secondary — inflated by",
        "off-topic tails). The real stop signal is NEW KEEPS this round:",
    )
    say(
        f"next: triage → then `store.py stats {args.dir}` shows new-keeps-by-round.",
        "STOP when a traced round adds 0 new keeps (Wohlin).",
        f"`worksheet.py {args.dir} --frontier` to triage the",
        f"{len(survey.frontier)} untriaged.",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
