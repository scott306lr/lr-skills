"""Judge papers: list them, record their grades, and fold records of one work."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

from paper_survey import notes
from paper_survey.folder import (
    DEEP_READ,
    GRADES,
    IN_SURVEY,
    Duplicates,
    Entry,
    Order,
    Paper,
    Survey,
    SurveyError,
    Triage,
)
from paper_survey.status import by_grade, say_search
from paper_survey.world import next_step, say

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

# -- listing papers ------------------------------------------------------------------
View = Literal["frontier", "survey", "left-out", "hubs"]
VIEWS: Mapping[View, str] = {
    "frontier": "papers nobody has judged yet",
    "survey": f"papers in the survey, which have grade {IN_SURVEY} and up",
    "left-out": f"papers with a grade below {IN_SURVEY}, read or not",
    "hubs": "what the survey builds on, whatever its grade: the papers it cites most",
}


class _GoesBy(NamedTuple):
    """What an order goes by."""

    what: str
    column: str | None = None  # that shows it, when not every list has that one


# The views that have one order, which is their own. The papers that are not in the
# survey come as they are likely to belong there. Of those left out, the grade does not
# count, as a rule may have given it to a paper that nobody read.
_PROMISE = _GoesBy("words and weight together", "words")
OWN_ORDER: Mapping[View, _GoesBy] = {
    "frontier": _PROMISE,
    "left-out": _PROMISE,
    "hubs": _GoesBy("in-cites", "in-cites"),
}
# The others go by the grade first, and within a grade by this.
_WITHIN_GRADE: Mapping[Order, _GoesBy] = {
    "links": _GoesBy("weight"),
    "foundations": _GoesBy("in-cites", "in-cites"),
    "recent": _GoesBy("year"),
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
    top: int | None = None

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


def _state(p: Paper) -> str:
    """How a paper was judged and read so far."""
    parts = [str(p.grade or "-"), f"p{p.reading_pass}"]
    return " ".join([*parts, p.thread] if p.thread else parts)


def _mark(survey: Survey, p: Paper) -> str:
    """What stands before the title of a paper that the human named."""
    return "[must-include] " if p in survey.must_include.values() else ""


def _columns(more: str | None = None) -> list[str]:
    """The columns of a list, with one `more` if its order goes by that."""
    extra = [more] if more else []
    return ["id", "conn", "weight", *extra, "year", "cites", "state", "title"]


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
        "year": str(p.year or "?"),
        "cites": str(p.cites),
        "state": _state(p),
        "title": _mark(survey, p) + p.title[:_TITLE],
    }
    return "|".join(cells[column] for column in columns)


def _block(survey: Survey, entry: Entry, rank: int) -> str:
    """A paper with its abstract."""
    p, tie = entry.paper, entry.tie
    authors = p.authors[0].split()[-1] if p.authors and p.authors[0] else "?"
    authors += " et al." if len(p.authors) > 1 else ""
    link = p.url
    if p.doi:
        link = f"https://doi.org/{p.doi}"
    if p.arxiv:
        link = f"https://arxiv.org/abs/{p.arxiv}"
    influential = "?" if p.influential_cites is None else p.influential_cites
    words = f", words {entry.by_words}" if entry.by_words else ""
    about = " ".join((p.abstract or p.tldr).split()) or "(no abstract)"
    return (
        f"### {rank}. {_mark(survey, p)}{p.title}\n"
        f"- {authors}, {p.year or '?'} · {p.venue or 'preprint'} · {p.cites} cites "
        f"({influential} influential) · conn {tie.conn} "
        f"({tie.citing} cite it), weight {tie.weight:.2f}{words}\n"
        f"- id {p.id} · {_state(p)} · via {p.found_via or '?'} · {link}\n"
        f"- {about}\n"
    )


def show(survey: Survey, view: View, only: Filter, order: Order, *, full: bool) -> int:
    """List the papers of a view: a line for each, or with `full` a paragraph."""
    entries = [e for e in _ranked(survey, view, order) if only.takes(e)]
    shown = entries[: only.top]
    for name, text in survey.config.aims:
        say(f"# {name}: {text}")
    own = OWN_ORDER.get(view)
    goes_by = own or _WITHIN_GRADE[order]
    by = goes_by.what if own else f"grade, then {goes_by.what}"
    say(f"# {view} ({len(entries)}, {len(shown)} shown): {VIEWS[view]}, by {by}")
    columns = _columns(goes_by.column)
    if shown and not full:
        say(f"# {_legend(columns)}")
    for rank, entry in enumerate(shown, 1):
        say(_block(survey, entry, rank) if full else _row(survey, entry, columns))
    if not shown:
        return 0
    if view == "survey":
        choose = "names the ones to read: some of each thread, and the counter-papers"
        say(next_step(choose, "note", survey.dir, "ID"))
    elif view != "hubs":
        say(next_step(f"takes '{LINE}' lines", "triage", survey.dir))
    return 0


# -- recording grades ----------------------------------------------------------------
def _judgement(survey: Survey, line: str) -> tuple[str, Triage, list[str]]:
    """What one line says, of which paper, and every problem with it but for a thread
    that the survey does not have."""
    match line.split():
        case [_, _, word, *_] if word in _OLD_WORDS - survey.config.threads.keys():
            now = f"the grade says it all, and {IN_SURVEY} and up is in the survey"
            problem = f"want '{LINE}' without {word!r}, as {now}"
            return "", Triage(), [f"{problem}: got {line.strip()!r}"]
        case [token, grade, *rest] if len(rest) <= 1:
            pass
        case _:
            return "", Triage(), [f"want '{LINE}', got {line.strip()!r}"]
    problems: list[str] = []
    pid = ""
    try:
        pid = survey.find(token).id
    except SurveyError as e:
        problems.append(str(e))
    # "-" leaves that part as it is.
    if grade not in {"-", *map(str, GRADES)}:
        problems.append(f"the grade must be 1-5 or -, got {grade!r}")
    said = Triage(
        grade=next((g for g in GRADES if str(g) == grade), None),
        thread=next((t for t in rest if t != "-"), None),
    )
    return pid, said, problems


def triage(survey: Survey, text: str) -> int:
    """Record the judgements in `text`, a line each ('#' starts a comment). When one is
    wrong none is recorded, so that the same text can be corrected and sent again."""
    judgements: list[tuple[str, Triage]] = []
    errors: list[str] = []
    missing: dict[str, None] = {}  # threads, each once however many lines name it
    for n, line in enumerate(text.splitlines(), 1):
        if written := line.partition("#")[0].strip():
            pid, said, problems = _judgement(survey, written)
            if said.thread and (unknown := survey.config.no_thread(said.thread)):
                problems.append(unknown)
                missing[said.thread] = None
            if problems:
                errors.append(f"line {n}: {'; '.join(problems)}")
            else:
                judgements.append((pid, said))
    if errors:
        steps = map(survey.step_to_define, missing)
        raise SurveyError("\n".join([*errors, "nothing recorded", *steps]))
    if not judgements:
        msg = f"nothing to record: write a '{LINE}' line per paper to standard input"
        raise SurveyError(msg)
    _ = survey.triage(judgements)
    tally = by_grade((t.grade for _, t in judgements), none="with the grade as it was")
    say(f"recorded {len(judgements)} paper(s): {tally}")
    say_search(survey)
    return 0


def discard_rest(
    survey: Survey,
    max_conn: int | None,
    not_title: Sequence[str],
    *,
    reviewed: bool,
    dry_run: bool,
) -> int:
    """Set aside the frontier papers with few ties to the survey, or with no `max_conn`
    all."""
    gone = survey.discard_rest(
        max_conn=max_conn, spare=not_title, reviewed=reviewed, dry_run=dry_run
    )
    how = "" if reviewed else " that nobody read, even by title"
    if dry_run:
        left = len(survey.frontier) - len(gone)
        say(f"would set aside {len(gone)} paper(s){how}, and leave {left} to judge")
        return 0
    say(f"set aside {len(gone)} paper(s){how}")
    say_search(survey)
    return 0


# -- records of one work -------------------------------------------------------------
def dupes(survey: Survey) -> int:
    """Report the papers that are one work, and those that may be."""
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
