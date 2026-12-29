"""Asking a web service for JSON without being a burden to it.

Every request, from every process on this machine, takes its turn at one gate file of
the service. A 429 or a server error (5xx) holds the gate shut for the backoff, so
concurrent runs share the one budget and back off together."""

from __future__ import annotations

import fcntl
import json
import math
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, cast
from urllib.error import HTTPError

from paper_survey.world import NO_ANSWER, World, warn

if TYPE_CHECKING:
    from collections.abc import Mapping

LONGEST_BACKOFF = 60
_BUSY = (429, 503)
_SERVER_ERROR = 500  # and all above it


class UnansweredError(Exception):
    """The service did not answer in all the tries. The message says how the last one
    ended."""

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
    sent before it counts as unanswered; the wait doubles each time."""

    def __init__(self, world: World, name: str, turn: float, tries: int) -> None:
        self._world: World = world
        self._name: str = name
        self._turn: float = turn
        self._tries: int = tries

    def ask(
        self, address: str, data: bytes | None, headers: Mapping[str, str]
    ) -> object:
        """What it answers, as JSON. Raises the HTTPError of a refusal that no retry
        will change, and UnansweredError."""
        trouble, is_busy = "", False
        for attempt in range(self._tries):
            self._at_gate()
            now = self._world.now()
            try:
                text = self._world.fetch(address, data, headers)
                return cast("object", json.loads(text.decode()))
            except HTTPError as e:
                if e.code not in _BUSY and e.code < _SERVER_ERROR:
                    raise
                what = "rate-limited" if e.code in _BUSY else "server error"
                trouble, is_busy = f"[{e.code}] {what}", True
                backoff = retry_wait(attempt, e.headers.get("Retry-After"), now)
            except NO_ANSWER as e:
                trouble, is_busy = f"network error {e!r}", False
                backoff = retry_wait(attempt, None, now)
            # hold the gate even after the last attempt: whoever asks next, this
            # process or another, starts no sooner
            self._at_gate(hold=backoff)
            warn(
                f"  {trouble}, next request in {backoff:g}s",
                f"({attempt + 1}/{self._tries})",
            )
        raise UnansweredError(trouble, is_busy=is_busy)

    def _at_gate(self, hold: float = 0.0) -> None:
        """Take this request's turn at the shared gate: wait until the time in
        the gate file, then move it one turn on. With `hold`, wait for nothing and
        push the time at least `hold` seconds out instead (a 429's backoff),
        which every waiting process then sits through."""
        gate = self._world.home / ".cache" / self._name / "next_request"
        gate.parent.mkdir(parents=True, exist_ok=True)
        with gate.open("a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # held while waiting: one turn at a time
            _ = f.seek(0)
            try:
                next_ok = float(f.read() or 0)
            except ValueError:
                next_ok = 0.0
            now = self._world.now()
            if hold:
                next_ok = max(next_ok, now + hold)
            else:
                # a time far ahead is a stale or foreign value, not a wait to honour
                wait = min(next_ok - now, LONGEST_BACKOFF + self._turn)
                if wait > 0:
                    self._world.wait(wait)
                next_ok = self._world.now() + self._turn
            _ = f.seek(0)
            _ = f.truncate()
            _ = f.write(repr(next_ok))
