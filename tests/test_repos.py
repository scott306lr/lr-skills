from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.error import URLError

import pytest

from tests.support import refusal

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Folder, Outside, Runner

# The outside clock stands at 2027-01-15.
FRESH = {"full_name": "a-b/c.d", "stargazers_count": 1234, "pushed_at": "2027-01-01T0"}


@pytest.mark.parametrize(
    "given",
    [
        "a-b/c.d",
        "https://github.com/a-b/c.d/tree/main",
        "https://github.com/a-b/c.d.git",
    ],
)
def test_a_repo_may_be_given_by_name_or_link(
    outside: Outside, runner: Runner, given: str
) -> None:
    outside.sites["api.github.com/repos/a-b/c.d"] = FRESH
    done = runner.run("repos", given)
    row = "| [a-b/c.d](https://github.com/a-b/c.d) | 1,234 | 2027-01-01 | no |  |"
    assert done.out.splitlines()[-1] == row


def test_a_stale_archived_or_moved_repo_is_marked(
    outside: Outside, runner: Runner
) -> None:
    outside.sites["api.github.com/repos/old/name"] = {
        "full_name": "new/name",
        "stargazers_count": 7,
        "pushed_at": "2024-01-01T00:00:00Z",
        "archived": True,
    }
    row = runner.run("repos", "old/name").out.splitlines()[-1]
    notes = "**archived**; **stale** (37 months since push); moved to new/name"
    assert row.endswith(f"| yes | {notes} |")
    row = runner.run("repos", "old/name", "--stale-days", "9999").out.splitlines()[-1]
    assert "stale" not in row


def test_a_hugging_face_model_has_likes_and_downloads(
    outside: Outside, runner: Runner
) -> None:
    outside.sites["huggingface.co/api/models/Qwen/Qwen3.5-35B-A3B"] = {
        "likes": 1536,
        "downloads": 1411161,
        "lastModified": "2024-01-02T00:00:00Z",
    }
    link = "https://huggingface.co/Qwen/Qwen3.5-35B-A3B/tree/main"
    row = runner.run("repos", link).out.splitlines()[-1]
    assert (
        "| 1,536 likes | 2024-01-02 | n/a | 1,411,161 downloads/month; **stale**" in row
    )


def test_what_a_site_leaves_out_is_left_open(outside: Outside, runner: Runner) -> None:
    outside.sites["api.github.com/repos/a/b"] = {"full_name": "a/b", "pushed_at": None}
    outside.sites["huggingface.co/api/models/a/b"] = {"gated": "auto"}
    out = runner.run("repos", "https://huggingface.co/a/b", "a/b").out
    *_, repo, model = out.splitlines()  # repos first, whatever the order given
    assert repo == "| [a/b](https://github.com/a/b) | — |  | no |  |"
    name = "[HF a/b](https://huggingface.co/a/b)"
    assert model == f"| {name} | 0 likes |  | n/a | 0 downloads/month; gated |"


@pytest.mark.parametrize(
    "other",
    [
        "https://github.com/orgs/x",
        "https://huggingface.co/datasets/nvidia/SPEED-Bench",
        "https://huggingface.co/spaces/a/b",
        "https://huggingface.co/papers/2401.00001",
        "a word",
    ],
)
def test_a_link_to_something_else_is_no_repo(runner: Runner, other: str) -> None:
    done = runner.run("repos", other, code=1)
    assert done.err == "no repos given\n"


def test_what_cannot_be_checked_says_so(outside: Outside, runner: Runner) -> None:
    outside.fails("api.github.com/repos/a/down", lambda: URLError("down"))
    outside.garbled.add("api.github.com/repos/a/busy")
    out = runner.run("repos", "a/gone", "a/down", "a/busy").out
    assert "| a/gone | — | — | — | **not found** |" in out
    assert "| a/down | — | — | — | **network: " in out
    assert "| a/busy | — | — | — | **network: " in out


def test_a_401_means_no_such_model_but_a_bad_token_for_github(
    outside: Outside, runner: Runner
) -> None:
    outside.fails("api.github.com/repos/a/b", lambda: refusal(401))
    outside.gh_login = "expired"
    outside.fails("huggingface.co/api/models/a/b", lambda: refusal(401))
    out = runner.run("repos", "a/b", "https://huggingface.co/a/b").out
    assert "| a/b | — | — | — | **HTTP 401** |" in out
    assert "| HF a/b | — | — | — | **not found** |" in out


def test_repos_come_from_a_file_or_the_notes_of_a_survey(
    folder: Folder, outside: Outside, runner: Runner, tmp_path: Path
) -> None:
    outside.sites["api.github.com/repos/a-b/c.d"] = FRESH
    listed = tmp_path / "repos.txt"
    _ = listed.write_text("a-b/c.d\n\nhttps://github.com/A-B/c.d\n")
    from_file = runner.run("repos", "--file", listed).out
    note = folder.dir / "notes" / "@k2025.md"
    _ = note.write_text("- **Code**: [repo](https://github.com/a-b/c.d).\n")
    from_notes = runner.run("repos", "--from-notes", folder.dir).out
    assert from_file == from_notes
    assert from_file.count("| [a-b/c.d]") == 1


def test_github_is_asked_with_the_token_there_is(
    outside: Outside, runner: Runner
) -> None:
    _ = runner.run("repos", "a/b")
    assert "Authorization" not in outside.sent
    outside.gh_login = "from-gh"
    _ = runner.run("repos", "a/b")
    assert outside.sent["Authorization"] == "Bearer from-gh"
    outside.env = {"GITHUB_TOKEN": " from-env\n"}
    _ = runner.run("repos", "a/b")
    assert outside.sent["Authorization"] == "Bearer from-env"


def test_a_token_github_rejects_is_named_and_done_without(
    outside: Outside, runner: Runner
) -> None:
    outside.sites["api.github.com/repos/a-b/c.d"] = FRESH
    outside.fails("api.github.com/repos/a-b/c.d", lambda: refusal(401), times=1)
    outside.gh_login = "expired"
    done = runner.run("repos", "a-b/c.d", "a/gone")
    assert "| [a-b/c.d](https://github.com/a-b/c.d) | 1,234 |" in done.out
    assert "GitHub rejected the token from gh: renew it" in done.err
    assert "expired" not in done.err
    assert "Authorization" not in outside.sent
    assert len(outside.asked) == 3  # the rejected token is tried once


@pytest.mark.parametrize("debris", ["\nexport", " x", "\u2019"])
def test_a_token_that_cannot_be_right_is_never_sent_or_shown(
    outside: Outside, runner: Runner, debris: str
) -> None:
    outside.env = {"GITHUB_TOKEN": f"from-env{debris}"}
    done = runner.run("repos", "a/b", code=1)
    assert (done.out, outside.asked) == ("", [])
    assert "token from $GITHUB_TOKEN" in done.err
    assert "from-env" not in done.err


def test_a_bad_github_token_is_no_matter_when_only_models_are_named(
    outside: Outside, runner: Runner
) -> None:
    outside.env = {"GITHUB_TOKEN": "from env"}
    outside.sites["huggingface.co/api/models/a/b"] = {"likes": 3}
    done = runner.run("repos", "https://huggingface.co/a/b")
    assert "| 3 likes |" in done.out
