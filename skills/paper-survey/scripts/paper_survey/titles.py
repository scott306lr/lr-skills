"""When two titles are the same."""

from __future__ import annotations

import difflib
import re


def normal_title(title: str) -> str:
    """Lower-case alphanumerics only, so case and punctuation make no difference."""
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def title_similarity(a: str, b: str) -> float:
    """1.0 when two titles are the same up to case and punctuation, 0.0 when they
    share nothing."""
    return difflib.SequenceMatcher(None, normal_title(a), normal_title(b)).ratio()
