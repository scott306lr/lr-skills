from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Runner

KEEP = record("k1", "Keep paper number one with title")


def test_init_records_the_survey(folder: Folder) -> None:
    meta = folder.meta()
    assert meta["fields"] == [
        {"name": "Setting", "help": "models"},
        {"name": "Main result", "help": ""},
    ]
    assert meta["facets"] == {"guarantee": ["lossless", "lossy"]}
    assert meta["threads"]["A"] == {"name": "Alpha", "sub": "first"}


def test_a_new_survey_has_every_file_and_no_papers(
    tmp_path: Path, runner: Runner
) -> None:
    new = Folder(tmp_path / "deep" / "survey", runner)
    done = new.run("init", "--thread", "C", "--facet", "kind=a, ,b")
    assert "question: (unset)" in done.out
    assert (new.papers(), new.edges()) == ({}, [])
    assert (new.dir / "notes").is_dir()
    assert (new.dir / ".cache").is_dir()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", new.meta()["created"])
    assert new.meta()["threads"] == {"C": {"name": "C", "sub": ""}}
    assert new.meta()["facets"] == {"kind": ["a", "b"]}


def test_init_says_what_the_survey_holds_and_how_to_go_on(folder: Folder) -> None:
    keywords = ("--thread-keywords", "B=hybrid,deltanet")
    aims = ("--scope", "In: LLMs. Out: vision.", "--target", "Qwen")
    done = folder.run("init", *aims, *keywords)
    assert (
        done.out
        == f"""survey: {folder.dir}
  question: Q?
  scope: In: LLMs. Out: vision.
  target: Qwen
  criterion: (unset)
  field Setting: models
  field Main result
  facet guarantee: lossless, lossy
  thread A: Alpha (first)
  thread B: Beta [hybrid, deltanet]
next: survey.py seed {folder.dir} --query ...  # finds papers
"""
    )
    folder.enter(KEEP)
    assert "next:" not in folder.run("init", "--target", "Qwen").out


def test_init_again_adds_and_replaces_by_name(folder: Folder) -> None:
    _ = folder.run("init", "--target", "Qwen", "--scope", "LLMs")
    done = folder.run("init", "--field", "Setting:hardware")
    assert "question: Q?" in done.out
    meta = folder.meta()
    assert [(f["name"], f["help"]) for f in meta["fields"]] == [
        ("Main result", ""),
        ("Setting", "hardware"),
    ]
    assert (meta["target"], meta["scope"]) == ("Qwen", "LLMs")


def test_the_criteria_are_kept_until_others_replace_them(folder: Folder) -> None:
    given = ("--criterion", "Measured on real hardware", "--criterion", "Code is out")
    out = folder.run("init", *given).out
    assert "  criterion: Measured on real hardware\n  criterion: Code is out\n" in out
    assert "criterion: Code is out" in folder.run("init", "--target", "Qwen").out
    assert folder.meta()["criteria"] == ["Measured on real hardware", "Code is out"]
    _ = folder.run("init", "--criterion", "Batch size above 8")
    assert folder.meta()["criteria"] == ["Batch size above 8"]
    assert "criterion: (unset)" in folder.run("init", "--criterion", "").out


def test_init_again_keeps_all_it_is_not_given(folder: Folder) -> None:
    folder.set_meta(
        created="2020-01-02",
        must_include={"2601.22484": None},
        auto_rules=[{"count": 1}],
        traces=[{"round": 1}],
        facet_rules={"guarantee": "Lossless is exact."},
        seed_queries=["q1"],
        extra="a key the program does not know",
    )
    before = folder.meta()
    more = ("--facet", "kind=draft, tree: As it says: a kind.")
    _ = folder.run("init", "--question", "Où ?", *more)
    facets = {"guarantee": ["lossless", "lossy"], "kind": ["draft", "tree"]}
    rules = {"guarantee": "Lossless is exact.", "kind": "As it says: a kind."}
    given = {"question": "Où ?", "facets": facets, "facet_rules": rules}
    after = {**before, **given}
    assert folder.meta() == after
    _ = folder.run("init", "--facet", "kind=other")
    assert folder.meta() == {**after, "facets": {**facets, "kind": ["other"]}}


def test_a_part_that_is_left_out_stays_and_an_empty_one_is_cleared(
    folder: Folder,
) -> None:
    def after(field: str, thread: str) -> tuple[object, object]:
        _ = folder.run("init", "--field", field, "--thread", thread)
        helps = {f["name"]: f["help"] for f in folder.meta()["fields"]}
        return helps["Setting"], folder.meta()["threads"]["A"]

    assert after("Setting", "A") == ("models", {"name": "Alpha", "sub": "first"})
    aleph = {"name": "Aleph", "sub": "first"}
    assert after("Setting", "A:Aleph") == ("models", aleph)
    assert after("Setting:", "A:Aleph:") == ("", {**aleph, "sub": ""})


def test_init_again_leaves_the_papers_alone(folder: Folder) -> None:
    folder.enter(KEEP, grade=4)
    folder.cite(("k1", "k1b"))
    _ = folder.run("init", "--target", "Qwen")
    assert folder.meta()["target"] == "Qwen"
    assert (list(folder.papers()), folder.edges()) == (["k1"], [("k1", "k1b")])


def test_thread_keywords_need_their_thread_and_outlive_its_renaming(
    folder: Folder,
) -> None:
    before = folder.files()
    done = folder.run("init", "--thread-keywords", "Z=foo", "--target", "T", code=1)
    assert "no thread 'Z'" in done.err
    assert folder.files() == before
    _ = folder.run("init", "--thread-keywords", "B=hybrid, deltanet")
    _ = folder.run("init", "--thread", "B:Beta:renamed")
    keywords = ["hybrid", "deltanet"]
    thread = {"name": "Beta", "sub": "renamed", "keywords": keywords}
    assert folder.meta()["threads"]["B"] == thread


@pytest.mark.parametrize(
    ("flag", "spec", "form"),
    [
        ("--facet", "guarantee", "NAME=VALUE,VALUE[:RULE]"),
        ("--facet", "guarantee= , :A rule", "NAME=VALUE,VALUE[:RULE]"),
        ("--facet", "=a,b", "NAME=VALUE,VALUE[:RULE]"),
        ("--field", ":what?", "NAME[:HELP]"),
        ("--thread", ":Alpha", "ID:NAME[:SUBTITLE], ID of letters"),
        ("--thread", "Fast draft:Drafting", "ID:NAME[:SUBTITLE], ID of letters"),
        ("--thread", "#1:Drafting", "ID:NAME[:SUBTITLE], ID of letters"),
        ("--thread", "-:Drafting", "ID:NAME[:SUBTITLE], ID of letters"),
    ],
)
def test_what_init_cannot_read_changes_nothing(
    folder: Folder, flag: str, spec: str, form: str
) -> None:
    before = folder.files()
    done = folder.run("init", f"{flag}={spec}", "--target", "T", code=1)
    assert f"{flag} {spec!r}: want {form}" in done.err
    assert folder.files() == before


def test_a_refused_init_creates_nothing(tmp_path: Path, runner: Runner) -> None:
    new = Folder(tmp_path / "new", runner)
    done = new.run("init", "--facet", "kind", "--thread-keywords", "Z=foo", code=1)
    assert ("--facet 'kind'" in done.err, "no thread 'Z'" in done.err) == (True, True)
    assert not new.dir.exists()
