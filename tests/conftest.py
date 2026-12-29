from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, Outside, Runner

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
    _ = folder.store(
        "init",
        *("--question", "Q?", "--query", "q1"),
        *("--field", "Setting:models", "--field", "Main result"),
        *("--facet", "guarantee=lossless,lossy"),
        *("--thread", "A:Alpha:first", "--thread", "B:Beta"),
    )
    return folder
