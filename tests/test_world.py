"""The real World, which every other test replaces. Nothing here leaves the machine:
the requests end in an opener of ours, and the scripts stop before they send one."""

from __future__ import annotations

import io
import time
import urllib.request
from email.message import Message
from typing import TYPE_CHECKING, ClassVar
from urllib.error import HTTPError
from urllib.response import addinfourl

import pytest
from world import World, save_text

from tests.support import SCRIPTS

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.support import Runner


class Site(urllib.request.BaseHandler):
    """Answers every https request itself, and remembers it."""

    handler_order: ClassVar[int] = 100  # before the one that would open a connection

    def __init__(self) -> None:
        self.asked: list[urllib.request.Request] = []
        self.code: int = 200

    def https_open(self, request: urllib.request.Request) -> addinfourl:
        self.asked.append(request)
        answer = addinfourl(
            io.BytesIO(b"an answer"), Message(), request.full_url, self.code
        )
        vars(answer)["msg"] = "said so"
        return answer


@pytest.fixture
def site() -> Iterator[Site]:
    site = Site()
    no_proxy = urllib.request.ProxyHandler({})
    urllib.request.install_opener(urllib.request.build_opener(no_proxy, site))
    yield site
    urllib.request.install_opener(urllib.request.build_opener())


def test_a_request_is_sent_as_it_was_given(site: Site) -> None:
    fetch = World().fetch
    assert fetch("example.org/a?b=c", None, {"X-Key": "k"}) == b"an answer"
    _ = fetch("example.org/d", b"body", {})
    get, post = site.asked
    assert (get.full_url, get.get_method()) == ("https://example.org/a?b=c", "GET")
    assert get.get_header("X-key") == "k"
    assert (post.get_method(), post.data) == ("POST", b"body")
    assert get.timeout == 30


def test_a_refusal_is_an_error_with_its_code_and_reason(site: Site) -> None:
    site.code = 404
    with pytest.raises(HTTPError, match="404: said so"):
        _ = World().fetch("example.org/a", None, {})


@pytest.mark.parametrize(
    ("script", "argv", "problem"),
    [
        ("authors", ["nowhere"], "nowhere is not initialised"),
        ("repos", [], "no repos given"),
        ("s2", ["check"], "FAIL: key from $S2_API_KEY has length 5"),
        ("seed", ["nowhere", "--query", "q"], "nowhere is not initialised"),
        ("trace", ["nowhere"], "nowhere is not initialised"),
    ],
)
def test_each_script_starts_with_the_real_world(
    runner: Runner, script: str, argv: list[str], problem: str
) -> None:
    # A key of this shape is never sent, whatever a script goes on to do.
    path = SCRIPTS / f"{script}.py"
    assert problem in runner.run_apart(path, *argv, code=1, S2_API_KEY="short").err


@pytest.mark.parametrize(
    ("gh", "token"),
    [
        ('echo "asked: $*"', "asked: auth token --hostname github.com"),
        ("echo half; exit 1", ""),
        (None, ""),
    ],
)
def test_the_token_of_gh_is_the_one_for_github_com(
    runner: Runner, tmp_path: Path, gh: str | None, token: str
) -> None:
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    if gh:
        _ = (bin_ / "gh").write_text(f"#!/bin/sh\n{gh}\n")
        (bin_ / "gh").chmod(0o755)
    ask = "from world import World; print(repr(World().gh_token()))"
    done = runner.run_apart("-c", ask, PATH=bin_, PYTHONPATH=SCRIPTS)
    assert done.out == repr(token)


def test_the_key_file_is_looked_for_in_the_real_home(
    runner: Runner, tmp_path: Path
) -> None:
    (tmp_path / ".config" / "s2").mkdir(parents=True)
    _ = (tmp_path / ".config" / "s2" / "api_key").write_text("short")
    path = SCRIPTS / "s2.py"
    done = runner.run_apart(path, "check", code=1, HOME=tmp_path, S2_API_KEY="")
    assert f"key from {tmp_path}/.config/s2/api_key has length 5" in done.err


def test_a_wait_takes_its_time() -> None:
    start = time.monotonic()
    World().wait(0.05)
    assert time.monotonic() - start >= 0.05


def test_a_write_that_fails_leaves_the_file_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / "new folder" / "file.txt"
    save_text(path, "whole")
    with pytest.raises(UnicodeEncodeError):
        save_text(path, "half \ud800")
    assert path.read_text(encoding="utf-8") == "whole"
    assert [each.name for each in path.parent.iterdir()] == ["file.txt"]
