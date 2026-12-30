"""The command line itself: every command there is, and every one that the skill, the
readers' prompts and the program's own hints name."""

from __future__ import annotations

import ast
import re
import shlex
from typing import TYPE_CHECKING

import pytest

from tests.support import SKILL, SURVEY_PY, Folder, check_command, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Outside, Runner

# Every command that works on a survey there is, with what else it must be given.
ON_A_SURVEY = {
    "seed": ("--query", "q"),
    "show": ("frontier",),
    "triage": (),
    "set-aside": ("--reviewed",),
    "trace": (),
    "status": (),
    "dupes": (),
    "merge": (),
    "note": (),
    "brief": ("A",),
    "note-set": (),
    "note-find": ("text",),
    "check-notes": (),
    "atlas": (),
    "atlas-diff": ("page.html",),
}
COMMANDS = [*ON_A_SURVEY, "check", "init", "repos"]


def test_help_names_every_command(runner: Runner) -> None:
    out = runner.run("--help").out
    listed = re.findall(r"^    (\S+)\s+\w", out, re.MULTILINE)
    assert sorted(listed) == sorted(COMMANDS)


@pytest.mark.parametrize("command", COMMANDS)
def test_every_command_explains_itself(runner: Runner, command: str) -> None:
    out = runner.run(command, "--help").out
    # The folder comes first, whatever else a command takes.
    first = "" if command == "check" else "REPO" if command == "repos" else "DIR"
    assert out.startswith(f"usage: survey.py {command} {first}".rstrip())


@pytest.mark.parametrize("command", ON_A_SURVEY)
def test_a_folder_that_is_no_survey_is_refused(
    tmp_path: Path, runner: Runner, outside: Outside, command: str
) -> None:
    done = runner.run(command, tmp_path, *ON_A_SURVEY[command], code=1)
    assert f"there is no survey in {tmp_path}\n" in done.err
    assert f"next: survey.py init {tmp_path} --question ..." in done.err
    assert (outside.asked, list(tmp_path.glob("*"))) == ([], [])


@pytest.mark.parametrize(
    "argv",
    [
        (),
        ("survey",),
        ("stats", "DIR"),  # no such command
        ("status",),  # no DIR
        ("show", "DIR"),
        ("show", "DIR", "aaaa1111", "--top", 3),  # a flag that is for a view
        ("show", "DIR", "aaaa1111", "--by", "recent"),
        ("show", "DIR", "survey", "--top", 0),
        ("show", "DIR", "survey", "--min-grade", 9),
        ("status", "DIR", "--prov"),  # a flag is written out
        ("brief", "DIR"),
        ("brief", "DIR", "A", "--web"),
        ("brief", "DIR", "--web", "--check"),
    ],
)
def test_a_command_line_it_does_not_take_ends_with_2(
    runner: Runner, argv: tuple[object, ...]
) -> None:
    assert runner.run(*argv, code=2).err.startswith("usage: survey.py")


# -- what the texts say to run -------------------------------------------------------
def spans(text: str) -> list[str]:
    """What stands between backticks, on one line or across two."""
    return [" ".join(m[1].split()) for m in re.finditer(r"(?<!`)`([^`]+)`(?!`)", text)]


def test_the_skill_names_commands_that_exist(runner: Runner) -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    named = [s for s in spans(text) if re.match(r"\S+ DIR\b", s)]
    named += re.findall(r"survey\.py (\S+ DIR.*?) <<", text)
    for command in named:
        # N stands for a number. Any other word may stand for itself.
        check_command(shlex.split(re.sub(r"\bN\b", "1", command)))
    # What neither the skill nor the prompts for its readers name, no one would run.
    used = {command.split()[0] for command in named}
    used |= {span for span in spans(text) if span in COMMANDS}
    prompts = (SKILL / "reader-prompt.md").read_text(encoding="utf-8")
    used |= set(re.findall(r"\{\{SURVEY_PY\}\} (\S+)", prompts))
    assert used == set(COMMANDS)
    # A flag that is named alone is one of the command its paragraph is about.
    for paragraph in text.split("\n\n"):
        about = [s.split()[0] for s in spans(paragraph)]
        helps = "".join(runner.run(c, "--help").out for c in about if c in COMMANDS)
        for flag in (s for s in spans(paragraph) if re.fullmatch(r"--[\w-]+", s)):
            assert f"{flag} " in helps or flag == "--help", (flag, about)


def test_the_examples_of_the_skill_are_taken(folder: Folder) -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    lines = text.partition("<<'END'\n")[2].partition("END\n")[0]
    init = text.partition("survey.py init DIR ")[2].partition("```")[0]
    _ = folder.run("init", *shlex.split(init.replace("\\\n", "")))
    ids = [line.split()[0] for line in lines.splitlines()]
    folder.enter(*(record(f"{pid}ffff", f"Paper {pid}") for pid in ids))
    assert "recorded 2 paper(s)" in folder.run("triage", stdin=lines).out


def test_a_prompt_names_commands_that_exist(folder: Folder) -> None:
    folder.enter(record("k1", "A paper"), grade=4, thread="A")
    _ = folder.run("note")
    _ = (folder.dir / "SUMMARY.md").write_text("# S\n", encoding="utf-8")
    for given in (("A",), ("--web",), ("--check",)):
        text = folder.run("brief", *given).out
        assert "{{" not in text
        typed = [shlex.split(s) for s in spans(text) if "survey.py" in s]
        assert typed
        for _, program, *argv in typed:
            assert program == str(SURVEY_PY)
            check_command(argv)


# -- starting it ---------------------------------------------------------------------
def test_an_old_python_is_told_what_is_needed(runner: Runner) -> None:
    pretend = (
        "import runpy, sys; sys.version_info = (3, 9, 6); "
        "runpy.run_path(sys.argv[1], run_name='__main__')"
    )
    done = runner.run_apart("-c", pretend, SURVEY_PY, code=1)
    assert done.out == ""
    assert done.err.startswith("survey.py needs Python 3.10 or newer, and this is 3.9.")
    assert len(done.err.splitlines()) == 1
    # It gets as far as saying so only if that Python can read the file.
    _ = ast.parse(SURVEY_PY.read_text(encoding="utf-8"), feature_version=(3, 6))


def test_it_starts_from_any_folder_and_by_itself(runner: Runner) -> None:
    out = runner.run_apart(SURVEY_PY, "--help").out
    assert out.startswith("usage: survey.py COMMAND DIR ...")
    assert SURVEY_PY.stat().st_mode & 0o111


def test_a_reader_that_stops_early_gets_no_traceback(
    frontier: Folder, runner: Runner
) -> None:
    pretend = (
        "import os, runpy, sys; gone, out = os.pipe(); os.close(gone); os.dup2(out, 1);"
        "sys.path.insert(0, os.path.dirname(sys.argv[1])); "
        "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
    )
    command = (SURVEY_PY, "show", frontier.dir, "frontier")
    assert runner.run_apart("-c", pretend, *command, code=1).err == ""
