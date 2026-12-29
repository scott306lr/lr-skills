"""Everything the program shares with the outside: the network, the clock, the
machine's settings, standard input and output, and writes that survive a crash.

A command takes its World as an argument, so a test hands it one of its own and
has nothing else to fake.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException
from json import JSONDecodeError
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from http.client import HTTPResponse


# Where the plugin is installed, and in it the skill.
SKILL = Path(__file__).resolve().parents[2]
PLUGIN = SKILL.parents[1]

# How we name ourselves to services that ask automated clients to.
USER_AGENT = "paper-survey (https://github.com/scott306lr/paper-survey)"

# What it looks like when a site gives no answer that can be read: `fetch` raises the
# first two, and reading what it returned raises the others. HTTPError, a refusal, is
# an OSError too, so catch it first. Any other ValueError is a mistake of ours, such
# as a header that cannot be sent, and asking again will not help.
NO_ANSWER = (OSError, HTTPException, JSONDecodeError, UnicodeDecodeError)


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


def _gh_token() -> str:
    # env finds gh on the PATH, and fails like gh does when it is not installed.
    asked = subprocess.run(
        # Without a host gh picks its default one, which may be a company's own, and
        # the token would then be sent to github.com.
        ["/usr/bin/env", "gh", "auth", "token", "--hostname", "github.com"],
        capture_output=True,
        text=True,
        check=False,
    )
    return "" if asked.returncode else asked.stdout.strip()


def _read_input() -> str:
    return sys.stdin.read()


def _wait(seconds: float) -> None:
    # The one place that really waits. Nothing ever sets this event.
    _ = threading.Event().wait(seconds)


@dataclass(frozen=True)
class World:
    """What the program cannot control. `World()` is the real one."""

    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    home: Path = field(default_factory=Path.home)
    # (address without "https://", body to POST or None to GET, headers) -> body.
    # Raises what NO_ANSWER names.
    fetch: Callable[[str, bytes | None, Mapping[str, str]], bytes] = _fetch
    # The github.com token of a logged-in GitHub CLI, or "".
    gh_token: Callable[[], str] = _gh_token
    read_input: Callable[[], str] = _read_input
    now: Callable[[], float] = time.time
    wait: Callable[[float], None] = _wait

    def today(self) -> str:
        """The day it is here, as in 2026-01-31."""
        return time.strftime("%Y-%m-%d", time.localtime(self.now()))


def say(*parts: str) -> None:
    """Print a line of the result: the parts, joined by spaces."""
    _ = sys.stdout.write(" ".join(parts) + "\n")


def warn(*parts: str) -> None:
    """Print a line of progress or trouble, on stderr."""
    _ = sys.stderr.write(" ".join(parts) + "\n")


def next_step(why: str, *command: object) -> str:
    """The line that says what to do next: a command of survey.py, and what it is for.
    Every message that points to a command does it with such a line.

    It names the program as a usage line does, without its path. Whoever reads this has
    just typed that. It would make up most of the line, and it has the user's name in
    it, in a text that people paste when they ask for help."""
    return f"next: {shlex.join(['survey.py', *map(str, command)])}  # {why}"


def save_text(path: Path, text: str) -> None:
    """Write a whole file. If the run dies, the old content is still there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        _ = unfinished.write_text(text, encoding="utf-8")
        _ = unfinished.replace(path)
    finally:
        unfinished.unlink(missing_ok=True)


def saved_json(path: Path) -> object | None:
    """What a file holds, or None when there is none or only half of one, as a run that
    was killed could once leave behind."""
    try:
        return cast("object", json.loads(path.read_text(encoding="utf-8")))
    except (FileNotFoundError, JSONDecodeError, UnicodeDecodeError):
        return None
