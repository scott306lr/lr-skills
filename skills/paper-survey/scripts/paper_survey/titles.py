"""When two titles are the same."""

from __future__ import annotations

import difflib
import re
import unicodedata

# Shorter titles ("Mixture-of-Experts"), in letters and digits, are alike by accident.
TELLING_TITLE = 24
_ALIKE = 0.9


def normal_title(title: str) -> str:
    """The letters and digits of any script, in lower case, so that case and punctuation
    make no difference. An accent or a vowel sign counts too."""
    text = unicodedata.normalize("NFKC", title).lower()
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c)[0] == "M")


def _digits(title: str) -> list[str]:
    return re.findall(r"\d", title)


def same_title(one: str, other: str) -> bool:
    """Whether these are one title, but for small differences. The digits have to be the
    same, as V2 and V3 are two works. So has all of a short title, where a letter may be
    a word."""
    a, b = normal_title(one), normal_title(other)
    if a == b:
        return True
    if min(len(a), len(b)) < TELLING_TITLE or _digits(a) != _digits(b):
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= _ALIKE
