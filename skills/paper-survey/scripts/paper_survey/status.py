"""Report where a survey stands: its counts, whether the search has run dry, and what
needs attention."""

from __future__ import annotations

from collections import Counter
from itertools import takewhile
from typing import TYPE_CHECKING

from paper_survey.folder import DEEP_READ, DIRECTIONS, Paper, Survey
from paper_survey.world import next_step, say

if TYPE_CHECKING:
    from collections.abc import Mapping


# The rounds in a row without a new keep after which a search has run dry. A working
# default that nobody has validated.
STOP_AFTER = 2


def _tally(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{k}={n}" for k, n in sorted(counts.items()))


def _new_keeps(survey: Survey) -> Counter[int | None]:
    """How many keeps each round found (0 = seeding)."""
    return Counter(p.round for p in survey.decided("keep"))


def _by_round(new_keeps: Counter[int | None]) -> str:
    """New keeps per round, unnumbered ones last."""
    order = sorted(new_keeps, key=lambda n: (n is None, n or 0))
    return ", ".join(f"r{'?' if n is None else n}={new_keeps[n]}" for n in order)


def _counted_rounds(survey: Survey) -> list[int]:
    """The rounds that are evidence on saturation. One that traced no source
    surfaced nothing, so it is none."""
    return [r.number for r in survey.rounds if r.number is not None and r.sources]


def _verdict(survey: Survey) -> tuple[str, str]:
    """Whether the search has run dry, in words that also fit a summary, and the next
    step. The stop rule (Wohlin/SYMBALS) is STOP_AFTER traced rounds in a row without a
    new keep. It counts keeps, not raw papers, which off-topic citation tails inflate.
    What may still give a new keep is not in the count, so it is named: a keep that came
    in later by a search and was never traced, and a maybe."""
    folder = survey.dir
    search = ("seed", folder, "--query", "...")
    trace = next_step("follows the citations of the new keeps", "trace", folder)
    waiting = len(survey.frontier)
    if waiting:
        judge = next_step("lists them", "show", folder, "frontier")
        return f"not known yet: {waiting} paper(s) wait to be judged", judge
    if not survey.decided("keep"):
        return "not begun: no paper is kept yet", next_step("finds papers", *search)
    rounds = _counted_rounds(survey)
    if survey.rounds and not rounds:
        return "not known: the rounds so far have no numbers", trace
    new_keeps = _new_keeps(survey)
    empty = len(list(takewhile(lambda n: not new_keeps[n], reversed(rounds))))
    keeps = survey.decided("keep")
    untraced = sum(not p.is_hub and not _is_traced(p) for p in keeps)
    maybes = len(survey.decided("maybe"))
    left = " and ".join(
        f"{n} {what}"
        for n, what in (
            (untraced, "keep(s) not traced both ways"),
            (maybes, "maybe(s) to settle"),
        )
        if n
    )
    settle = next_step("lists them, to keep or discard", "show", folder, "maybes")
    if empty >= STOP_AFTER:
        row = f"{empty} traced rounds in a row without a new keep"
        if left:
            # The maybes first: a keep may stay untraced on purpose, and would then hide
            # them for good.
            why = "traces them, unless you left them out on purpose"
            step = settle if maybes else next_step(why, "trace", folder)
            return f"SATURATED but for {left}: {row}", step
        done = f"SATURATED: {row}"
        if not any(p.reading_pass >= DEEP_READ for p in keeps):
            return done, next_step("ranks what to read", "show", folder, "core")
        coverage = "gives the coverage for the summary"
        return done, next_step(coverage, "status", folder, "--provenance")
    streak = f"{empty} of {STOP_AFTER} rounds in a row without a new keep"
    if left:
        return f"not saturated: {streak}, with {left}", trace if untraced else settle
    # Nothing is left to trace, and tracing the old keeps again is no evidence. Only
    # papers from elsewhere can go on from here.
    stalled = f"not saturated but stalled: {streak}, and no keep left to trace"
    return stalled, next_step("brings in papers no citation led to", *search)


def say_search(survey: Survey) -> None:
    """End a step of the search with how it stands and what comes next."""
    verdict, step = _verdict(survey)
    say(f"search: {verdict}")
    say(step)


def _is_traced(p: Paper) -> bool:
    return len(p.traced) == len(DIRECTIONS)


def _traced(survey: Survey) -> str:
    """How many of the keeps were traced."""
    keeps = survey.decided("keep")
    traced = sum(map(_is_traced, keeps))
    hubs = sum(p.is_hub and not _is_traced(p) for p in keeps)
    passed_over = (
        f" ({hubs} passed over, as very many papers cite them)" if hubs else ""
    )
    return f"{traced} of {len(keeps)} keeps traced both ways{passed_over}"


def _must_include(survey: Survey) -> tuple[list[str], list[str]]:
    """The named papers that need a word: those S2 lacks, and those discarded."""
    named = survey.must_include
    absent = [ident for ident, p in named.items() if p is None]
    dropped = [i for i, p in named.items() if p and p.decision == "discard"]
    return absent, dropped


def _provenance(survey: Survey) -> str:
    """Markdown block for SUMMARY.md's provenance footer, so the coverage
    numbers come from the survey rather than from memory."""
    papers = survey.papers.values()
    decisions = Counter(p.decision or "—" for p in papers)
    passes = Counter(p.reading_pass for p in survey.decided("keep"))
    numbered = _new_keeps(survey)
    del numbered[None]
    triage = ", ".join(f"{n} {d}" for d, n in sorted(decisions.items()))
    depth = ", ".join(f"pass {p}: {n}" for p, n in sorted(passes.items()))
    lines = [
        (
            f"- **Survey:** `{survey.dir}`: {len(papers)} papers, "
            f"{len(survey.citations)} citation edges."
        ),
        f"- **Seeding:** {len(survey.queries)} queries.",
        (
            f"- **Tracing:** {len(_counted_rounds(survey))} counted round(s); "
            f"{_traced(survey)}; "
            f"new keeps by round: {_by_round(numbered)} (stop rule k={STOP_AFTER})."
        ),
        f"- **Saturation:** {_verdict(survey)[0]}.",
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
            f"{len(reviewed)} batch(es), discarded after a read of their titles."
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


def status(survey: Survey, *, provenance: bool) -> int:
    """Print where the survey stands."""
    papers = survey.papers.values()
    say(f"survey: {survey.dir}")
    say(
        f"  papers: {len(papers)}   citations: {len(survey.citations)}  ",
        f"to judge: {len(survey.frontier)}",
    )
    say(f"  decision: {_tally(Counter(p.decision or '—' for p in papers))}")
    say(f"  pass:     {_tally(Counter(str(p.reading_pass) for p in papers))}")
    new_keeps = _new_keeps(survey)
    if new_keeps:
        say(f"  new keeps by round: {_by_round(new_keeps)}")
        say(f"  tracing: {_traced(survey)}")
    if survey.rounds:
        last = survey.rounds[-1]
        say(
            f"  last trace: {last.direction} from {last.sources} paper(s)",
            f"→ {last.found} found, {last.new} new",
        )
    verdict, step = _verdict(survey)
    say(f"  search: {verdict}")
    # Thread keywords mark what is on-thesis now; discards that match them were
    # judged under an earlier, narrower scope and deserve a second look.
    discards = survey.decided("discard")
    for tid, thread in survey.config.threads.items():
        hits = sum(p.title_has(thread.keywords) for p in discards)
        if hits:
            say(f"  {hits} discarded paper(s) match the keywords of thread {tid}")
            words = ("--title", ",".join(thread.keywords))
            say(next_step("lists them", "show", survey.dir, "discarded", *words))
    absent, dropped = _must_include(survey)
    if absent:
        say(
            f"  must-include not in S2: {', '.join(absent)}. Read each by itself, and",
            "name it in the summary.",
        )
    if dropped:
        say(
            f"  must-include discarded: {', '.join(dropped)}. Judge it again, or say",
            "in the summary why it is out.",
        )
    say(f"\n{_provenance(survey)}" if provenance else step)
    return 0
