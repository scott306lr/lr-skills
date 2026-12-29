"""When the rest of a list may go unread: the stop rule of screening.

A list is read from the top. After many papers in a row without one that belongs, few
are likely to be left. How many in a row are enough is a test (Callaghan and
Müller-Hansen 2020, doi 10.1186/s13643-020-01521-4): would so long a stretch be a
surprise if too much were still to be found? They show that a fixed number in a row
misses its target too often. The papers of the stretch count as drawn blindly from those
not read before it, which is the worst that the order can be. The test needs few papers
when many that belong were found, and nearly all when hardly any were.

It asks for less than they do, 80% and not 95% of what belongs, as a survey need not be
complete the way a systematic review must. SAFE (Boetje and van de Schoot 2024,
doi 10.1186/s13643-024-02502-7) adds the least there must be in a row. evals/README.md
has what this finds in reviews that experts screened.
"""

from __future__ import annotations

from bisect import bisect_left
from fractions import Fraction
from math import perm

FOUND_PER_MISSED = 4  # 80% of what belongs is found when this many are per one missed
SURPRISE = Fraction(1, 20)
_LEAST = 50


def enough(found: int, unread: int) -> int:
    """After how many papers in a row that do not belong the rest may go unread, when
    `found` that belong were found in all and `unread` were left before the stretch."""
    too_many = found // FOUND_PER_MISSED + 1  # missed, for the goal to be missed too
    if too_many > unread:
        return min(_LEAST, unread)

    def surprises(row: int) -> bool:
        """Whether a row so long is that unlikely, if that many were among the unread:
        the ways to have them all below it, against all ways. In whole numbers, as a
        rounded chance could fall on either side."""
        return perm(unread - row, too_many) < SURPRISE * perm(unread, too_many)

    row = bisect_left(range(unread), x=True, key=surprises)
    return min(max(row, _LEAST), unread)
