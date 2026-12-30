"""Report where a survey stands: its counts, whether the search has run dry, and what
needs attention."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

from paper_survey import reading, rounds, searches
from paper_survey.papers import (
    BESIDE_S2,
    DEEP_READ,
    DIRECTIONS,
    IN_SURVEY,
    TO_TRACE,
    Paper,
)
from paper_survey.rounds import Round
from paper_survey.s2 import OF_A_KIND
from paper_survey.searches import Named, Searches, Step, WideSearch
from paper_survey.stopping import FOUND_PER_MISSED
from paper_survey.world import next_step, say

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from paper_survey.folder import Survey
    from paper_survey.reading import Stretch


# The papers that a trace starts from, and that the end of the search counts.
_WORTH_TRACING = f"of grade {TO_TRACE} and up"
_FEW = 8  # papers that a line names
# What the stop rule and the end of the search promise to have, at the least.
_GOAL = f"{FOUND_PER_MISSED} in {FOUND_PER_MISSED + 1}"


def by_grade(grades: Iterable[int | None], none: str = "without a grade") -> str:
    """How many there are of each grade, the highest first, and last those that have
    `none`."""
    counts = Counter(grade or 0 for grade in grades)
    return ", ".join(
        f"{n} of grade {grade}" if grade else f"{n} {none}"
        for grade, n in sorted(counts.items(), reverse=True)
    )


def _by_title(survey: Survey) -> str:
    """How many grades of the survey rest on a title, for want of anything else."""
    papers = survey.graded(IN_SURVEY)
    bare = sum(not p.about and p.reading_pass < DEEP_READ for p in papers)
    return f"{bare} of the {len(papers)} papers in the survey, as S2 has no abstract"


def _unread(survey: Survey) -> str:
    """How many papers went without anyone looking at them. A rule can set aside most of
    what a survey found, so the count is told however small it is."""
    unread = sum(p.is_set_aside_unread for p in survey.inside)
    return f"{unread} of {len(survey.inside)} papers, set aside by a rule"


def _outside(survey: Survey) -> str:
    """How many papers the years of the survey leave out."""
    return f"{len(survey.outside)} paper(s), which nobody had to judge"


def _threads(survey: Survey) -> list[str]:
    """How many papers each thread has in the survey, a line each, and how many are on
    none. A thread without any is there too, as nobody would miss it otherwise."""
    names = {tid: f"{tid} {t.name}" for tid, t in survey.config.threads.items()}
    held = Counter(p.thread for p in survey.graded(IN_SURVEY))
    key = Counter(p.thread for p in survey.graded(TO_TRACE))
    rows = [
        f"{name}: {held[tid]}, of them {key[tid]} {_WORTH_TRACING}"
        if held[tid]
        else f"{name}: none"
        for tid, name in names.items()
    ]
    if loose := held.total() - sum(held[tid] for tid in names):
        rows.append(f"on no thread: {loose}")
    return rows


def rests_on(stretch: Stretch) -> str:
    """When papers were left unread, and what the survey has all the same."""
    row = f"in a row without one of grade {stretch.lowest} and up"
    if not stretch.is_enough:
        return (
            f"before the stop rule allowed it: it asks for {stretch.enough} {row}, "
            f"and there were {stretch.read or 'none'}"
        )
    return (
        f"after {stretch.read} {row}, from the top of the list; so very likely the "
        f"survey has at least {_GOAL} of all such papers that the search had brought in"
    )


def came_in(wide: WideSearch) -> str:
    """Which of the papers with the key terms a wide search brought in."""
    if wide.is_all:
        return "and all came in"
    back_to = wide.back_to[: len("2024-05")] or "nobody knows when"
    return (
        f"of which the {OF_A_KIND} most cited came in, and the {OF_A_KIND} newest, "
        f"which go back to {back_to}"
    )


def _new_work(survey: Survey) -> str:
    """Up to which day the survey looked for what is new."""
    if not (wide := searches.wide_search(survey)):
        return "never looked for, as no search was made for all with the key terms"
    years = f", from the years {wide.years}" if wide.years else ""
    if not wide.total:
        return (
            f"looked for up to {wide.date}{years}, but no paper has {wide.terms.text}"
        )
    return (
        f"looked for up to {wide.date}{years}, among the {wide.total} papers with "
        f"{wide.terms.text}, {came_in(wide)}"
    )


def _step(step: Step) -> str:
    """A step of the search, with what it brought for what it looked at."""
    match step.what:
        case Searches(count):
            what = f"{count} search(es)"
        case Named(count):
            what = f"{count} paper(s) named by id or title"
        case Round() as r:
            way = "" if r.direction == "both" else f", {r.direction} only"
            cut = ", cut short" if r.is_open else ""
            what = f"round {r.number}{cut}{way}, from {r.sources} paper(s)"
            if r.picked:
                what += f", {r.picked} hand-picked"
    return f"{what}: {step.brought}"


class _Standing(NamedTuple):
    """Where the search for papers stands."""

    verdict: str  # in words that also fit a summary
    next_lines: str
    has_ended: bool = False  # by the program's own rule; a human may end it sooner


def _standing(survey: Survey) -> _Standing:
    """Whether the search has run dry, and the next step. It has when two ways to find
    papers have, that do not depend on each other:

    - the citations of every paper worth tracing were followed, which is where
      snowballing ends (Wohlin 2014, doi 10.1145/2601248.2601268, section 3.3). Hubs are
      passed over, but not when there is nothing else;
    - since the last paper worth tracing came in, new searches found so many of these
      papers again that more than a few missing ones would have shown.

    Citations alone stay in the part of a field that the first searches found, and many
    papers have no reference list to follow. It does not matter which papers were traced
    in one round, so that tracing some more by hand proves nothing.

    Before that it takes a search for all that holds the key terms. A query returns the
    best 40 or so, which leaves out much of what is cited most and what is new.

    All rest on the grades of what was found, so every paper has to be judged, or left
    by leave of the stop rule. A survey that left some unread early is not called
    saturated, though its next step is the same: the human chose to stop there."""
    folder = survey.dir
    if older := survey.to_regrade:
        # First of all, as the order of the frontier learns from the grades.
        changes = [c for c in survey.frame_changes if c.in_doubt]
        parts = " and ".join(dict.fromkeys(part for c in changes for part in c.parts))
        doubt = f"{len(older)} grade(s) are from before the {parts} changed"
        first = "lists them, the likeliest to change first"
        again = next_step(first, "show", folder, "regrade")
        return _Standing(f"not known yet: {doubt}", again)
    search = ("seed", folder, "--query", "...")
    trace = next_step("follows the citations of the new papers", "trace", folder)
    waiting = len(survey.frontier)
    if waiting:
        verdict = f"not known yet: {waiting} paper(s) wait to be judged"
        stretch = reading.stretch(survey)
        # Nothing to count when no paper may be set aside, or in so short a list that
        # every one is to be read.
        if stretch.read and stretch.left and not stretch.takes_all:
            verdict += f"; {stretch.so_far}"
        if stretch.is_enough:
            # The order puts papers without an abstract late, and those in another
            # language than the question.
            late = "finds by words of the topic what the order puts late"
            look = next_step(late, "show", folder, "frontier", "--title", "WORDS")
            leave = next_step("then leaves the rest unread", "set-aside", folder)
            return _Standing(verdict, f"{look}\n{leave}")
        return _Standing(verdict, next_step("lists them", "show", folder, "frontier"))
    made = searches.wide_search(survey)
    if not made or not made.is_for_now:
        # Before the first trace, so that one round follows what both ways found.
        wanted = _queries_again(survey)
        lacks = "no search was made for all with the key terms"
        if made:
            lacks += " since the question or the years changed"
        if not survey.papers:
            wanted = ["--query", "..."]
        wanted += made.terms.flags if made else ["--terms", "..."]
        brings = "brings the most cited and the newest papers with these key terms"
        wide = next_step(brings, "seed", folder, *wanted)
        return _Standing(f"not saturated: {lacks}", wide)
    sources = survey.graded(TO_TRACE)
    if not sources:
        none = f"no paper {_WORTH_TRACING} to trace from"
        return _Standing(none, next_step("finds papers", *search))
    untraced = sum(not p.is_hub and not _is_traced(p) for p in sources)
    if untraced:
        left = f"{untraced} paper(s) {_WORTH_TRACING} not traced both ways"
        return _Standing(f"not saturated: {left}", trace)
    if unasked := _unasked(survey):
        lists = f"S2 had no reference list for {unasked} traced paper(s)"
        ask = next_step("asks Crossref for them", "trace", folder)
        return _Standing(
            f"not saturated: {lists}, and Crossref was not asked for them yet", ask
        )
    if not any(p.traced for p in sources):
        smallest = min(sources, key=lambda p: p.cites)
        verdict = f"not saturated: very many papers cite each one {_WORTH_TRACING}, so"
        follows = "follows the citations of the one with the fewest"
        by_name = next_step(follows, "trace", folder, "--from", smallest.id)
        return _Standing(f"{verdict} none was traced", by_name)
    check = searches.last_check(survey)
    looked = f"since the last new paper {_WORTH_TRACING}"
    found = f"found {check.again} of the {check.known} known ones again"
    if not check.is_enough:
        stands = f"not saturated: none is left to trace, but {looked} new searches "
        stands += f"{found}, and "
        stands += (
            f"it takes {check.enough}"
            if check.enough
            else f"so few cannot show that the survey has at least {_GOAL} of all"
        )
        if wanted := _queries_again(survey):
            repeats = "makes the searches again that were for other years"
            return _Standing(stands, next_step(repeats, "seed", folder, *wanted))
        checks = "looks where no citation leads, in words not used yet"
        return _Standing(stands, next_step(checks, *search))
    done = (
        f"none is left to trace, and {looked} "
        f"{check.searches} new search(es) {found} and no other"
    )
    if reading.is_cut_short(survey):
        done = f"not saturated: {done}, but papers were left unread without leave of "
        done += "the stop rule"
    else:
        done = f"SATURATED: {done}"
    if not any(p.reading_pass >= DEEP_READ for p in survey.graded(IN_SURVEY)):
        return _Standing(done, ranks_what_to_read(survey), has_ended=True)
    coverage = "gives the coverage for the summary"
    told = next_step(coverage, "status", folder, "--provenance")
    return _Standing(done, told, has_ended=True)


def ranks_what_to_read(survey: Survey) -> str:
    """The `next_step` that the reading begins with."""
    return next_step("ranks what to read", "show", survey.dir, "survey", "--to-read")


def _queries_again(survey: Survey) -> list[str]:
    """What `seed` takes to make the queries again that were for other years."""
    repeat = searches.to_repeat(survey)
    wanted = [part for query in repeat.queries for part in ("--query", query)]
    if repeat.queries and repeat.limit:
        wanted += ["--limit", str(repeat.limit)]
    return wanted


def say_search(survey: Survey) -> None:
    """End a step of the search with how it stands and what comes next."""
    stands = _standing(survey)
    say(f"search: {stands.verdict}")
    say(stands.next_lines)


def say_next(survey: Survey, why: str, *command: object) -> None:
    """End a command that comes after the search with this `next_step`. Until the search
    has ended the step that it waits for stands before it, as in every other command.
    Whoever ends the search sooner, as SKILL.md lets them, goes on from the second."""
    stands = _standing(survey)
    if not stands.has_ended:
        say(stands.next_lines)
        why = f"once you end the search: {why}"
    say(next_step(why, *command))


def titles_in_brackets(papers: Collection[Paper]) -> str:
    """The titles of these papers in brackets. "" when there are none, or too many to
    look up one by one."""
    if not 0 < len(papers) <= _FEW:
        return ""
    return f" ({'; '.join(p.title or p.id for p in papers)})"


def who_had(papers: Collection[Paper]) -> str:
    """Of how many of these papers each service beside S2 had the reference list."""
    counts = Counter(p.reference_list for p in papers)
    return " and ".join(f"{name} had {counts[name]}" for name in BESIDE_S2)


def _is_traced(p: Paper) -> bool:
    return len(p.traced) == len(DIRECTIONS)


def _unasked(survey: Survey) -> int:
    """For how many of the papers worth tracing nobody asked Crossref yet."""
    sources = [p for p in survey.graded(TO_TRACE) if not p.is_hub]
    return rounds.unasked(survey, sources)


def _traced(survey: Survey) -> str:
    """How many of the papers worth tracing were traced, and how well that could be
    done. All of it is about these, and none about one that was traced and has a lower
    grade by now, or the numbers would not add up."""
    sources = survey.graded(TO_TRACE)
    traced = sum(map(_is_traced, sources))
    hubs = sum(p.is_hub and not _is_traced(p) for p in sources)
    passed_over = (
        f" ({hubs} passed over, as very many papers cite them)" if hubs else ""
    )
    lost = [p for p in sources if p.reference_list == "none"]
    how = ""
    beside = [p for p in sources if p.reference_list in BESIDE_S2]
    if beside:
        how += f"; of the reference lists that S2 lacks {who_had(beside)}"
        if left_out := sum(p.left_out for p in beside):
            how += f", but for {left_out} references that could not be looked up"
    if lost:
        how += (
            f"; {len(lost)} have no reference list, so nobody looked at what they cite"
            f"{titles_in_brackets(lost)}"
        )
    if unasked := _unasked(survey):
        how += (
            f"; S2 has no reference list for {unasked}, and Crossref was not asked for "
            "them yet"
        )
    if unanswered := sum(p.reference_list == "unanswered" for p in sources):
        how += (
            f"; S2 has no reference list for {unanswered}, and "
            f"{' or '.join(BESIDE_S2)} did not answer"
        )
    return (
        f"{traced} of {len(sources)} papers {_WORTH_TRACING} traced both ways"
        f"{passed_over}{how}"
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
    numbers come from the survey rather than from memory. People share it, so it does
    not say where the folder is: that path often has their name in it."""
    papers = survey.papers.values()
    passes = Counter(p.reading_pass for p in survey.graded(IN_SURVEY))
    depth = ", ".join(f"pass {p}: {n}" for p, n in sorted(passes.items()))
    lines = [
        f"- **Survey:** {len(papers)} papers, {len(survey.citations)} citation edges.",
        f"- **Steps, each with its new papers {_WORTH_TRACING}:**",
        *(f"  - {_step(step)}" for step in searches.steps(survey)),
        f"- **Tracing:** {_traced(survey)}.",
        f"- **New work:** {_new_work(survey)}.",
        f"- **Saturation:** {_standing(survey).verdict}.",
        f"- **Grades:** {by_grade(p.grade for p in survey.inside)}.",
        f"- **Graded by title alone:** {_by_title(survey)}.",
        f"- **Never read, even by title:** {_unread(survey)}.",
        f"- **Reading depth, from grade {IN_SURVEY} up:** {depth}.",
    ]
    if survey.outside:
        years = survey.config.years.text
        lines.append(f"- **From outside the years {years}:** {_outside(survey)}.")
    for change in survey.frame_changes:
        parts = " and ".join(change.parts).capitalize()
        now = f"{change.in_doubt} of them in doubt" if change.in_doubt else "and hold"
        older = f"{change.older_grades} grades are from before that, {now}"
        if not change.older_grades:
            older = "every grade from before that was given again"
        note = f"- **{parts} changed ({change.date}):** {older}."
        lines.append(note)
    for rule in reading.set_asides(survey):
        if not rule.reviewed:
            if rule.stretch:
                why = rests_on(rule.stretch)
            else:
                why = f"with ≤{rule.max_conn} ties to the survey"
                if rule.unless_title:
                    why += f" and titles not matching `{rule.unless_title}`"
            left = f"{rule.count} papers at the time"
            note = f"- **Set aside unread ({rule.date}):** {left}, {why}."
            lines.append(note)
    reviewed = [rule.count for rule in reading.set_asides(survey) if rule.reviewed]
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
    say(f"  grades: {by_grade(p.grade for p in survey.inside)}")
    if survey.outside:
        say(f"  from outside the years {survey.config.years.text}: {_outside(survey)}")
    say(f"  graded by title alone: {_by_title(survey)}")
    say(f"  never read, even by title: {_unread(survey)}")
    passes = Counter(p.reading_pass for p in survey.graded(IN_SURVEY))
    if passes:
        depth = ", ".join(f"{n} at pass {p}" for p, n in sorted(passes.items()))
        say(f"  in the survey, from grade {IN_SURVEY} up: {depth}")
    if threads := _threads(survey):
        say("  threads, each with its papers in the survey:")
        for thread in threads:
            say(f"    {thread}")
    if steps := searches.steps(survey):
        say(f"  steps, each with its new papers {_WORTH_TRACING}:")
        for step in steps:
            say(f"    {_step(step)}")
        say(f"  tracing: {_traced(survey)}")
    say(f"  new work: {_new_work(survey)}")
    stands = _standing(survey)
    say(f"  search: {stands.verdict}")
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
    if provenance:
        say(f"\n{_provenance(survey)}")
        return 0
    say(stands.next_lines)
    # Also when the rule has not ended the search, as a human may have done so before.
    wide = searches.wide_search(survey)
    if wide and wide.is_for_now and wide.date != survey.today and not survey.frontier:
        since = f"brings what is new since {wide.date}"
        say(next_step(since, "seed", survey.dir, *wide.terms.flags))
    return 0
