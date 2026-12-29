"""Set a survey up, record triage, and report where it stands.

CLI:
python3 store.py init        DIR --question "..." [--target "..."] [--query q ...]
                             [--thread ID:NAME[:SUB]] [--thread-keywords ID=kw1,kw2]
                             [--field NAME[:HELP]] [--facet NAME=V1,V2]
                             [--facet-rule NAME=TEXT]
python3 store.py stats       DIR [--k 2] [--provenance]
python3 store.py set         DIR PAPERID [--relevance N] [--decision D] [--pass P]
                             [--thread T]
python3 store.py set-many    DIR < decisions.txt   # lines: ID REL DECISION [THREAD]
python3 store.py discard-rest DIR (--max-conn 1 | --all --reviewed)
                             [--unless-title REGEX] [--dry-run]
python3 store.py dupes       DIR [--merge | --fuzzy [--threshold 0.9]]
python3 store.py merge       DIR KEEP_ID DROP_ID [DROP_ID ...]
python3 store.py list        DIR [--decision D] [--pass P] [--min-relevance N]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import replace
from itertools import takewhile
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from folder import (
    DECISIONS,
    DIRECTIONS,
    PASSES,
    RELEVANCES,
    Config,
    Decision,
    Facet,
    Paper,
    Survey,
    SurveyError,
    Thread,
    Triage,
)
from world import World, say, warn

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


class _Args(Protocol):
    """What the command line gives; each command has its own part of it."""

    cmd: str
    dir: str
    # init
    question: str
    target: str
    query: list[str]
    field: list[str]
    facet: list[str]
    facet_rule: list[str]
    threads: list[str]
    thread_keywords: list[str]
    # stats
    k: int
    provenance: bool
    # set, set-many, list
    paper: str
    relevance: int | None
    decision: Decision | None
    reading_pass: int | None
    thread: str | None
    min_relevance: int | None
    # discard-rest
    max_conn: int | None
    all: bool
    unless_title: str
    dry_run: bool
    reviewed: bool
    # dupes, merge
    merge: bool
    fuzzy: bool
    threshold: float
    keep: str
    drop: list[str]


def _tally(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{k}={n}" for k, n in sorted(counts.items()))


def _row(p: Paper) -> str:
    return (
        f"  [{p.decision or '—':7}] p{p.reading_pass} {p.id[:10]}  {p.year}  {p.title}"
    )


# -- init --------------------------------------------------------------------
def _split(spec: str, mark: str) -> tuple[str, str]:
    name, _, rest = spec.partition(mark)
    return name.strip(), rest.strip()


def _listed(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


def _extended(config: Config, args: _Args) -> Config:
    """`config` with what the flags add to it. A repeated name replaces."""
    fields = dict(config.fields)
    for spec in args.field:
        name, help_text = _split(spec, ":")
        _ = fields.pop(name, None)  # a replaced field moves to the end
        fields[name] = help_text
    facets = dict(config.facets)
    for spec in args.facet:
        name, values = _split(spec, "=")
        facets[name] = replace(facets.get(name, Facet(())), values=_listed(values))
    threads = dict(config.threads)
    for spec in args.threads:
        tid, rest = _split(spec, ":")
        name, sub = _split(rest, ":")
        old = threads.get(tid, Thread(tid))
        threads[tid] = replace(old, name=name or tid, sub=sub)
    errors: list[str] = []
    for spec in args.thread_keywords:
        tid, keywords = _split(spec, "=")
        if tid in threads:
            threads[tid] = replace(threads[tid], keywords=_listed(keywords))
        else:
            problem = f"--thread-keywords {spec!r}: no thread {tid!r}"
            errors.append(f"{problem} (define it with --thread ID:NAME)")
    for spec in args.facet_rule:
        name, rule = _split(spec, "=")
        if name in facets:
            facets[name] = replace(facets[name], rule=rule)
        else:
            problem = f"--facet-rule {spec[:40]!r}: no facet {name!r}"
            errors.append(f"{problem} (define it with --facet NAME=V1,V2)")
    if errors:
        raise SurveyError("\n".join([*errors, "nothing written"]))
    return Config(
        question=args.question or config.question,
        target=args.target or config.target,
        queries=tuple(dict.fromkeys([*config.queries, *args.query])),
        fields=fields,
        facets=facets,
        threads=threads,
    )


def init(args: _Args, world: World) -> int:
    survey = Survey.init(Path(args.dir), world, lambda c: _extended(c, args))
    config = survey.config
    say(f"initialised survey at {args.dir}")
    say(f"  question: {config.question or '(unset)'}")
    if config.target:
        say(f"  target: {config.target}")
    say(f"  seed queries: {list(config.queries)}")
    if config.fields:
        say(f"  survey fields: {list(config.fields)}")
    if config.facets:
        say(
            f"  facets: { {name: list(f.values) for name, f in config.facets.items()} }"
        )
    if config.threads:
        threads = (
            f"{tid}={t.name}" + (f" [{','.join(t.keywords)}]" if t.keywords else "")
            for tid, t in config.threads.items()
        )
        say(f"  threads: {', '.join(threads)}")
    return 0


# -- stats -------------------------------------------------------------------
def _counted_rounds(survey: Survey) -> list[int]:
    """The rounds that are evidence on saturation. One that traced no source
    surfaced nothing, so it is none."""
    return [r.number for r in survey.rounds if r.number is not None and r.sources]


def _saturation(survey: Survey, new_keeps: Counter[int | None], k: int) -> str:
    """The stop rule (Wohlin/SYMBALS): `k` traced rounds in a row without a new
    keep. It counts keeps, not raw papers, which off-topic citation tails inflate.
    A keep that came in later by a search and was never traced is not in the count."""
    rounds = _counted_rounds(survey)
    if not rounds:
        return (
            "convergence signal unavailable: traces predate round-stamping. "
            "New rounds will show new-keeps-by-round."
        )
    waiting = len(survey.frontier)
    if waiting:
        return (
            f"not known yet: {waiting} paper(s) wait to be judged, and any of them may "
            "be a new keep. Triage them, then re-check."
        )
    empty = len(list(takewhile(lambda n: not new_keeps[n], reversed(rounds))))
    untraced = sum(
        not p.is_hub and len(p.traced) < len(DIRECTIONS) for p in survey.decided("keep")
    )
    if empty >= k:
        streak = f"{empty} consecutive traced round(s) added 0 new keeps (k={k})"
        if untraced:
            return (
                f"SATURATED but for {untraced} keep(s) not traced both ways: {streak}. "
                "Trace them, unless you left them out on purpose."
            )
        return f"SATURATED: {streak}. Stop looping; move to deep reads."
    if not empty:
        return (
            "keep looping: last traced round added new keeps. Trace the "
            "newly-added keeps, triage, re-check."
        )
    if untraced:
        return (
            f"converging: {empty}/{k} empty traced round(s). "
            f"Loop {k - empty} more; STOP if it stays 0."
        )
    # The last round added no keeps, so there is nothing new to trace, and tracing the
    # old ones again is no evidence. Only papers from elsewhere can go on from here.
    return (
        f"converging, stalled: {empty}/{k} empty traced round(s) and "
        "no untraced keeps. Either stop here and say in the provenance footer that "
        f"the streak ended at {empty}, or test it: seed a new phrasing, and triage "
        "and trace what it finds."
    )


def _by_round(new_keeps: Counter[int | None]) -> str:
    """New keeps per discovery round (0 = seed), unnumbered ones last."""
    order = sorted(new_keeps, key=lambda n: (n is None, n or 0))
    return ", ".join(f"r{'?' if n is None else n}={new_keeps[n]}" for n in order)


def _must_include(survey: Survey) -> tuple[list[str], list[str]]:
    """The named papers that need a word: those S2 lacks, and those discarded."""
    named = survey.must_include
    absent = [ident for ident, p in named.items() if p is None]
    dropped = [i for i, p in named.items() if p and p.decision == "discard"]
    return absent, dropped


def provenance(survey: Survey, new_keeps: Counter[int | None], k: int) -> str:
    """Markdown block for SUMMARY.md's provenance footer, so the coverage
    numbers come from the store rather than from memory."""
    papers = survey.papers.values()
    decisions = Counter(p.decision or "—" for p in papers)
    passes = Counter(p.reading_pass for p in survey.decided("keep"))
    numbered = new_keeps.copy()
    del numbered[None]
    triage = ", ".join(f"{n} {d}" for d, n in sorted(decisions.items()))
    depth = ", ".join(f"pass {p}: {n}" for p, n in sorted(passes.items()))
    lines = [
        (
            f"- **Store:** `{survey.dir}`: {len(papers)} papers, "
            f"{len(survey.citations)} citation edges."
        ),
        f"- **Seeding:** {len(survey.config.queries)} queries.",
        (
            f"- **Tracing:** {len(_counted_rounds(survey))} counted round(s); "
            f"new keeps by round: {_by_round(numbered)} (stop rule k={k})."
        ),
        f"- **Triage:** {triage}.",
        f"- **Keep-pile depth:** {depth}.",
    ]
    for rule in survey.bulk_discards:
        if not rule.reviewed:
            titles = f" and titles not matching `{rule.unless_title}`"
            covered = (
                f"{rule.count} frontier papers with ≤{rule.max_keeps} keep connections"
                f"{titles if rule.unless_title else ''}"
            )
            note = (
                f"- **Rule-based discard ({rule.date}):** {covered} were discarded "
                "without a per-paper read."
            )
            lines.append(note)
    reviewed = [rule.count for rule in survey.bulk_discards if rule.reviewed]
    if reviewed:
        note = (
            f"- **Title-reviewed bulk discards:** {sum(reviewed)} papers in "
            f"{len(reviewed)} batch(es), read in the compact worksheet and judged "
            "off-topic."
        )
        lines.append(note)
    named = survey.must_include
    if named:
        absent, dropped = _must_include(survey)
        held = len({p.id for p in named.values() if p})
        lines.append(
            f"- **Must-include:** {held + len(absent)} paper(s) named by id"
            + (f"; not in S2: {', '.join(absent)}" if absent else "")
            + (f"; discarded: {', '.join(dropped)}" if dropped else "")
            + "."
        )
    folded = sum(len(p.aliases) for p in papers)
    if folded:
        note = (
            f"- **Duplicates folded:** {folded} S2 record(s) merged into existing "
            "nodes as aliases."
        )
        lines.append(note)
    return "\n".join(lines)


def stats(args: _Args, world: World) -> int:
    survey = Survey.open(Path(args.dir), world)
    papers = survey.papers.values()
    say(f"survey: {args.dir}")
    say(
        f"  papers: {len(papers)}   edges: {len(survey.citations)}  ",
        f"frontier (untriaged): {len(survey.frontier)}",
    )
    say(f"  decision: {_tally(Counter(p.decision or '—' for p in papers))}")
    say(f"  pass:     {_tally(Counter(str(p.reading_pass) for p in papers))}")
    new_keeps = Counter(p.round for p in survey.decided("keep"))
    if new_keeps:
        say(f"  new keeps by round: {_by_round(new_keeps)}")
    if survey.rounds:
        say(f"  ► {_saturation(survey, new_keeps, args.k)}")
        last = survey.rounds[-1]
        say(
            f"  last trace: {last.direction} from {last.sources} src",
            f"→ {last.found} found, {last.new} new raw papers",
            f"(raw-paper saturation {last.saturation} — secondary signal)",
        )
    # Thread keywords mark what is on-thesis now; discards that match them were
    # judged under an earlier, narrower scope and deserve a second look.
    discards = survey.decided("discard")
    for tid, thread in survey.config.threads.items():
        hits = sum(p.title_has(thread.keywords) for p in discards)
        if hits:
            say(
                f"  ► thread {tid} keywords match {hits} discarded paper(s); review",
                f"them: `worksheet.py {args.dir} --discarded",
                f"--keyword {','.join(thread.keywords)}`",
            )
    absent, dropped = _must_include(survey)
    if absent:
        say(
            f"  must-include not in S2: {', '.join(absent)}. Read each outside the",
            "store and name it in the footer.",
        )
    if dropped:
        say(
            f"  ► must-include discarded: {', '.join(dropped)}. Re-triage",
            "(`store.py set`), or say in the footer why it is out.",
        )
    if args.provenance:
        say()
        say(provenance(survey, new_keeps, args.k))
    return 0


# -- triage ------------------------------------------------------------------
def set_one(args: _Args, world: World) -> int:
    survey = Survey.open(Path(args.dir), world)
    paper = survey.get(args.paper)
    if not paper:
        warn(f"no such paper: {args.paper}")
        return 1
    triage = Triage(args.relevance, args.decision, args.reading_pass, args.thread)
    _ = survey.triage([(paper.id, triage)], may_lower_pass=True)
    p = survey.find(paper.id)  # which someone may have merged away meanwhile
    say(
        f"updated {p.id[:12]}…: relevance={p.relevance} decision={p.decision}",
        f"pass={p.reading_pass} thread={p.thread or None}",
    )
    return 0


def _judgement(
    survey: Survey, words: Sequence[str], reading_pass: int
) -> tuple[str, Triage]:
    """What one `ID REL DECISION [THREAD]` line says, and of which paper."""
    match words:
        case [token, relevance, decision, *thread] if len(thread) <= 1:
            pass
        case _:
            msg = f"want 'ID REL DECISION [THREAD]', got {' '.join(words)!r}"
            raise SurveyError(msg)
    paper = survey.find(token)
    if relevance not in map(str, RELEVANCES):
        msg = f"relevance must be 1-5, got {relevance!r}"
        raise SurveyError(msg)
    if decision not in DECISIONS:
        msg = f"decision must be {'|'.join(DECISIONS)}, got {decision!r}"
        raise SurveyError(msg)
    return paper.id, Triage(
        relevance=int(relevance),
        decision=decision,
        reading_pass=reading_pass,
        thread=thread[0] if thread else None,
    )


def set_many(args: _Args, world: World) -> int:
    """Apply a batch of Pass-1 decisions, one per line ('#' starts a comment). A
    bad line aborts the whole batch instead of leaving it half-applied."""
    survey = Survey.open(Path(args.dir), world)
    judgements: list[tuple[str, Triage]] = []
    errors: list[str] = []
    for n, line in enumerate(sys.stdin, 1):
        words = line.partition("#")[0].split()
        if words:
            try:
                judgements.append(_judgement(survey, words, args.reading_pass or 0))
            except SurveyError as e:
                errors.append(f"line {n}: {e}")
    if errors:
        warn("\n".join(errors))
        warn(f"nothing written ({len(errors)} bad line(s))")
        return 1
    _ = survey.triage(judgements)
    tally = _tally(Counter(str(t.decision) for _, t in judgements))
    say(
        f"set {len(judgements)} paper(s): {tally};",
        f"frontier now {len(survey.frontier)}",
    )
    return 0


def discard_rest(args: _Args, world: World) -> int:
    """Discard the low-connection tail of the frontier by rule, or with --all the
    whole remaining frontier after a title read."""
    if args.all and not args.reviewed:
        warn(
            "--all discards the whole frontier, so it needs --reviewed: read every",
            "remaining title first (worksheet.py --frontier --compact)",
        )
        return 1
    if args.all == (args.max_conn is not None):
        warn("give exactly one of --max-conn N or --all")
        return 1
    survey = Survey.open(Path(args.dir), world)
    hit = survey.discard_rest(
        max_keeps=args.max_conn,
        unless_title=args.unless_title,
        reviewed=args.reviewed,
        dry_run=args.dry_run,
    )
    left = len(survey.frontier)
    if args.dry_run:
        say(f"would discard {len(hit)}; {left - len(hit)} stay on the frontier")
    else:
        say(
            f"discarded {len(hit)} by rule; {left} stay on the frontier",
            "for a per-paper look",
        )
    return 0


# -- duplicates --------------------------------------------------------------
def merge(args: _Args, world: World) -> int:
    survey = Survey.open(Path(args.dir), world)
    keep = survey.find(args.keep)
    drops = [survey.find(token).id for token in args.drop]
    drops = [pid for pid in dict.fromkeys(drops) if pid != keep.id]
    changed = survey.merge(keep.id, drops)
    say(
        f"merged {len(drops)} node(s) into {keep.id[:10]} ({keep.title});",
        f"{changed} edge record(s) rewritten.",
        "Merge or delete the dropped papers' notes by hand.",
    )
    return 0


def dupes(args: _Args, world: World) -> int:
    """Report nodes that share an identity key (arXiv id, DOI, title+year), or with
    --fuzzy those whose titles are nearly the same, which it never merges."""
    survey = Survey.open(Path(args.dir), world)
    if args.fuzzy:
        if args.merge:
            warn(
                "--fuzzy only reports; fold the pairs you confirm with",
                "`store.py merge DIR KEEP DROP`",
            )
            return 1
        pairs = survey.similar_titles(args.threshold)
        for pair in pairs:
            keep, drop = pair.papers
            say(f"{pair.reason}  merge {keep.id[:10]} {drop.id[:10]}?")
            say(f"{_row(keep)}\n{_row(drop)}")
        warn(
            f"\n{len(pairs)} fuzzy pair(s) at similarity >= {args.threshold}.",
            f"Check each, then `store.py merge {args.dir} KEEP DROP`",
        )
        return 0
    groups = survey.duplicates()
    for group in groups:
        keep, *drops = group.papers
        if args.merge:
            _ = survey.merge(keep.id, [p.id for p in drops])
            keep = survey.find(keep.id)  # an earlier group may have folded it
            say(f"merged {group.reason}: kept {keep.id[:10]} ({keep.title})")
        else:
            say("\n".join([group.reason, *map(_row, group.papers)]))
    warn(f"\n{len(groups)} duplicate group(s){' merged' if args.merge else ''}")
    return 0


# -- list --------------------------------------------------------------------
def list_papers(args: _Args, world: World) -> int:
    rows = [
        p
        for p in Survey.open(Path(args.dir), world).papers.values()
        if args.decision in (None, p.decision)
        and args.reading_pass in (None, p.reading_pass)
        and (p.relevance or 0) >= (args.min_relevance or 0)
    ]
    for p in sorted(rows, key=lambda p: (-(p.relevance or 0), -p.cites)):
        say(
            f"[{p.decision or '—':7}] rel={p.relevance or '-'}",
            f"p{p.reading_pass} {p.cites:>6}c  {p.year}  {p.id[:10]}  {p.title}",
        )
    warn(f"\n{len(rows)} paper(s)")
    return 0


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="paper-survey store")
    sub = ap.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init")
    _ = i.add_argument("dir")
    _ = i.add_argument("--question", default="")
    _ = i.add_argument("--query", action="append", default=[])
    _ = i.add_argument(
        "--target",
        default="",
        help=(
            "what the survey serves (the system, architecture or experiment); "
            "worksheet.py prints it atop every triage view"
        ),
    )
    _ = i.add_argument(
        "--field",
        action="append",
        default=[],
        metavar="NAME[:HELP]",
        help="a Survey-fields bullet every deep-read note answers (repeatable)",
    )
    _ = i.add_argument(
        "--facet",
        action="append",
        default=[],
        metavar="NAME=V1,V2,...",
        help="a frontmatter enum every deep-read note sets (repeatable)",
    )
    _ = i.add_argument(
        "--thread",
        dest="threads",
        action="append",
        default=[],
        metavar="ID:NAME[:SUBTITLE]",
        help=("a sub-thread; papers get it via set/set-many, it becomes an atlas lane"),
    )
    _ = i.add_argument(
        "--thread-keywords",
        action="append",
        default=[],
        metavar="ID=KW1,KW2",
        help=(
            "title keywords that mark a thread's papers (repeatable; replaces "
            "that thread's list); stats then counts discards that match them"
        ),
    )
    _ = i.add_argument(
        "--facet-rule",
        action="append",
        default=[],
        metavar="NAME=TEXT",
        help=(
            "how readers choose a facet's value; note scaffolds and "
            "`notes.py brief` show it (repeatable)"
        ),
    )

    s = sub.add_parser("stats")
    _ = s.add_argument("dir")
    _ = s.add_argument(
        "--k",
        type=int,
        default=2,
        help="consecutive empty traced rounds required to call saturation",
    )
    _ = s.add_argument(
        "--provenance",
        action="store_true",
        help="also print the markdown provenance block for SUMMARY.md",
    )

    st = sub.add_parser("set")
    _ = st.add_argument("dir")
    _ = st.add_argument("paper", metavar="paperid")
    _ = st.add_argument("--relevance", type=int, choices=RELEVANCES)
    _ = st.add_argument("--decision", choices=DECISIONS)
    _ = st.add_argument("--pass", dest="reading_pass", type=int, choices=PASSES)
    _ = st.add_argument(
        "--thread", help="sub-thread id (meta.json 'threads'); '' clears it"
    )

    sm = sub.add_parser(
        "set-many", help="apply 'ID REL DECISION [THREAD]' lines from stdin"
    )
    _ = sm.add_argument("dir")
    _ = sm.add_argument(
        "--pass",
        dest="reading_pass",
        type=int,
        default=1,
        choices=PASSES[1:],
        help="pass to stamp (never lowers an existing pass)",
    )

    dr = sub.add_parser(
        "discard-rest", help="rule-based discard of the low-connection frontier tail"
    )
    _ = dr.add_argument("dir")
    _ = dr.add_argument(
        "--max-conn",
        type=int,
        help="discard frontier papers with at most this many connected keeps",
    )
    _ = dr.add_argument(
        "--all",
        action="store_true",
        help="discard the whole remaining frontier (needs --reviewed)",
    )
    _ = dr.add_argument(
        "--unless-title",
        default="",
        help="regex; matching titles stay on the frontier",
    )
    _ = dr.add_argument("--dry-run", action="store_true")
    _ = dr.add_argument(
        "--reviewed",
        action="store_true",
        help=(
            "you read these titles (e.g. in --compact) and judged them off-topic; "
            "the provenance footer says so instead of 'without a per-paper read'"
        ),
    )

    du = sub.add_parser("dupes", help="report nodes sharing an arXiv id, DOI or title")
    _ = du.add_argument("dir")
    _ = du.add_argument(
        "--merge",
        action="store_true",
        help="fold each group into its best-triaged node (see merge)",
    )
    _ = du.add_argument(
        "--fuzzy",
        action="store_true",
        help=(
            "report pairs with near-identical titles, same or adjacent year "
            "(report only; fold confirmed pairs with merge)"
        ),
    )
    _ = du.add_argument(
        "--threshold",
        type=float,
        default=0.9,
        help="--fuzzy: minimum normalised-title similarity (difflib ratio)",
    )

    mg = sub.add_parser(
        "merge", help="fold duplicate nodes the heuristics missed into one"
    )
    _ = mg.add_argument("dir")
    _ = mg.add_argument("keep")
    _ = mg.add_argument("drop", nargs="+")

    ls = sub.add_parser("list")
    _ = ls.add_argument("dir")
    _ = ls.add_argument("--decision", choices=DECISIONS)
    _ = ls.add_argument("--pass", dest="reading_pass", type=int, choices=PASSES)
    _ = ls.add_argument("--min-relevance", type=int, choices=RELEVANCES)

    args = cast("_Args", cast("object", ap.parse_args(argv)))
    commands: dict[str, Callable[[_Args, World], int]] = {
        "init": init,
        "stats": stats,
        "set": set_one,
        "set-many": set_many,
        "discard-rest": discard_rest,
        "dupes": dupes,
        "merge": merge,
        "list": list_papers,
    }
    try:
        return commands[args.cmd](args, world)
    except SurveyError as e:
        warn(str(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
