"""What is on the map: the works, each with what the survey has of it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from paper_survey.folder import DEEP_READ
from paper_survey.notes import read_notes

if TYPE_CHECKING:
    from paper_survey.folder import Paper, Survey
    from paper_survey.notes import Note


@dataclass(frozen=True)
class Work:
    """A work on the map. Its paper is None when the survey has none for the note."""

    key: str  # the name of the note
    thread: str  # id of a thread of the survey
    note: Note
    paper: Paper | None

    @property
    def is_read(self) -> bool:
        """Whether someone read it in depth. The note decides, if it says anything."""
        if self.paper and not self.note.frontmatter.get("pass"):
            return self.paper.reading_pass >= DEEP_READ
        return self.note.reading_pass >= DEEP_READ


def mapped_works(survey: Survey) -> list[Work]:
    """The works on the map: the notes on one of the survey's threads."""
    return [
        Work(note.key, note.thread, note, survey.get(note.paper_id))
        for note in read_notes(survey)
        if note.thread in survey.config.threads
    ]
