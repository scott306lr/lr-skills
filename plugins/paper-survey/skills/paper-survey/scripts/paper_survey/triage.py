"""Judge papers: list them, record their grades, and fold records of one work."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import accumulate, zip_longest
from typing import TYPE_CHECKING, Literal, cast

from paper_survey import notes, one_work, reading
from paper_survey.dates import is_after
from paper_survey.folder import Survey, SurveyError
from paper_survey.frame import Years
from paper_survey.papers import DEEP_READ, GRADES, IN_SURVEY, LISTED, Paper
from paper_survey.ranking import ORDERS, Order, by_importance, by_promise
from paper_survey.reading import KEPT, REST, Triage
from paper_survey.status import by_grade, rests_on, say_next, say_search
from paper_survey.world import next_step, say, warn

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from paper_survey.one_work import Duplicates

# -- listing papers ------------------------------------------------------------------
View = Literal["frontier", "survey", "left-out", "hubs", "regrade"]
VIEWS: Mapping[View, str] = {
    "frontier": "papers nobody has judged yet",
    "survey": f"papers in the survey, which have grade {IN_SURVEY} and up",
    "left-out": f"papers with a grade below {IN_SURVEY}, read or not",
    "hubs": "what the survey builds on, whatever its grade",
    "regrade": "papers graded before the question, scope, target or criteria changed",
}


def view_named(words: Sequence[str]) -> View | None:
    """The view that these words of the command line name, or None, as when they are
    ids."""
    is_view = len(words) == 1 and words[0] in VIEWS
    return cast("View", words[0]) if is_view else None


# What the views go by that have an order of their own. The papers that are not in the
# survey come as they are likely to belong there. Of those left out, the grade does not
# count, as a rule may have given it to a paper that nobody read.
_PROMISE = "their words and their links to the survey"
# While grades are in doubt, the ties to the papers that have them are no guide.
_PROMISE_IN_DOUBT = "their words alone, as there are papers to regrade"
OWN_ORDER: Mapping[View, str] = {
    "frontier": _PROMISE,
    "left-out": _PROMISE,
    "hubs": "how many papers in the survey cite them",
    # As their grade is likely to change, by the order of the other two.
    "regrade": "doubt: the last of the survey and the first left out, in turn",
}
LINE = "ID GRADE [THREAD]"
_OLD_WORDS = {"keep", "maybe", "discard"}  # a line once said one after the number
_TITLE = 110
_SAME_TITLE = 0.9  # how alike two titles are that may name one work


@dataclass(frozen=True)
class Filter:
    """Which papers of a view to list. The words are parts of a title, in upper or
    lower case: one of `title` must be there, and none of `not_title`. With `to_read`
    only those nobody has read in depth."""

    title: Sequence[str] = ()
    not_title: Sequence[str] = ()
    min_grade: int = 0
    to_read: bool = False
    top: int = LISTED

    def takes(self, p: Paper) -> bool:
        """Whether to list this paper, but for `top`."""
        return (
            (p.grade or 0) >= self.min_grade
            and not (self.to_read and p.reading_pass >= DEEP_READ)
            and (not self.title or p.title_has(self.title))
            and not p.title_has(self.not_title)
        )


def _ranked(survey: Survey, view: View, order: Order) -> list[Paper]:
    """All papers of a view. `order` is for the view that has none of its own. The hubs
    have one, as they are there to find what the survey builds on and leaves out, which
    a low grade would hide."""
    match view:
        case "survey":
            return by_importance(survey, survey.graded(IN_SURVEY), order)
        case "hubs":
            ties = survey.connections()
            return sorted(
                (p for p in survey.papers.values() if ties[p.id].citing),
                key=lambda p: (-ties[p.id].citing, -ties[p.id].weight, p.id),
            )
        case "frontier" | "left-out":
            papers = survey.frontier if view == "frontier" else survey.left_out
            return by_promise(survey, papers)
        case "regrade":
            old = by_promise(survey, survey.to_regrade)
            inside = [p for p in reversed(old) if (p.grade or 0) >= IN_SURVEY]
            outside = [p for p in old if (p.grade or 0) < IN_SURVEY]
            return [p for pair in zip_longest(inside, outside) for p in pair if p]


def _state(p: Paper) -> str:
    """How a paper was judged and read so far."""
    parts = [str(p.grade or "-"), f"p{p.reading_pass}"]
    return " ".join([*parts, p.thread] if p.thread else parts)


def _mark(survey: Survey, p: Paper) -> str:
    """What stands before the title of a paper when there is something to mind."""
    marks: list[str] = []
    # S2 gives an article that can be read already the date of the issue to print it.
    if is_after(p.date, survey.today):
        marks.append("date of an issue to come")
    if p in survey.must_include.values():
        marks.append("must-include")
    elif survey.is_outside(p):
        marks.append("outside the years")
    elif not p.date and survey.config.years != Years():
        marks.append("maybe outside the years")
    if p.reading_pass >= DEEP_READ and not p.grade:
        marks.append("read in depth, no grade")
    if not p.about:
        marks.append("no abstract")
    return "".join(f"[{mark}] " for mark in marks)


# The columns of a list. `show --help` says what they hold, once for all lists.
_CITES_HERE = "cites here"
_STATE = "grade, pass, thread"


def _columns(*, cites_here: bool = False, state: bool = True) -> list[str]:
    """What a list shows of each paper."""
    here, judged = [_CITES_HERE] * cites_here, [_STATE] * state
    return ["id", *here, "date", "cites", *judged, "title"]


def _rows(
    survey: Survey, papers: Iterable[Paper], columns: Sequence[str]
) -> Iterator[str]:
    ties = survey.connections() if _CITES_HERE in columns else {}
    for p in papers:
        cells = {
            "id": survey.short_id(p),
            _CITES_HERE: str(ties[p.id].citing) if ties else "",
            "date": p.date or "?",
            "cites": str(p.cites),
            _STATE: _state(p),
            "title": _mark(survey, p) + p.title[:_TITLE],
        }
        yield "|".join(cells[column] for column in columns)


# How many characters of papers one output has. Claude sees that of a command up to some
# 30,000, and a mark of its own in place of the rest.
_FITS = 25_000


def _fitting(texts: Iterable[str]) -> int:
    """How many of these, from the first on, are one output. One is, however long."""
    return max(1, sum(end <= _FITS for end in accumulate(map(len, texts))))


def _block(survey: Survey, p: Paper) -> str:
    """A paper with what a grade goes by."""
    head = [
        survey.short_id(p),
        p.date or "?",
        _state(p),
        _mark(survey, p) + p.title,
    ]
    about = [line for line in (p.about, p.address) if line]
    return "\n".join([f"### {' · '.join(head)}", *about, ""])


def show_papers(survey: Survey, tokens: Sequence[str]) -> int:
    """The papers with these ids, each with its abstract, as many as fit in one output.
    An id that names none is told, and costs none of the others."""
    papers, errors = survey.find_each(tokens)
    if not papers:
        views = f"besides ids, show takes one view: {', '.join(VIEWS)}"
        raise SurveyError("\n".join([*errors, views]))
    blocks = [_block(survey, p) for p in papers]
    fit = _fitting(blocks)
    for block in blocks[:fit]:
        say(block)
    if others := [survey.short_id(p) for p in papers[fit:]]:
        why = f"shows the other {len(others)}, which do not fit in one output"
        say(next_step(why, "show", survey.dir, *others))
    else:
        say(next_step(f"takes '{LINE}' lines", "triage", survey.dir))
    for error in errors:
        warn(error)
    return 1 if errors else 0


# What a list repeats of the frame: the fine print, which decides a grade and is the
# first thing to fade from mind. Whoever grades knows the question.
_FINE_PRINT = ("scope", "criterion")


def show(survey: Survey, view: View, only: Filter, order: Order) -> int:
    """List the papers of a view, a line for each. Of the frontier no more than fits in
    one output, as one line can grade all on it, and so what was cut out of it."""
    ranked = _ranked(survey, view, order)
    papers = [p for p in ranked if only.takes(p)]
    shown = papers[: only.top]
    columns = _columns(
        cites_here=view == "hubs" or order == "foundations", state=view != "frontier"
    )
    rows = list(_rows(survey, shown, columns))
    why = ""
    if view == "frontier" and (fit := _fitting(rows)) < len(rows):
        del shown[fit:], rows[fit:]
        why = ", as more do not fit in one output"
    if view != "survey":  # these have their grades
        for name, text in survey.config.aims:
            if name in _FINE_PRINT:
                say(f"# {name}: {text}")
    goes_by = OWN_ORDER.get(view) or ORDERS[order]
    if goes_by is _PROMISE and survey.to_regrade:
        goes_by = _PROMISE_IN_DOUBT
    count = f"{len(papers)}, {len(shown)} shown{why}"
    say(f"# {view} ({count}): {VIEWS[view]}, by {goes_by}")
    if not shown:
        return 0
    say(f"# {'|'.join(columns)}")
    for row in rows:
        say(row)
    if view == "frontier":
        is_whole = len(papers) == len(ranked)
        if rest := reading.remember(survey, shown, from_the_top=is_whole):
            # A row like the others, so that what picks out or shortens rows keeps it.
            say(f"{rest}|all of the above without a line of their own")
    if view == "survey":
        say_next(survey, "names the ones to read", "note", survey.dir, "ID")
    elif view != "hubs":
        say(next_step(f"takes '{LINE}' lines", "triage", survey.dir))
    if view == "regrade":
        hold = "says that the others hold, once two lists in a row moved none"
        say(next_step(hold, "init", survey.dir, "--grades-hold"))
    return 0


# -- recording grades ----------------------------------------------------------------
def _judgement(survey: Survey, line: str) -> tuple[list[str], Triage, list[str]]:
    """What one line says, of which papers, and every problem with it but for a thread
    that the survey does not have."""
    match line.split():
        case [_, _, word, *_] if word in _OLD_WORDS - survey.config.threads.keys():
            now = f"the grade says it all, and {IN_SURVEY} and up is in the survey"
            problem = f"want '{LINE}' without {word!r}, as {now}"
            return [], Triage(), [f"{problem}: got {line.strip()!r}"]
        case [token, grade, *rest] if len(rest) <= 1:
            pass
        case _:
            return [], Triage(), [f"want '{LINE}', got {line.strip()!r}"]
    problems: list[str] = []
    papers: list[Paper] = []
    try:
        is_list = token.startswith(REST)
        papers = reading.listed(survey, token) if is_list else [survey.find(token)]
    except SurveyError as e:
        problems.append(str(e))
    # "-" leaves that part as it is.
    if grade not in {"-", *map(str, GRADES)}:
        problems.append(f"the grade must be 1-5 or -, got {grade!r}")
    said = Triage(
        grade=next((g for g in GRADES if str(g) == grade), None),
        thread=next((t for t in rest if t != "-"), None),
    )
    return [p.id for p in papers], said, problems


def _with_kept(survey: Survey, text: str) -> Iterator[tuple[str, str]]:
    """Each line of `text` without its comment, and where it stands. A name of lines
    that were kept gives these, but only when others came with it to stand for what was
    wrong. Else the rest of a list would take in their papers."""
    lines = {
        n: written
        for n, line in enumerate(text.splitlines(), 1)
        if (written := line.partition("#")[0].strip())
    }
    names = dict.fromkeys(line for line in lines.values() if line.startswith(KEPT))
    if graded := [name for name in names if len(name.split()) > 1]:
        msg = f"{graded[0]!r}: these lines have their grades, so give the name alone"
        raise SurveyError(msg)
    kept = {name: reading.kept_lines(survey, name) for name in names}
    to_mend = sum(wrong for _, wrong in kept.values())
    if sum(line not in kept for line in lines.values()) < to_mend:
        those = " and ".join(kept)
        msg = f"{those} came with {to_mend} wrong line(s): send these too, mended"
        raise SurveyError(msg)
    for n, line in lines.items():
        if line in kept:
            yield from ((f"line {n}, {each!r}", each) for each in kept[line][0])
        else:
            yield f"line {n}", line


def triage(survey: Survey, text: str) -> int:
    """Record the judgements in `text`, a line each ('#' starts a comment). A line for
    the rest of a list leaves out the papers with a line of their own.

    When one is wrong none is recorded: it may be for a paper that the rest would take
    in, and what was read in one go counts as one. The others are kept under a name, so
    that the wrong ones are all there is to send again."""
    judgements: list[tuple[str, Triage]] = []
    for_rest: list[tuple[str, Triage]] = []
    errors: list[str] = []
    fine: list[str] = []
    missing: dict[str, None] = {}  # threads, each once however many lines name it
    for where, written in _with_kept(survey, text):
        pids, said, problems = _judgement(survey, written)
        if said.thread and (unknown := survey.config.no_thread(said.thread)):
            problems.append(unknown)
            missing[said.thread] = None
        if problems:
            errors.append(f"{where}: {'; '.join(problems)}")
        else:
            fine.append(written)
            those = for_rest if written.startswith(REST) else judgements
            those += [(pid, said) for pid in pids]
    if errors:
        steps = [survey.step_to_define(tid) for tid in missing]
        if fine:
            name = reading.keep_lines(survey, fine, to_mend=len(errors))
            what = f"takes the line {name!r} for the {len(fine)} without a mistake"
            again = f"{what}, and the {len(errors)} above once mended"
            steps.append(next_step(again, "triage", survey.dir))
        raise SurveyError("\n".join([*errors, "nothing recorded", *steps]))
    alone = {pid for pid, _ in judgements}
    judgements += [(pid, said) for pid, said in for_rest if pid not in alone]
    if not judgements:
        msg = f"nothing to record: write a '{LINE}' line per paper to standard input"
        raise SurveyError(msg)
    regraded = [survey.papers[pid] for pid in {pid for pid, t in judgements if t.grade}]
    _ = reading.judge(survey, judgements)
    tally = by_grade((t.grade for _, t in judgements), none="with the grade as it was")
    say(f"recorded {len(judgements)} paper(s): {tally}")
    if outside := sum(map(survey.is_outside, regraded)):
        say(
            f"{outside} of them are from outside the years",
            f"{survey.config.years.text}, so they stay out all the same: seed --id",
            "lets one in",
        )
    was_in = {
        p.id: p.grade >= IN_SURVEY
        for p in regraded
        if p.grade and not survey.is_outside(p)
    }
    if was_in:
        now_in = {p.id for p in survey.graded(IN_SURVEY)}
        came = sum(pid in now_in and not was for pid, was in was_in.items())
        went = sum(pid not in now_in and was for pid, was in was_in.items())
        say(
            f"{len(was_in)} had a grade before: {came} of them came into the survey,",
            f"and {went} went out",
        )
    say_search(survey)
    return 0


def set_aside(survey: Survey, *, reviewed: bool, early: bool) -> int:
    """Set aside what is left of the frontier, and say what that rests on."""
    done = reading.set_aside(survey, reviewed=reviewed, early=early)
    say(f"set aside {done.count} paper(s)")
    if done.count and done.stretch and not reviewed:
        why = rests_on(done.stretch)
        say(f"nobody read them, even by title. They were left {why}")
    say_search(survey)
    return 0


# -- records of one work -------------------------------------------------------------
def dupes(survey: Survey, apart: Sequence[str]) -> int:
    """Report the papers that are one work, and those that may be. Or note that those
    that are `apart` are not, which leaves the other groups as they were reported."""
    if apart:
        papers = survey.find_all(apart)
        if len(papers) == 1:
            msg = "name the papers of a group that are works of their own, two or more"
            raise SurveyError(msg)
        one_work.keep_apart(survey, papers)
        say(f"noted that these {len(papers)} are works of their own")
        return 0

    def report(same: Duplicates) -> list[str]:
        say(f"{same.reason}:")
        for row in _rows(survey, same.papers, _columns()):
            say(f"  {row}")
        return [survey.short_id(p) for p in same.papers]

    certain = one_work.duplicates(survey)
    # `one_work.duplicates` has the rule in full.
    say(f"# {len(certain)} group(s) with one arXiv id, DOI, or title and author")
    for same in certain:
        _ = report(same)
    if certain:
        say(next_step("folds each of these groups into one", "merge", survey.dir))
    alike = one_work.look_alikes(survey, _SAME_TITLE)
    say(f"# {len(alike)} group(s) that may be one work by their titles: check each")
    for same in alike:
        ids = report(same)
        say(next_step("if they are one work", "merge", survey.dir, *ids))
        say(next_step("if they are not", "dupes", survey.dir, "--apart", *ids))
    return 0


def merge(survey: Survey, tokens: Sequence[str]) -> int:
    """Fold papers into the first one named. When none is named, fold every group that
    `dupes` is certain of."""
    if tokens:
        keep = survey.find(tokens[0])
        others = [p for p in survey.find_all(tokens) if p.id != keep.id]
        if not others:
            msg = "name the paper to keep and then the ones to fold into it"
            raise SurveyError(msg)
        groups = [(keep, others)]
    else:
        groups = [
            (d.papers[0], list(d.papers[1:])) for d in one_work.duplicates(survey)
        ]
    for into, others in groups:
        one_work.merge(survey, into.id, [p.id for p in others])
        say(f"folded {len(others)} into {survey.short_id(into)} ({into.title})")
    if not groups:
        say("nothing to fold: no papers are certain to be one work")
    if notes.shared(survey, notes.read_notes(survey)):
        names = "names the work that has two notes, as a merge leaves these alone"
        say(next_step(names, "check-notes", survey.dir))
    return 0
