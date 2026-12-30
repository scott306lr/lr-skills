"""What is on the map: the works, each with what the survey has of it.

Every paper of the survey is there, read or not. So is a note on one of its threads
whose paper is out of the survey, by its grade or its year, or unknown: someone read
that.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from paper_survey.notes import read_notes, thread_of
from paper_survey.papers import DEEP_READ, IN_SURVEY
from paper_survey.ranking import DEFAULT_ORDER, ORDERS, by_importance

if TYPE_CHECKING:
    from collections.abc import Mapping

    from paper_survey.folder import Survey
    from paper_survey.notes import Note
    from paper_survey.papers import Paper
    from paper_survey.ranking import Order

NO_THREAD = ""


@dataclass(frozen=True)
class Work:
    """A work on the map: a paper, a note, or a paper and its note."""

    key: str  # the name of the note, else the id of the paper
    thread: str  # id of a thread of the survey, or NO_THREAD
    note: Note | None
    paper: Paper | None
    rank: Mapping[Order, int]  # its place among the works by importance, from 1

    @property
    def grade(self) -> int:
        """0 when nobody has given it one."""
        return (self.paper.grade if self.paper else None) or 0

    @property
    def is_read(self) -> bool:
        """Whether someone read it in depth. The note decides, if it says anything."""
        if self.note and (self.note.frontmatter.get("pass") or not self.paper):
            return self.note.reading_pass >= DEEP_READ
        return bool(self.paper) and self.paper.reading_pass >= DEEP_READ


def mapped_works(survey: Survey) -> list[Work]:
    """The works on the map, the one that matters most first."""
    notes = read_notes(survey)
    noted = {paper.id for note in notes if (paper := survey.get(note.paper_id))}
    all_of_it: list[tuple[str, Note | None, Paper | None]] = [
        *((note.key, note, survey.get(note.paper_id)) for note in notes),
        *((p.id, None, p) for p in survey.graded(IN_SURVEY) if p.id not in noted),
    ]
    found: list[tuple[str, str, Note | None, Paper | None]] = []
    for key, note, paper in all_of_it:
        stated = thread_of(survey, note) if note else paper.thread if paper else ""
        thread = stated if stated in survey.config.threads else NO_THREAD
        if thread or (paper and survey.includes(paper)):
            found.append((key, thread, note, paper))
    papers = {paper.id: paper for *_, paper in found if paper}
    places: dict[Order, dict[str, int]] = {
        order: {
            paper.id: place
            for place, paper in enumerate(
                by_importance(survey, papers.values(), order), 1
            )
        }
        for order in ORDERS
    }
    # A note on an unknown paper comes after all that the program can rank.
    last = len(papers) + 1
    works = [
        Work(
            key,
            thread,
            note,
            paper,
            {o: places[o][paper.id] if paper else last for o in ORDERS},
        )
        for key, thread, note, paper in found
    ]
    return sorted(works, key=lambda work: (work.rank[DEFAULT_ORDER], work.key))
