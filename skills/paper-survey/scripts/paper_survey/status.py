"""Report where a survey stands: its counts, whether the search has run dry, and what
needs attention."""

from __future__ import annotations

from collections import Counter
from itertools import takewhile
from typing import TYPE_CHECKING

from paper_survey.folder import (
    DEEP_READ,
    DIRECTIONS,
    IN_SURVEY,
    TO_TRACE,
    Paper,
    Stretch,
    Survey,
)
from paper_survey.stopping import FOUND_PER_MISSED, SURPRISE
from paper_survey.world import next_step, say

if TYPE_CHECKING:
    from collections.abc import Iterable


# The rounds in a row without a new paper to trace after which a search has run dry. A
# working default that nobody has validated.
STOP_AFTER = 2
# The papers that the stop rule counts, which are those that a trace starts from.
_WORTH_TRACING = f"of grade {TO_TRACE} and up"


def by_grade(grades: Iterable[int | None], none: str = "without a grade") -> str:
    """How many there are of each grade, the highest first, and last those that have
    `none`."""
    counts = Counter(grade or 0 for grade in grades)
    return ", ".join(
        f"{n} of grade {grade}" if grade else f"{n} {none}"
        for grade, n in sorted(counts.items(), reverse=True)
    )


def _unread(survey: Survey) -> str:
    """How many papers went without anyone looking at them. A rule can set aside most of
    what a survey found, so the count is told however small it is."""
    unread = sum(p.is_set_aside_unread for p in survey.papers.values())
    return f"{unread} of {len(survey.papers)} papers, set aside by a rule"


def rests_on(stretch: Stretch) -> str:
    """After what papers were left unread, and how safe that is."""
    row = f"after {stretch.read} in a row that held nothing for the survey"
    if not stretch.is_enough:
        return f"{row}, where the stop rule asks for {stretch.enough}"
    sure = f"{float(1 - SURPRISE):.0%}"
    return (
        f"{row}; if more than 1 in {FOUND_PER_MISSED + 1} of all that belong were "
        f"left, as many drawn blindly would show one in {sure} of cases"
    )


def _new_by_round(survey: Survey) -> Counter[int | None]:
    """How many papers worth tracing each round found (0 = seeding)."""
    return Counter(p.round for p in survey.graded(TO_TRACE))


def _by_round(new: Counter[int | None]) -> str:
    """New papers per round, unnumbered ones last."""
    order = sorted(new, key=lambda n: (n is None, n or 0))
    return ", ".join(f"r{'?' if n is None else n}={new[n]}" for n in order)


def _counted_rounds(survey: Survey) -> list[int]:
    """The rounds that are evidence on saturation. One that traced no source
    surfaced nothing, so it is none."""
    return [r.number for r in survey.rounds if r.number is not None and r.sources]


def _verdict(survey: Survey) -> tuple[str, str]:
    """Whether the search has run dry, in words that also fit a summary, and the next
    step. The stop rule (Wohlin/SYMBALS) is STOP_AFTER traced rounds in a row without a
    new paper worth tracing. It does not count raw papers, which off-topic citation
    tails inflate. What may still lead to another is not in the count, so it is named: a
    paper that came in later by a search and was never traced."""
    folder = survey.dir
    if older := survey.to_regrade:
        # First of all, as the order of the frontier learns from the grades.
        changes = [c for c in survey.frame_changes if c.in_doubt]
        parts = " and ".join(dict.fromkeys(part for c in changes for part in c.parts))
        doubt = f"{len(older)} grade(s) are from before the {parts} changed"
        first = "lists them, the likeliest to change first"
        again = next_step(first, "show", folder, "regrade", "--top", "50")
        return f"not known yet: {doubt}", again
    search = ("seed", folder, "--query", "...")
    trace = next_step("follows the citations of the new papers", "trace", folder)
    waiting = len(survey.frontier)
    if waiting:
        verdict = f"not known yet: {waiting} paper(s) wait to be judged"
        stretch = survey.stretch
        # Nothing to count when no paper may be set aside, or in so short a list that
        # every one is to be read.
        if stretch.read and stretch.left and not stretch.takes_all:
            verdict += f"; {stretch.so_far}"
        if stretch.is_enough:
            return verdict, next_step("leaves the rest unread", "set-aside", folder)
        return verdict, next_step("lists them", "show", folder, "frontier")
    sources = survey.graded(TO_TRACE)
    if not sources:
        none = f"no paper {_WORTH_TRACING} to trace from"
        return none, next_step("finds papers", *search)
    rounds = _counted_rounds(survey)
    if survey.rounds and not rounds:
        return "not known: the rounds so far have no numbers", trace
    new = _new_by_round(survey)
    empty = len(list(takewhile(lambda n: not new[n], reversed(rounds))))
    untraced = sum(not p.is_hub and not _is_traced(p) for p in sources)
    left = f"{untraced} paper(s) not traced both ways"
    if empty >= STOP_AFTER:
        row = f"{empty} traced rounds in a row without a new paper {_WORTH_TRACING}"
        if untraced:
            why = "traces them, unless you left them out on purpose"
            return f"SATURATED but for {left}: {row}", next_step(why, "trace", folder)
        done = f"SATURATED: {row}"
        if not any(p.reading_pass >= DEEP_READ for p in survey.graded(IN_SURVEY)):
            return done, next_step("ranks what to read", "show", folder, "survey")
        coverage = "gives the coverage for the summary"
        return done, next_step(coverage, "status", folder, "--provenance")
    streak = (
        f"{empty} of {STOP_AFTER} rounds in a row without a new paper {_WORTH_TRACING}"
    )
    if untraced:
        return f"not saturated: {streak}, with {left}", trace
    # Nothing is left to trace, and tracing the old papers again is no evidence. Only
    # papers from elsewhere can go on from here.
    stalled = f"not saturated but stalled: {streak}, and none left to trace"
    return stalled, next_step("brings in papers no citation led to", *search)


def say_search(survey: Survey) -> None:
    """End a step of the search with how it stands and what comes next."""
    verdict, step = _verdict(survey)
    say(f"search: {verdict}")
    say(step)


def _is_traced(p: Paper) -> bool:
    return len(p.traced) == len(DIRECTIONS)


def _traced(survey: Survey) -> str:
    """How many of the papers worth tracing were traced."""
    sources = survey.graded(TO_TRACE)
    traced = sum(map(_is_traced, sources))
    hubs = sum(p.is_hub and not _is_traced(p) for p in sources)
    passed_over = (
        f" ({hubs} passed over, as very many papers cite them)" if hubs else ""
    )
    return (
        f"{traced} of {len(sources)} papers {_WORTH_TRACING} traced both ways"
        f"{passed_over}"
    )


def _must_include(survey: Survey) -> tuple[list[str], list[str]]:
    """The named papers that need a word: those S2 lacks, and those left out."""
    named = survey.must_include
    absent = [ident for ident, p in named.items() if p is None]
    left_out = {p.id for p in survey.left_out}
    dropped = [ident for ident, p in named.items() if p and p.id in left_out]
    return absent, dropped


def _provenance(survey: Survey) -> str:
    """Markdown block for SUMMARY.md's provenance footer, so the coverage
    numbers come from the survey rather than from memory."""
    papers = survey.papers.values()
    passes = Counter(p.reading_pass for p in survey.graded(IN_SURVEY))
    numbered = _new_by_round(survey)
    del numbered[None]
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
            f"new ones by round: {_by_round(numbered)} (stop rule k={STOP_AFTER})."
        ),
        f"- **Saturation:** {_verdict(survey)[0]}.",
        f"- **Grades:** {by_grade(p.grade for p in papers)}.",
        f"- **Never read, even by title:** {_unread(survey)}.",
        f"- **Reading depth, from grade {IN_SURVEY} up:** {depth}.",
    ]
    for change in survey.frame_changes:
        parts = " and ".join(change.parts).capitalize()
        now = f"{change.in_doubt} of them in doubt" if change.in_doubt else "and hold"
        older = f"{change.older_grades} grades are from before that, {now}"
        if not change.older_grades:
            older = "every grade from before that was given again"
        note = f"- **{parts} changed ({change.date}):** {older}."
        lines.append(note)
    for rule in survey.set_asides:
        if not rule.reviewed:
            if rule.stretch:
                why = rests_on(rule.stretch)
            else:
                why = f"with ≤{rule.max_conn} ties to the survey"
                if rule.unless_title:
                    why += f" and titles not matching `{rule.unless_title}`"
            note = f"- **Set aside unread ({rule.date}):** {rule.count} papers, {why}."
            lines.append(note)
    reviewed = [rule.count for rule in survey.set_asides if rule.reviewed]
    if reviewed:
        note = (
            f"- **Set aside by title:** {sum(reviewed)} papers in "
            f"{len(reviewed)} batch(es), after a read of their titles."
        )
        lines.append(note)
    named = survey.must_include
    if named:
        absent, dropped = _must_include(survey)
        held = len({p.id for p in named.values() if p})
        lines.append(
            f"- **Must-include:** {held + len(absent)} paper(s) named by id"
            + (f"; not in S2: {', '.join(absent)}" if absent else "")
            + (f"; left out: {', '.join(dropped)}" if dropped else "")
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
    say(f"  grades: {by_grade(p.grade for p in papers)}")
    say(f"  never read, even by title: {_unread(survey)}")
    passes = Counter(p.reading_pass for p in survey.graded(IN_SURVEY))
    if passes:
        depth = ", ".join(f"{n} at pass {p}" for p, n in sorted(passes.items()))
        say(f"  in the survey, from grade {IN_SURVEY} up: {depth}")
    new = _new_by_round(survey)
    if new:
        say(f"  new papers {_WORTH_TRACING} by round: {_by_round(new)}")
        say(f"  tracing: {_traced(survey)}")
    if survey.rounds:
        last = survey.rounds[-1]
        say(
            f"  last trace: {last.direction} from {last.sources} paper(s)",
            f"→ {last.found} found, {last.new} new",
        )
    verdict, step = _verdict(survey)
    say(f"  search: {verdict}")
    # Thread keywords mark what is on-thesis now; papers left out that match them were
    # judged under an earlier, narrower scope and deserve a second look.
    left_out = survey.left_out
    for tid, thread in survey.config.threads.items():
        hits = sum(p.title_has(thread.keywords) for p in left_out)
        if hits:
            say(f"  {hits} paper(s) left out match the keywords of thread {tid}")
            words = ("--title", ",".join(thread.keywords))
            say(next_step("lists them", "show", survey.dir, "left-out", *words))
    absent, dropped = _must_include(survey)
    if absent:
        say(
            f"  must-include not in S2: {', '.join(absent)}. Read each by itself, and",
            "name it in the summary.",
        )
    if dropped:
        say(
            f"  must-include left out: {', '.join(dropped)}. Judge it again, or say in",
            "the summary why it is out.",
        )
    say(f"\n{_provenance(survey)}" if provenance else step)
    return 0
