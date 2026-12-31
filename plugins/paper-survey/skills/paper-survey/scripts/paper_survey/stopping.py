"""When to stop reading a list, and when to stop searching.

The test of Callaghan and Müller-Hansen 2020 (doi 10.1186/s13643-020-01521-4): so many
papers in a row do not belong that it would be a surprise if too much were still to be
found. They count as drawn blindly from those that were unread before them, which is the
worst that the order can be. evals/README.md has what this finds in reviews that experts
screened."""

from __future__ import annotations

from bisect import bisect_left
from fractions import Fraction
from math import perm

FOUND_PER_MISSED = 4  # the goal: 80% of what belongs
SURPRISE = Fraction(1, 20)
# SAFE asks for a least number in a row too (Boetje and van de Schoot 2024, doi
# 10.1186/s13643-024-02502-7).
_LEAST = 50


def enough(found: int, unread: int) -> int:
    """After how many papers in a row that do not belong the rest may go unread, when
    `found` that belong were found in all and `unread` were left before the row."""
    missed = _fewest_beyond_goal(found)
    if missed > unread:
        return min(_LEAST, unread)
    return min(max(_surprising(missed, unread), _LEAST), unread)


def enough_again(known: int) -> int | None:
    """The same test, on what searches return in place of what is read: how many of the
    `known` papers that belong new searches have to find again, and none that is not
    known, to show that the goal is met. None when too few are known to show it."""
    missed = _fewest_beyond_goal(known)
    again = _surprising(missed, known + missed)
    return again if again <= known else None


def _fewest_beyond_goal(found: int) -> int:
    return found // FOUND_PER_MISSED + 1


def _surprising(missed: int, among: int) -> int:
    """The fewest papers drawn blindly from `among` that would seldom hold none of the
    `missed` ones."""

    def surprises(drawn: int) -> bool:
        # In whole numbers, as a rounded chance could fall on either side.
        return perm(among - drawn, missed) < SURPRISE * perm(among, missed)

    return bisect_left(range(among), x=True, key=surprises)
