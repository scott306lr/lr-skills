"""Judge papers: list them, record their grades, and fold records of one work."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import accumulate, zip_longest
from typing import TYPE_CHECKING, Literal, NamedTuple, cast

from paper_survey import notes
from paper_survey.folder import (
    DEEP_READ,
    GRADES,
    IN_SURVEY,
    LISTED,
    REST,
    Duplicates,
    Entry,
    Order,
    Paper,
    Survey,
    SurveyError,
    Triage,
)
from paper_survey.status import by_grade, rests_on, say_next, say_search
from paper_survey.world import next_step, say, warn

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

# -- listing papers ------------------------------------------------------------------
View = Literal["frontier", "survey", "left-out", "hubs", "regrade"]
VIEWS: Mapping[View, str] = {
    "frontier": "papers nobody has judged yet",
    "survey": f"papers in the survey, which have grade {IN_SURVEY} and up",
    "left-out": f"papers with a grade below {IN_SURVEY}, read or not",
    "hubs": "what the survey builds on, whatever its grade: the papers it cites most",
    "regrade": "papers graded before the question, scope, target or criteria changed",
}


def view_named(words: Sequence[str]) -> View | None:
    """The view that these words of the command line name, or None, as when they are
    ids."""
    is_view = len(words) == 1 and words[0] in VIEWS
    return cast("View", words[0]) if is_view else None


class _GoesBy(NamedTuple):
    """What an order goes by."""

    what: str
    column: str | None = None  # that shows it, when not every list has that one


# The views that have one order, which is their own. The papers that are not in the
# survey come as they are likely to belong there. Of those left out, the grade does not
# count, as a rule may have given it to a paper that nobody read.
_PROMISE = _GoesBy("words and weight together", "words")
# While grades are in doubt, the ties to the papers that have them are no guide.
_PROMISE_IN_DOUBT = _GoesBy("words alone, as there are papers to regrade", "words")
# The papers to grade again come as their grade is likely to change, by the same order.
_DOUBT = _GoesBy(
    "doubt: the last of the survey and the first left out, in turn", "words"
)
OWN_ORDER: Mapping[View, _GoesBy] = {
    "frontier": _PROMISE,
    "left-out": _PROMISE,
    "hubs": _GoesBy("in-cites", "in-cites"),
    "regrade": _DOUBT,
}
# The others go by the one that is asked for.
_ASKED_FOR: Mapping[Order, _GoesBy] = {
    "links": _GoesBy("grade, then weight"),
    "foundations": _GoesBy("grade, then in-cites", "in-cites"),
    "recent": _GoesBy("date, whatever the grade"),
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
    min_conn: int = 0
    min_grade: int = 0
    to_read: bool = False
    top: int = LISTED

    def takes(self, entry: Entry) -> bool:
        """Whether to list this paper, but for `top`."""
        p = entry.paper
        return (
            entry.tie.conn >= self.min_conn
            and (p.grade or 0) >= self.min_grade
            and not (self.to_read and p.reading_pass >= DEEP_READ)
            and (not self.title or p.title_has(self.title))
            and not p.title_has(self.not_title)
        )


def _entries(survey: Survey, papers: Iterable[Paper]) -> list[Entry]:
    ties = survey.connections()
    return [Entry(p, ties[p.id]) for p in papers]


def _ranked(survey: Survey, view: View, order: Order) -> list[Entry]:
    """All papers of a view. `order` is for the view that has none of its own. The hubs
    have one, as they are there to find what the survey builds on and leaves out, which
    a low grade would hide."""
    match view:
        case "survey":
            papers = survey.by_importance(survey.graded(IN_SURVEY), order)
            return _entries(survey, papers)
        case "hubs":
            cited = _entries(survey, survey.papers.values())
            return sorted(
                (e for e in cited if e.tie.citing),
                key=lambda e: (-e.tie.citing, -e.tie.weight, e.paper.id),
            )
        case "frontier" | "left-out":
            papers = survey.frontier if view == "frontier" else survey.left_out
            return survey.by_promise(papers)
        case "regrade":
            old = survey.by_promise(survey.to_regrade)
            inside = [e for e in reversed(old) if (e.paper.grade or 0) >= IN_SURVEY]
            outside = [e for e in old if (e.paper.grade or 0) < IN_SURVEY]
            return [e for pair in zip_longest(inside, outside) for e in pair if e]


def _state(p: Paper) -> str:
    """How a paper was judged and read so far."""
    parts = [str(p.grade or "-"), f"p{p.reading_pass}"]
    return " ".join([*parts, p.thread] if p.thread else parts)


def _mark(survey: Survey, p: Paper) -> str:
    """What stands before the title of a paper that the human named, that the years of
    the survey leave out, or whose date is no sign that it is the newest."""
    ahead = "[dated ahead] " if survey.is_ahead(p) else ""
    if survey.is_outside(p):
        return f"{ahead}[outside the years] "
    named = p in survey.must_include.values()
    return f"{ahead}[must-include] " if named else ahead


def _columns(more: str | None = None) -> list[str]:
    """The columns of a list, with one `more` if its order goes by that."""
    extra = [more] if more else []
    return ["id", "conn", "weight", *extra, "date", "cites", "state", "title"]


def _legend(columns: Sequence[str]) -> str:
    """What the columns are, where the name of one does not say it."""
    meanings = {
        "conn": "how many papers in the survey it cites or is cited by",
        "weight": "conn, with a tie worth less the more its cited paper is cited",
        "words": (
            "its place among all of these, before any filter, by how its title and "
            "abstract alone read, against those you graded and the question; equal "
            "ones share the last place"
        ),
        "in-cites": "how many papers in the survey cite it",
        "date": "when it first came out, be it as a preprint",
        "state": "grade, reading pass (p0: nobody read it), thread",
    }
    told = "; ".join(f"{c}: {meanings[c]}" for c in columns if c in meanings)
    return f"{'|'.join(columns)}   ({told})"


def _row(survey: Survey, entry: Entry, columns: Sequence[str]) -> str:
    p, tie = entry.paper, entry.tie
    cells = {
        "id": survey.short_id(p),
        "conn": str(tie.conn),
        "weight": f"{tie.weight:.2f}",
        "words": str(entry.by_words),
        "in-cites": str(tie.citing),
        "date": p.date or "?",
        "cites": str(p.cites),
        "state": _state(p),
        "title": _mark(survey, p) + p.title[:_TITLE],
    }
    return "|".join(cells[column] for column in columns)


# How many characters of papers one output has. Claude sees that of a command up to some
# 30,000, and a mark of its own in place of the rest.
_FITS = 25_000


def _block(survey: Survey, p: Paper) -> str:
    """A paper with what a grade goes by."""
    head = [
        survey.short_id(p),
        p.date or "?",
        _state(p),
        _mark(survey, p) + p.title,
    ]
    return f"### {' · '.join(head)}\n{p.about or '(no abstract)'}\n"


def show_papers(survey: Survey, tokens: Sequence[str]) -> int:
    """The papers with these ids, each with its abstract, as many as fit in one output.
    An id that names none is told, and costs none of the others."""
    papers, errors = survey.find_each(tokens)
    if not papers:
        views = f"besides ids, show takes one view: {', '.join(VIEWS)}"
        raise SurveyError("\n".join([*errors, views]))
    blocks = [_block(survey, p) for p in papers]
    ends = accumulate(map(len, blocks))
    fit = max(1, sum(end <= _FITS for end in ends))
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


def show(survey: Survey, view: View, only: Filter, order: Order) -> int:
    """List the papers of a view, a line for each."""
    entries = [e for e in _ranked(survey, view, order) if only.takes(e)]
    shown = entries[: only.top]
    for name, text in survey.config.aims:
        say(f"# {name}: {text}")
    own = OWN_ORDER.get(view)
    if own is _PROMISE and survey.to_regrade:
        own = _PROMISE_IN_DOUBT
    goes_by = own or _ASKED_FOR[order]
    count = f"{len(entries)}, {len(shown)} shown"
    say(f"# {view} ({count}): {VIEWS[view]}, by {goes_by.what}")
    columns = _columns(goes_by.column)
    if shown:
        say(f"# {_legend(columns)}")
    for entry in shown:
        say(_row(survey, entry, columns))
    if not shown:
        return 0
    if view == "survey":
        say_next(survey, "names the ones to read", "note", survey.dir, "ID")
    elif view != "hubs":
        takes = f"takes '{LINE}' lines"
        if view == "frontier" and (
            rest := survey.remember_list([entry.paper for entry in shown])
        ):
            takes += f"; the ID {rest} is all papers above without a line of their own"
        say(next_step(takes, "triage", survey.dir))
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
        papers = survey.listed(token) if is_list else [survey.find(token)]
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


def triage(survey: Survey, text: str) -> int:
    """Record the judgements in `text`, a line each ('#' starts a comment). A line for
    the rest of a list leaves out the papers with a line of their own. When one is wrong
    none is recorded, so that the same text can be corrected and sent again."""
    judgements: list[tuple[str, Triage]] = []
    for_rest: list[tuple[str, Triage]] = []
    errors: list[str] = []
    missing: dict[str, None] = {}  # threads, each once however many lines name it
    for n, line in enumerate(text.splitlines(), 1):
        if written := line.partition("#")[0].strip():
            pids, said, problems = _judgement(survey, written)
            if said.thread and (unknown := survey.config.no_thread(said.thread)):
                problems.append(unknown)
                missing[said.thread] = None
            if problems:
                errors.append(f"line {n}: {'; '.join(problems)}")
            else:
                those = for_rest if written.startswith(REST) else judgements
                those += [(pid, said) for pid in pids]
    if errors:
        steps = map(survey.step_to_define, missing)
        raise SurveyError("\n".join([*errors, "nothing recorded", *steps]))
    alone = {pid for pid, _ in judgements}
    judgements += [(pid, said) for pid, said in for_rest if pid not in alone]
    if not judgements:
        msg = f"nothing to record: write a '{LINE}' line per paper to standard input"
        raise SurveyError(msg)
    regraded = [survey.papers[pid] for pid in {pid for pid, t in judgements if t.grade}]
    _ = survey.triage(judgements)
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
    done = survey.set_aside(reviewed=reviewed, early=early)
    say(f"set aside {done.count} paper(s)")
    if done.count and done.stretch and not reviewed:
        why = rests_on(done.stretch)
        say(f"nobody read them, even by title. They were left {why}")
    say_search(survey)
    return 0


# -- records of one work -------------------------------------------------------------
def dupes(survey: Survey, apart: Sequence[str]) -> int:
    """Report the papers that are one work, and those that may be, once those that are
    `apart` are noted."""
    if apart:
        papers = survey.find_all(apart)
        if len(papers) == 1:
            msg = "name the papers of a group that are works of their own, two or more"
            raise SurveyError(msg)
        survey.keep_apart(papers)
    ties = survey.connections()

    def report(same: Duplicates) -> list[str]:
        say(f"{same.reason}:")
        for p in same.papers:
            say(f"  {_row(survey, Entry(p, ties[p.id]), _columns())}")
        return [survey.short_id(p) for p in same.papers]

    certain = survey.duplicates()
    say(f"# {len(certain)} group(s) with one arXiv id, DOI, or title and year")
    for same in certain:
        _ = report(same)
    if certain:
        say(next_step("folds each of these groups into one", "merge", survey.dir))
    alike = survey.look_alikes(_SAME_TITLE)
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
        groups = [(d.papers[0], list(d.papers[1:])) for d in survey.duplicates()]
    for into, others in groups:
        survey.merge(into.id, [p.id for p in others])
        keep = survey.find(into.id)  # an earlier group may have folded it
        say(f"folded {len(others)} into {survey.short_id(keep)} ({keep.title})")
    if not groups:
        say("nothing to fold: no papers are certain to be one work")
    if notes.shared(survey, notes.read_notes(survey)):
        names = "names the work that has two notes, as a merge leaves these alone"
        say(next_step(names, "check-notes", survey.dir))
    return 0
