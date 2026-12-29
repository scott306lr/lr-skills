from __future__ import annotations

from math import comb

import pytest
from paper_survey.stopping import enough


# With 1 found and 100 unread the chance after 95 is 0.05 and not below it.
@pytest.mark.parametrize(
    ("found", "unread"), [(0, 710), (3, 710), (4, 710), (20, 710), (90, 710), (1, 100)]
)
def test_a_row_is_enough_when_it_would_surprise_if_too_much_were_left(
    found: int, unread: int
) -> None:
    row = enough(found, unread)
    # The fewest missed that leave less than 80% found, among those not read.
    missed = next(n for n in range(unread) if found < 0.8 * (found + n))

    def chance(drawn: int) -> float:
        """Of none of them among so many (hypergeometric)."""
        return comb(unread - missed, drawn) / comb(unread, drawn)

    assert chance(row) < 0.05
    assert row == 50 or chance(row - 1) >= 0.05


def test_a_row_is_never_short_and_never_longer_than_the_list() -> None:
    assert enough(300, 500) == 50
    assert enough(10_000, 60) == 50
    assert enough(3, 40) == 40
    assert enough(3, 0) == 0
