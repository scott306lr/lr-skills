"""Everything the scripts share with the outside: the network, the clock, the
machine's settings and standard output.

A script takes its World as an argument, so a test hands it one of its own and
has nothing else to fake.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from http.client import HTTPResponse


def _fetch(address: str, data: bytes | None, headers: Mapping[str, str]) -> bytes:
    with cast(
        "HTTPResponse",
        urllib.request.urlopen(
            urllib.request.Request(
                f"https://{address}", data=data, headers=dict(headers)
            ),
            timeout=30,
        ),
    ) as response:
        return response.read()


def _wait(seconds: float) -> None:
    # The one place that really waits. Nothing ever sets this event.
    _ = threading.Event().wait(seconds)


@dataclass(frozen=True)
class World:
    """What a script cannot control. `World()` is the real one."""

    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    home: Path = field(default_factory=Path.home)
    # (address without "https://", body to POST or None to GET, headers) -> body.
    # Raises OSError or http.client.HTTPException, as urllib does.
    fetch: Callable[[str, bytes | None, Mapping[str, str]], bytes] = _fetch
    now: Callable[[], float] = time.time
    wait: Callable[[float], None] = _wait


def say(*parts: str) -> None:
    """Print a line of the result: the parts, joined by spaces."""
    _ = sys.stdout.write(" ".join(parts) + "\n")


def warn(*parts: str) -> None:
    """Print a line of progress or trouble, on stderr."""
    _ = sys.stderr.write(" ".join(parts) + "\n")
