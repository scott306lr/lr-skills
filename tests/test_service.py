"""How a service is asked. What S2 does with it is in test_s2.py."""

from __future__ import annotations

import email.utils

import pytest
from paper_survey.service import retry_wait


def test_a_retry_waits_as_long_as_the_server_asks_else_backs_off() -> None:
    now = 1_800_000_000.0
    soon = email.utils.formatdate(now + 30, usegmt=True)
    assert retry_wait(0, "7", now) == 7
    assert retry_wait(0, soon, now) == 30
    assert retry_wait(0, "600", now) == 60
    assert [retry_wait(n, None, now) for n in range(7)] == [2, 4, 8, 16, 32, 60, 60]
    assert retry_wait(2, "soon", now) == 8


@pytest.mark.parametrize("odd", ["-5", "0", "nan", "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_a_retry_waits_two_seconds_at_least(odd: str) -> None:
    assert retry_wait(0, odd, 1_800_000_000.0) == 2
