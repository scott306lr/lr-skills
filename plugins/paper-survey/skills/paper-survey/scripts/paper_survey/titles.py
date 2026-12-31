from __future__ import annotations

import difflib
import re
import unicodedata

# In letters and digits. Shorter ones, as "Mixture-of-Experts", are alike by accident.
TELLING_TITLE = 24
_ALIKE = 0.9


def normal_title(title: str) -> str:
    """The letters and digits of any script in lower case, with accents and vowel
    signs."""
    text = unicodedata.normalize("NFKC", title).lower()
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c)[0] == "M")


def _digits(title: str) -> list[str]:
    return re.findall(r"\d", title)


def same_title(one: str, other: str) -> bool:
    """Whether these are one title but for small differences. Another digit is no small
    one, as V2 and V3 are two works. A short title has to be the same in full, as a
    letter in it may be a word."""
    a, b = normal_title(one), normal_title(other)
    if a == b:
        return True
    if min(len(a), len(b)) < TELLING_TITLE or _digits(a) != _digits(b):
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= _ALIKE
