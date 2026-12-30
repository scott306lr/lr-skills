"""Reading the papers that wait for a grade, from the top of their list.

The stop rule needs to know how many were read in a row, from the top and blindly. So
this keeps what each list showed, notes which of the papers on one got their grades in
its order, and says when the rest may go unread.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.folder import SurveyError
from paper_survey.papers import GRADES, IN_SURVEY, TO_TRACE, as_paper
from paper_survey.ranking import by_promise
from paper_survey.stopping import enough
from paper_survey.world import next_step, save_text, saved_json

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from paper_survey.folder import Contents, Survey
    from paper_survey.papers import Paper


@dataclass(frozen=True)
class Triage:
    """A judgement of one paper. None leaves that part as it is."""

    grade: int | None = None  # brings the paper to pass 1 at least
    reading_pass: int | None = None
    thread: str | None = None


@dataclass(frozen=True)
class Stretch:
    """The papers read one after another, from the top of the frontier, since the last
    one of this grade and up."""

    lowest: int  # the grade
    read: int
    enough: int  # that many in a row, and the rest may go unread
    left: int  # the rest, but for papers that the user named or someone has read

    @property
    def is_enough(self) -> bool:
        """Whether there is a rest, and it may go unread."""
        return self.left > 0 and self.read >= self.enough

    @property
    def takes_all(self) -> bool:
        """Whether every paper that is left has to be read."""
        return self.enough >= self.read + self.left

    @property
    def so_far(self) -> str:
        """How far that is, in words."""
        row = f"{self.read} titles in a row from the top are below grade {self.lowest}"
        if self.takes_all:
            return f"{row}, and none of the rest may go unread yet"
        return f"{row}, and it takes {self.enough} to leave the rest unread"


@dataclass(frozen=True)
class SetAside:
    """What was left of the frontier and got the lowest grade, as it is on record."""

    date: str
    count: int
    reviewed: bool  # someone had read the titles
    stretch: Stretch | None  # before it; None when it went by the rule from before that
    # That rule spared papers with more ties to the survey, and titles that fit a regex.
    max_conn: int | None
    unless_title: str

    @property
    def is_early(self) -> bool:
        """Whether the papers were left unread without leave of the stop rule, as they
        were by any rule from before it."""
        return not self.reviewed and not (self.stretch and self.stretch.is_enough)


# -- lists that were shown, and lines to send again ----------------------------------
# How the names of a list and of kept lines of `triage` begin. No id does so.
REST = "rest-"
_OF_A_PART = f"{REST}of-"  # as of the titles with some word, and not from the top
KEPT = "lines-"
_SHORT = 8  # so much of a hash tells the lists of a survey apart


def remember(survey: Survey, papers: Sequence[Paper], *, from_the_top: bool) -> str:
    """Keep a list of the frontier that was shown. Returns the name that `listed`
    takes, or "" in a folder that nobody may write to. The name comes from what is
    on the list, so that only who saw its end can know it, and it means that list
    for good. A list is not `from_the_top` when it passes papers over."""
    try:
        kind = REST if from_the_top else _OF_A_PART
        return _keep(survey, kind, [p.id for p in papers])
    except OSError:
        return ""


def listed(survey: Survey, name: str) -> list[Paper]:
    """The papers of the list with this name that have no grade yet. Raises
    SurveyError when no list had it."""
    kept = _kept(survey, name)
    if kept is None:
        msg = f"no list ended with {name!r}: list again"
        raise SurveyError(msg)
    waiting = {p.id for p in survey.frontier}
    papers = {p.id: p for pid in kept if (p := survey.get(pid))}
    return [p for pid, p in papers.items() if pid in waiting]


def keep_lines(survey: Survey, lines: Sequence[str], to_mend: int) -> str:
    """Keep lines that came with some that are still `to_mend`. Returns the name
    that `kept_lines` takes, which means these for good."""
    return _keep(survey, KEPT, [str(to_mend), *lines])


def kept_lines(survey: Survey, name: str) -> tuple[list[str], int]:
    """The lines with this name, and how many others were to mend. Raises
    SurveyError when there are none."""
    kept = _kept(survey, name)
    if kept is None:
        msg = f"no lines were kept as {name!r}: send them all"
        raise SurveyError(msg)
    to_mend, *lines = kept
    return lines, int(to_mend)


def _keep(survey: Survey, kind: str, texts: Sequence[str]) -> str:
    written = json.dumps(texts)
    name = kind + hashlib.sha256(written.encode()).hexdigest()[:_SHORT]
    save_text(survey.files.cache / name, written)
    return name


def _kept(survey: Survey, name: str) -> list[str] | None:
    kinds = f"{REST}|{_OF_A_PART}|{KEPT}"
    if not re.fullmatch(rf"({kinds})\w+", name):  # so it is no path
        return None
    return cast("list[str] | None", saved_json(survey.files.cache / name))


# -- grades --------------------------------------------------------------------------
def judge(survey: Survey, judgements: Iterable[tuple[str, Triage]]) -> int:
    """Record judgements of papers, by id, one after the other. Returns how many
    papers changed."""
    with survey.change() as c:
        judged: set[str] = set()
        for pid, t in judgements:
            r = c.record(pid)
            judged.add(r["paperId"])
            if t.grade is not None:
                c.grade(r["paperId"], t.grade)
                r["pass"] = max(r.get("pass") or 0, 1)
            if t.reading_pass is not None:
                r["pass"] = t.reading_pass
            if t.thread is not None:
                r["thread"] = t.thread
        now = {pid: as_paper(c.papers[pid]) for pid in judged}
        _draw(survey, c, {pid for pid, p in now.items() if p.grade is not None})
        return sum(paper != survey.papers[pid] for pid, paper in now.items())


def _draw(survey: Survey, c: Contents, graded: Collection[str]) -> None:
    """Note which of these papers were read from the top of the frontier: those up
    to the first that was passed over. What lies below it says nothing of the rest,
    when the rest holds one that looked better. Those that are never set aside may
    be passed over, and are no part of the list that this is about.

    One that no list showed from the top was found in another way, as by a word of
    its title. So it was not drawn blindly, even if it is the next one."""
    rest = {p.id for p in survey.rest}
    if rest.isdisjoint(graded):
        return
    shown = _listed_from_the_top(survey)
    place = c.last_drawn
    for pid in (p.id for p in by_promise(survey, survey.frontier) if p.id in rest):
        if pid not in graded:
            break
        if pid in shown:
            place += 1
            c.papers[pid]["drawn"], c.papers[pid]["drawn_for"] = place, c.frames.now


def _listed_from_the_top(survey: Survey) -> set[str]:
    """The papers on any list that `remember` was given as from the top."""
    names = (path.name for path in survey.files.cache.glob(f"{REST}*"))
    lists = (_kept(survey, n) or [] for n in names if not n.startswith(_OF_A_PART))
    return {p.id for pids in lists for pid in pids if (p := survey.get(pid))}


# -- when the rest may go unread -----------------------------------------------------
class _Rule(TypedDict, total=False):
    date: str
    count: int
    reviewed: bool
    read_in_a_row: int
    enough_in_a_row: int
    # The grade from which papers ended the row. Missing when it was that of a paper in
    # the survey, as it was for all rows once.
    counted_from: int
    # What the rule was before it went by papers read in a row.
    max_conn: int | None
    unless_title: str | None


class _Meta(TypedDict, total=False):
    auto_rules: list[_Rule]


def _meta(c: Contents) -> _Meta:
    return cast("_Meta", cast("object", c.meta))


def stretch(survey: Survey) -> Stretch:
    """How far the reading has come towards leaving the rest of the frontier
    unread. It goes by the papers read from the top of the same list for the same
    question. So those that were read before one of the rest came in do not count,
    and a paper that was judged out of turn is none of them, whatever its grade.

    What the reading must not miss are the papers worth tracing, so a paper that is
    only cited ends no row of these. But a survey with few of them can tell little
    by them, and nearly all would have to be read. There the row without any paper
    of the survey is enough sooner. This gives the row that is closer to its end."""
    c, rest = survey.contents, survey.rest
    since = max((c.papers[p.id].get("after_drawn") or 0 for p in rest), default=0)
    drawn: list[tuple[int, Paper]] = []
    for p in survey.inside:
        r = c.papers[p.id]
        place = r.get("drawn") or 0
        was_there = (r.get("after_drawn") or 0) <= since < place
        if was_there and c.frames.holds(r.get("drawn_for") or 0):
            drawn.append((place, p))
    drawn.sort(key=lambda draw: -draw[0])
    left = len(rest)

    def since_one_of(lowest: int) -> Stretch:
        found = (n for n, (_, p) in enumerate(drawn) if (p.grade or 0) >= lowest)
        read = next(found, len(drawn))
        needed = enough(len(survey.graded(lowest)), unread=read + left)
        return Stretch(lowest, read, needed, left)

    rows = map(since_one_of, (TO_TRACE, IN_SURVEY))
    return min(rows, key=lambda row: row.enough - row.read)


def set_aside(
    survey: Survey, *, reviewed: bool = False, early: bool = False
) -> SetAside:
    """Give the lowest grade to what is left of the frontier, and put on record what
    that rests on. The papers that the user named stay, and so do those that someone
    has read. `reviewed` says that someone read the titles first, which is pass 1.
    Else the papers stay at pass 0, and it takes a `stretch` that is enough, or it
    raises SurveyError; `early` does not ask for one."""
    with survey.change() as c:
        rest, row = survey.rest, stretch(survey)
        if rest and not (reviewed or early or row.is_enough):
            lists = next_step("lists them", "show", survey.dir, "frontier")
            msg = f"nothing set aside: read on, as {row.so_far}\n{lists}"
            raise SurveyError(msg)
        for p in rest:
            c.grade(p.id, GRADES[0])
            c.papers[p.id]["pass"] = int(reviewed)
        rule: _Rule = {
            "date": survey.today,
            "count": len(rest),
            "reviewed": reviewed,
            "read_in_a_row": row.read,
            "enough_in_a_row": row.enough,
            "counted_from": row.lowest,
        }
        if rest:
            _meta(c).setdefault("auto_rules", []).append(rule)
    return _as_set_aside(rule)


def _as_set_aside(r: _Rule) -> SetAside:
    count = r.get("count") or 0
    row = None
    if "read_in_a_row" in r and "enough_in_a_row" in r:
        row = Stretch(
            r.get("counted_from") or IN_SURVEY,
            r["read_in_a_row"],
            r["enough_in_a_row"],
            left=count,
        )
    return SetAside(
        date=r.get("date") or "",
        count=count,
        reviewed=r.get("reviewed") or False,
        stretch=row,
        max_conn=r.get("max_conn"),
        unless_title=r.get("unless_title") or "",
    )


def set_asides(survey: Survey) -> list[SetAside]:
    """What `set_aside` did so far."""
    return [_as_set_aside(r) for r in _meta(survey.contents).get("auto_rules") or []]


def is_cut_short(survey: Survey) -> bool:
    """Whether papers are unread that were set aside early. Which of several rules
    left a paper unread is not on record, so in doubt it was that one."""
    is_early = any(rule.is_early for rule in set_asides(survey))
    return is_early and any(p.is_set_aside_unread for p in survey.inside)
