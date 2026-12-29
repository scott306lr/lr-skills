"""Print the views a human or agent judges papers from.

  python3 worksheet.py DIR --frontier          # untriaged (pass 0), markdown
  python3 worksheet.py DIR --frontier --top 30 # cap the list
  python3 worksheet.py DIR --frontier --compact  # one line per paper
  python3 worksheet.py DIR --discarded --keyword hybrid,deltanet  # after a scope change
  python3 worksheet.py DIR --graph             # foundational/hub papers by co-citation
  python3 worksheet.py DIR --keeps             # the current keep-pile

Every view starts with the survey's target (`store.py init --target`), so a
triage call weighs a paper against what the survey serves, not just its topic.

The frontier is RANKED by an IDF-weighted connection score to the keep-pile
(Adamic/Adar): a candidate connected to your keeps scores higher when the
*shared reference* is rare, and near-zero when it's generic canon (ReAct,
Chain-of-Thought). This stops ubiquitous hubs from dominating the ranking,
the standard bibliometric fix (van Eck & Waltman; Inciteful). `↔N` is the raw
count of connected keeps (shown alongside), `w=` is the IDF-weighted score.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from folder import DEEP_READ, Connection, Paper, Survey, SurveyError
from world import World, say, warn

_SNIPPET = 240


@dataclass(frozen=True)
class TitleFilter:
    """Case-insensitive substrings of a title: any of `include` (when there are
    some), none of `exclude`."""

    include: tuple[str, ...]
    exclude: tuple[str, ...]

    def admits(self, paper: Paper) -> bool:
        return not paper.title_has(self.exclude) and (
            not self.include or paper.title_has(self.include)
        )


def _authors_short(p: Paper) -> str:
    if not p.authors or not p.authors[0]:
        return "?"
    return p.authors[0].split()[-1] + (" et al." if len(p.authors) > 1 else "")


def _row_block(p: Paper, rank: int, tie: Connection) -> str:
    link = p.url
    if p.doi:
        link = f"https://doi.org/{p.doi}"
    if p.arxiv:
        link = f"https://arxiv.org/abs/{p.arxiv}"
    tag = f"w={tie.weight:.2f} · ↔{tie.keeps} keeps · " if tie.keeps else ""
    influential = "?" if p.influential_cites is None else p.influential_cites
    about = " ".join((p.tldr or p.abstract).split()) or "(no abstract/tldr)"
    if len(about) > _SNIPPET:
        about = about[:_SNIPPET] + "…"
    return (
        f"### {rank}. {p.title}\n"
        f"- {_authors_short(p)}, {p.year} · {p.venue or 'preprint'} · "
        f"{tag}{p.cites} cites (infl {influential})\n"
        f"- id `{p.id}` · via {p.found_via or '?'} · {link}\n"
        f"- {about}\n"
    )


def _row_compact(p: Paper, tie: Connection) -> str:
    """`id8|conn|year|cites|title`: store.py set-many reads the id prefix back, so
    a large frontier fits in one screen of output."""
    return f"{p.id[:8]}|{tie.keeps}|{p.year}|{p.cites}|{p.title[:110]}"


def frontier(
    survey: Survey,
    titles: TitleFilter,
    min_conn: int,
    top: int | None,
    *,
    compact: bool,
) -> None:
    ties = survey.connections()
    front = [
        p for p in survey.frontier if titles.admits(p) and ties[p.id].keeps >= min_conn
    ]
    # Rank: IDF-weighted connection score (hub-robust), then raw citation count.
    front.sort(key=lambda p: (-ties[p.id].weight, -p.cites))
    shown = front[: top or None]
    if compact:
        say(
            f"# {len(front)} untriaged (showing {len(shown)}) —",
            "id8|conn|year|cites|title. Decide with: store.py set-many",
            f"{survey.dir} <<< 'id8 REL DECISION [THREAD]'",
        )
        for p in shown:
            say(_row_compact(p, ties[p.id]))
        return
    filters: list[str] = []
    if titles.include:
        filters.append(f"keyword={','.join(titles.include)}")
    if titles.exclude:
        filters.append(f"exclude={','.join(titles.exclude)}")
    if min_conn:
        filters.append(f"min-conn={min_conn}")
    say(
        f"# Pass-1 triage worksheet — {len(front)} untriaged"
        + (f" [{'; '.join(filters)}]" if filters else ""),
        f"(showing {len(shown)})\n",
    )
    say("Ranked by IDF-weighted connection to keeps (w=); generic hubs discounted.")
    say("For each: skim title/abstract, set relevance (1-5) + decision. Apply with:")
    say("`store.py set DIR <id> --relevance N --decision D --pass 1`\n")
    for i, p in enumerate(shown, 1):
        say(_row_block(p, i, ties[p.id]))


def discarded(survey: Survey, titles: TitleFilter, top: int | None) -> None:
    """Discarded papers matching a title filter, in --compact form, so a scope
    change (a new thread, a newly relevant architecture) can recover what an
    earlier round judged off-topic. Re-decide with store.py set-many."""
    ties = survey.connections()
    rows = [p for p in survey.decided("discard") if titles.admits(p)]
    rows.sort(key=lambda p: (-ties[p.id].weight, -p.cites))
    shown = rows[: top or None]
    say(
        f"# {len(rows)} discarded paper(s) matching the filter (showing",
        f"{len(shown)}) — id8|conn|year|cites|title. Re-decide with: store.py",
        f"set-many {survey.dir}",
    )
    for p in shown:
        say(_row_compact(p, ties[p.id]))


def graph(survey: Survey, top: int | None) -> None:
    ties = survey.connections()
    # Rank by IDF-weighted score, not raw count: topical hubs rise, canon sinks.
    ranked = sorted(
        (p for p in survey.papers.values() if ties[p.id].keeps),
        key=lambda p: -ties[p.id].weight,
    )
    say(
        "# Graph hubs — IDF-weighted connection to the",
        f"{len(survey.decided('keep'))}-paper keep-pile\n",
    )
    say(
        "High weighted score = shared with a TIGHT cluster of keeps (likely",
        "on-topic foundational). Generic canon (ReAct, CoT) is down-weighted",
        "even when many keeps cite it.\n",
    )
    for p in ranked[: top or None]:
        tie = ties[p.id]
        say(
            f"- w={tie.weight:>4.2f} ↔{tie.keeps:>2} ·",
            f"[{p.decision or 'untriaged':9}] {p.year} · {p.cites:>6}c ·",
            f"{p.title}  `{p.id[:10]}`",
        )


def core(survey: Survey, budget: int) -> None:
    """Suggest the deep-read (Pass-2) shortlist: keeps not yet at pass 2, ranked by
    centrality times relevance. Centrality = IDF-weighted connection to the keep-pile
    (load-bearing in THIS map, not globally famous). The human still sets the final
    set; see the judgment reminders below."""
    ties = survey.connections()
    # Relevance dominates, centrality lifts/breaks ties; the 0.2 floor keeps a
    # high-relevance but graph-isolated keep from vanishing.
    queue = sorted(
        (p for p in survey.decided("keep") if p.reading_pass < DEEP_READ),
        key=lambda p: -(p.relevance or 3) * (0.2 + ties[p.id].weight),
    )
    shown = queue[:budget]
    say(
        f"# Deep-read (Pass-2) shortlist — top {len(shown)} of {len(queue)}",
        "keeps below pass 2, by centrality \u00d7 relevance\n",
    )
    for i, p in enumerate(shown, 1):
        say(
            f"{i:>2}. rel={p.relevance or '-'} · w={ties[p.id].weight:>4.2f} ·",
            f"{p.year} · {p.title}  `{p.id[:10]}`",
        )
    say("\n**Before you fan out readers — judgment the ranking can't do:**")
    say(
        "- **Cover each sub-thread**, not just the top of the list",
        "(one central paper per cluster).",
    )
    say(
        "- **Include the strongest COUNTER-papers**, even if lower-ranked — a",
        "deep-read set of only supporters is confirmation bias.",
    )
    say(
        "- Budget is yours; role sets depth. Then: one reader per sub-thread",
        "(6-10 papers each, reader-prompt.md), full text via arxiv.org/html.",
    )


def keeps(survey: Survey) -> None:
    pile = sorted(
        survey.decided("keep"), key=lambda p: (-(p.relevance or 0), p.reading_pass)
    )
    say(f"# Keep-pile — {len(pile)} papers\n")
    for p in pile:
        say(
            f"- rel={p.relevance or '-'} pass {p.reading_pass} ·",
            f"{p.year} · {p.title}  `{p.id[:10]}`",
        )
    queue = [p for p in pile if p.reading_pass < DEEP_READ]
    if queue:
        say(f"\n## Action queue — {len(queue)} keep(s) not yet deep-read (pass < 2)")
        for p in queue:
            say(f"- {p.title}  `{p.id[:10]}`")


class _Args(Protocol):
    dir: str
    graph: bool
    keeps: bool
    core: bool
    discarded: bool
    top: int | None
    budget: int
    keyword: str
    exclude: str
    min_conn: int
    compact: bool


def _terms(text: str) -> tuple[str, ...]:
    return tuple(x.strip().lower() for x in text.split(",")) if text else ()


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="triage worksheet + graph stats")
    _ = ap.add_argument("dir")
    g = ap.add_mutually_exclusive_group()
    _ = g.add_argument(
        "--frontier", action="store_true", help="untriaged worksheet (default)"
    )
    _ = g.add_argument("--graph", action="store_true", help="hub/foundational papers")
    _ = g.add_argument(
        "--keeps", action="store_true", help="current keep-pile + action queue"
    )
    _ = g.add_argument(
        "--core",
        action="store_true",
        help="deep-read (Pass-2) shortlist by centrality \u00d7 relevance",
    )
    _ = g.add_argument(
        "--discarded",
        action="store_true",
        help="discarded papers matching --keyword/--exclude, compact rows",
    )
    _ = ap.add_argument("--top", type=int, help="cap the number shown")
    _ = ap.add_argument("--budget", type=int, default=10, help="--core: shortlist size")
    _ = ap.add_argument(
        "--keyword",
        default="",
        help=(
            "--frontier/--discarded: comma-separated title include "
            "terms (any-match), e.g. 'repl,kernel,stateful'"
        ),
    )
    _ = ap.add_argument(
        "--exclude",
        default="",
        help=(
            "--frontier/--discarded: comma-separated title exclude "
            "terms, e.g. 'SWE-,benchmark,survey'"
        ),
    )
    _ = ap.add_argument(
        "--min-conn",
        type=int,
        default=0,
        help="frontier only: require ≥N connected keeps",
    )
    _ = ap.add_argument(
        "--compact",
        action="store_true",
        help="frontier only: one 'id8|conn|year|cites|title' line per paper",
    )
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    try:
        survey = Survey.open(Path(args.dir), world)
    except SurveyError as e:
        warn(str(e))
        return 1
    if survey.config.target:
        say(f"# target: {survey.config.target}")
    titles = TitleFilter(_terms(args.keyword), _terms(args.exclude))
    if args.graph:
        graph(survey, args.top)
    elif args.keeps:
        keeps(survey)
    elif args.core:
        core(survey, args.budget)
    elif args.discarded:
        discarded(survey, titles, args.top)
    else:
        frontier(survey, titles, args.min_conn, args.top, compact=args.compact)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
