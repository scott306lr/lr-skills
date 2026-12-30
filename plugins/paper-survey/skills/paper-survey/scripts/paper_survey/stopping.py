"""When to stop: how long to read a list, and how long to search.

A list is read from the top. After many papers in a row without one that belongs, few
are likely to be left, and they may go unread. How many in a row are enough is a test
(Callaghan and Müller-Hansen 2020, doi 10.1186/s13643-020-01521-4): would so long a
stretch be a surprise if too much were still to be found? They show that a fixed number
in a row misses its target too often. The papers of the stretch count as drawn blindly
from those not read before it, which is the worst that the order can be. The test needs
few papers when many that belong were found, and nearly all when hardly any were.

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
    missed = _too_many(found)
    if missed > unread:
        return min(_LEAST, unread)
    return min(max(_surprising(missed, unread), _LEAST), unread)


def enough_again(known: int) -> int | None:
    """How many of the `known` papers new searches have to find again, and none that is
    not known, before they show that the goal is met. None when there are too few of
    them to show it.

    It is the same test, on what the searches return in place of what is read, as
    counts of animals go by how many are caught again. It asks which of the papers that
    belong came back, so a search that misses the topic counts for nothing."""
    missed = _too_many(known)
    again = _surprising(missed, known + missed)
    return again if again <= known else None


def _too_many(found: int) -> int:
    """The fewest missed with which the goal is missed too."""
    return found // FOUND_PER_MISSED + 1


def _surprising(missed: int, among: int) -> int:
    """The fewest papers drawn blindly from `among` so many that would seldom hold none
    of `missed` ones: the ways to have them all among the others, against all ways. In
    whole numbers, as a rounded chance could fall on either side."""

    def surprises(drawn: int) -> bool:
        return perm(among - drawn, missed) < SURPRISE * perm(among, missed)

    return bisect_left(range(among), x=True, key=surprises)
