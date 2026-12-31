"""Asking a web service for JSON without being a burden to it.

Every request, from every process on this machine, takes its turn at one gate file of
the service. A 429 or a server error (5xx) holds the gate shut for the backoff, so
concurrent runs share the one budget and back off together."""

from __future__ import annotations

import fcntl
import json
import math
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, cast
from urllib.error import HTTPError

from paper_survey.world import NO_ANSWER, World, warn

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from typing import TextIO

LONGEST_BACKOFF = 60
_BUSY = (429, 503)
_SERVER_ERROR = 500  # and all above it


class UnansweredError(Exception):
    """The service gave no answer that can be used. The message says what came of the
    last try."""

    def __init__(self, trouble: str, *, is_busy: bool) -> None:
        super().__init__(trouble)
        self.is_busy: bool = is_busy  # it said so itself; else nothing came back


def _seconds_asked(retry_after: str | None, now: float) -> float:
    """What a Retry-After header asks for, in either of its forms (seconds or an
    HTTP-date). NaN when it is absent or unreadable."""
    if not retry_after:
        return math.nan
    try:
        return float(retry_after)
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(retry_after).timestamp() - now
    except (TypeError, ValueError):
        return math.nan


def retry_wait(attempt: int, retry_after: str | None, now: float) -> float:
    """Seconds to wait before retry `attempt` (0-based): what the server's
    Retry-After asks, else exponential backoff; either way between 2 and 60, so
    one request stays inside the retry budget."""
    asked = _seconds_asked(retry_after, now)
    if math.isnan(asked):
        asked = 2 * 2.0**attempt
    return min(max(asked, 2), LONGEST_BACKOFF)


class Service:
    """One web service. `name` is that of its folder in ~/.cache, which holds the gate.
    `turn` is how many seconds its requests are apart. `tries` is how often a request is
    sent before it counts as unanswered; the wait doubles each time. With `alone` a
    request also waits until the one before it has its answer."""

    def __init__(
        self,
        world: World,
        name: str,
        turn: float,
        tries: int,
        *,
        alone: bool = False,
    ) -> None:
        self._world: World = world
        self._name: str = name
        self._turn: float = turn
        self._tries: int = tries
        self._alone: bool = alone

    def ask(
        self, address: str, data: bytes | None, headers: Mapping[str, str]
    ) -> object:
        """What it answers, as JSON. Raises the HTTPError of a refusal that no retry
        will change, and UnansweredError."""
        trouble, is_busy = "", False
        for attempt in range(self._tries):
            with self._turn_at_gate() as hold:
                try:
                    text = self._world.fetch(address, data, headers)
                    return cast("object", json.loads(text.decode()))
                except HTTPError as e:
                    if e.code not in _BUSY and e.code < _SERVER_ERROR:
                        raise
                    what = "rate-limited" if e.code in _BUSY else "server error"
                    trouble, is_busy = f"[{e.code}] {what}", True
                    asked = e.headers.get("Retry-After")
                except NO_ANSWER as e:
                    trouble, is_busy, asked = f"network error {e!r}", False, None
                backoff = retry_wait(attempt, asked, self._world.now())
                # even after the last attempt: whoever asks next, this process or
                # another, starts no sooner
                hold(backoff)
            warn(
                f"  {trouble}, next request in {backoff:g}s",
                f"({attempt + 1}/{self._tries})",
            )
        raise UnansweredError(trouble, is_busy=is_busy)

    @contextmanager
    def _turn_at_gate(self) -> Generator[Callable[[float], None]]:
        """Take this request's turn: wait until the time in the gate file, then move it
        one turn on. Gives a function that holds the gate shut for so many seconds, as
        after a 429, which every waiting process then sits through."""
        while True:
            with self._locked_gate() as gate:
                now = self._world.now()
                wait = _time_in(gate) - now
                # a time far ahead is a stale or foreign value, not a wait to honour
                if not 0 < wait <= LONGEST_BACKOFF + self._turn:
                    _put_time(gate, now + self._turn)
                    if self._alone:
                        # before anyone who waits for this one to end gets to the gate
                        yield lambda seconds: self._put_off(gate, seconds)
                        return
                    break
            # with the gate unlocked, so that a hold moves the time for this one too
            self._world.wait(wait)
        yield self._hold_gate

    def _hold_gate(self, seconds: float) -> None:
        with self._locked_gate() as gate:
            self._put_off(gate, seconds)

    def _put_off(self, gate: TextIO, seconds: float) -> None:
        """Push the time in the gate file at least so far out."""
        _put_time(gate, max(_time_in(gate), self._world.now() + seconds))

    @contextmanager
    def _locked_gate(self) -> Generator[TextIO]:
        """The gate file, which no other process reads or writes meanwhile."""
        gate = self._world.home / ".cache" / self._name / "next_request"
        gate.parent.mkdir(parents=True, exist_ok=True)
        with gate.open("a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield f


def _time_in(gate: TextIO) -> float:
    _ = gate.seek(0)
    try:
        return float(gate.read() or 0)
    except ValueError:
        return 0.0


def _put_time(gate: TextIO, time: float) -> None:
    _ = gate.seek(0)
    _ = gate.truncate()
    _ = gate.write(repr(time))
    gate.flush()  # so that it holds even if this run is killed while it has the lock
