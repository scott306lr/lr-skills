"""What a review asks, as a user of the skill would put it.

frames.json has a set to grade papers by, and one to run whole surveys on. Write a
frame from the title and the abstract of a review, never from what it included. That of
a whole survey says until when papers count, and leaves out literature reviews, as the
references of the review itself would hand over the list that is to be found."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict, cast


class Frame(TypedDict):
    question: str
    scope: str
    criterion: str


class _Frames(TypedDict):
    """By the name of the review in SYNERGY+."""

    grades: dict[str, Frame]
    surveys: dict[str, Frame]


_FILE = Path(__file__).with_name("frames.json")
_FRAMES = cast("_Frames", json.loads(_FILE.read_text(encoding="utf-8")))
GRADES, SURVEYS = _FRAMES["grades"], _FRAMES["surveys"]
