from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, Outside, Runner, record

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def outside(tmp_path: Path) -> Outside:
    return Outside(home=tmp_path / "home")


@pytest.fixture
def runner(
    outside: Outside, capsys: pytest.CaptureFixture[str], pytester: pytest.Pytester
) -> Runner:
    return Runner(outside, capsys, pytester)


@pytest.fixture
def folder(tmp_path: Path, runner: Runner) -> Folder:
    """A new survey with two threads, two note fields and one facet."""
    folder = Folder(tmp_path / "survey", runner)
    _ = folder.run(
        "init",
        *("--question", "Q?"),
        *("--field", "Setting:models", "--field", "Main result"),
        *("--facet", "guarantee=lossless,lossy"),
        *("--thread", "A:Alpha:first", "--thread", "B:Beta"),
    )
    return folder


@pytest.fixture
def frontier(folder: Folder) -> Folder:
    """Three papers nobody has looked at."""
    folder.enter(
        record("aaaa1111", "First candidate paper title here"),
        record("aaaa2222", "Second candidate paper title here"),
        record("bbbb3333", "Third candidate on speculative decoding"),
    )
    return folder
