"""How a service is asked. What S2 does with it is in test_s2.py."""

from __future__ import annotations

import email.utils
import fcntl
from dataclasses import replace
from threading import Thread
from typing import TYPE_CHECKING

import pytest
from paper_survey.service import Service, UnansweredError, retry_wait

from tests.support import refusal

if TYPE_CHECKING:
    from tests.support import Outside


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


@pytest.mark.parametrize("alone", [True, False])
def test_a_service_may_be_asked_for_one_thing_at_a_time(
    outside: Outside, *, alone: bool
) -> None:
    """The gate stays shut for every process while the request is under way."""
    outside.sites["example.org/x"] = {"a": 1}
    shut: list[bool] = []

    def look() -> None:
        gate = outside.home / ".cache" / "some" / "next_request"
        with gate.open() as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                shut.append(True)
            else:
                shut.append(False)

    outside.meanwhile("example.org/x", look)
    service = Service(outside.world(), "some", turn=2, tries=1, alone=alone)
    assert service.ask("example.org/x", None, {}) == {"a": 1}
    assert shut == [alone]
    _ = service.ask("example.org/x", None, {})
    assert outside.waits == [pytest.approx(2)]


def test_who_waits_for_a_request_that_is_refused_finds_the_gate_held(
    outside: Outside,
) -> None:
    held: list[float] = []

    def look() -> None:
        with (outside.home / ".cache" / "some" / "next_request").open() as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # until the request is over
            held.append(float(f.read()) - outside.clock)

    waiting = Thread(target=look)
    outside.meanwhile("example.org/x", waiting.start)
    outside.fails("example.org/x", lambda: refusal(429, retry_after="30"))
    with pytest.raises(UnansweredError):
        _ = Service(outside.world(), "some", turn=2, tries=1, alone=True).ask(
            "example.org/x", None, {}
        )
    waiting.join()
    assert held == [pytest.approx(30)]


@pytest.mark.parametrize("alone", [True, False])
def test_who_already_waits_sits_through_a_backoff_too(
    outside: Outside, *, alone: bool
) -> None:
    """Another process is refused while this one waits for its turn."""
    outside.sites["example.org/x"] = {"a": 1}
    start = outside.clock
    world = outside.world()

    def wait(seconds: float) -> None:
        if not outside.waits:
            gate = outside.home / ".cache" / "some" / "next_request"
            with gate.open("r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                _ = f.write(repr(start + 30))
        world.wait(seconds)

    service = Service(replace(world, wait=wait), "some", turn=2, tries=1, alone=alone)
    _ = service.ask("example.org/x", None, {})
    _ = service.ask("example.org/x", None, {})
    assert outside.clock == pytest.approx(start + 30)
