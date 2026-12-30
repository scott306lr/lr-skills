"""The program under test: the only module here that knows its commands, its lines and
its folder. When those change, change this.

It is used as a person uses it. A survey folder holds the papers of the review as what
one search brought in; `triage` takes the answers; the citations of a paper become known
when it gets a grade to trace; and `show DIR frontier` gives the order.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, NoReturn, cast

from paper_survey import cli
from paper_survey.folder import (
    GRADES,
    IN_SURVEY,
    TO_TRACE,
    Answer,
    Survey,
    Years,
)
from paper_survey.stopping import enough
from paper_survey.titles import TELLING_TITLE, normal_title
from paper_survey.world import World

from evals import ROOT
from evals.simulation import Corpus, Paper, Review

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

    from paper_survey.s2 import S2Paper

    from evals.simulation import Lots

# The grade of a paper by its label. The citations of an included one are followed.
_GRADES = {True: TO_TRACE, False: IN_SURVEY - 1}


# After how many papers in a row that do not belong it lets the rest go unread.
STOP_RULE = enough
# The best grade, the one from which the citations of a paper are followed, and the one
# from which it is in the survey.
BEST, FOLLOWED, KEPT = GRADES[-1], TO_TRACE, IN_SURVEY


def version() -> str:
    """The last commit that changed the program, and whether it was changed since."""
    last = subprocess.run(
        ["/usr/bin/env", "git", "log", "-1", "--format=%h", "--", "skills"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if last.returncode:  # a copy without its history
        return "unknown version"
    changes = subprocess.run(
        ["/usr/bin/env", "git", "status", "--porcelain", "--", "skills"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return last.stdout.strip() + ("+changes" if changes.stdout else "")


def _offline(*_: object) -> NoReturn:
    msg = "the evaluation asks nothing of the network"
    raise AssertionError(msg)


def _world(typed: str = "") -> World:
    return World(
        env={},
        home=Path("/nonexistent"),
        fetch=_offline,
        gh_token=_offline,
        read_input=lambda: typed,
        now=lambda: 0.0,
        wait=_offline,
    )


def _run(*argv: str, typed: str = "") -> None:
    """Run a command, and raise what it says when it fails."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(list(argv), _world(typed))
        except SystemExit as e:  # it does not know the command or a flag
            code = e.code
    if code:
        said = out.getvalue() + err.getvalue()
        msg = f"survey.py {' '.join(argv)} failed: {said}"
        raise RuntimeError(msg)
    _ = sys.stderr.write(err.getvalue())


class ProgramOrder:
    """The frontier of a survey, as the program lists it."""

    def __init__(self, corpus: Corpus, lots: Lots, folder: str) -> None:
        self._dir: str = f"{folder}/survey"
        # The program lists papers it holds for equal by id, so ids go by lot.
        by_lot = sorted((p.id for p in corpus.papers), key=lots)
        ids = {pid: f"{n:08x}" for n, pid in enumerate(by_lot)}
        self._sent: dict[str, S2Paper] = {
            p.id: _sent(ids[p.id], p) for p in corpus.papers
        }
        self._cited: dict[str, list[S2Paper]] = {pid: [] for pid in ids}
        self._citing: dict[str, list[S2Paper]] = {pid: [] for pid in ids}
        for citing, cited in corpus.citations:
            self._cited[citing].append(self._sent[cited])
            self._citing[cited].append(self._sent[citing])
        # No question, as the data has none and the program would go by it.
        _run("init", self._dir)
        survey = Survey.open(Path(self._dir), _world())
        found = list(self._sent.values())
        _ = survey.add_search("", found, limit=len(found), years=Years())
        # Records that the program takes for one work are one paper to it.
        self._node: dict[str, str] = {pid: survey.find(ids[pid]).id for pid in ids}
        self._unread: dict[str, list[str]] = {}
        for pid, node in self._node.items():
            self._unread.setdefault(node, []).append(pid)
        self._judged: dict[str, bool] = {}

    def judge(self, answers: Mapping[str, bool]) -> None:
        for pid in answers:
            self._unread[self._node[pid]].remove(pid)
        # A work is included when one of its records is, whichever was read first.
        works: dict[str, bool] = {}
        for pid, yes in answers.items():
            node = self._node[pid]
            works[node] = yes or works.get(node, self._judged.get(node, False))
        lines = [f"{node} {_GRADES[yes]}" for node, yes in works.items()]
        _run("triage", self._dir, typed="\n".join(lines))
        self._judged |= works
        survey = Survey.open(Path(self._dir), _world())
        # What `trace` enters, but for papers that the review does not have.
        found: list[Answer] = []
        for pid in sorted(pid for pid, yes in answers.items() if yes):
            if cited := self._cited[pid]:
                found.append(Answer(self._node[pid], "backward", cited))
            if citing := self._citing[pid]:
                found.append(Answer(self._node[pid], "forward", citing))
        if found:
            survey.add_traces(found)

    def next(self, count: int) -> list[str]:
        # Another record of a paper that was judged is known at sight.
        known = [pid for node in self._judged for pid in self._unread[node]]
        # What `show` lists, but that stops at what fits in one output.
        survey = Survey.open(Path(self._dir), _world())
        listed = [p.id for p in survey.by_promise(survey.frontier)[:count]]
        return known + [pid for node in listed for pid in self._unread.get(node, ())]


def _sent(pid: str, p: Paper) -> S2Paper:
    """A paper as Semantic Scholar sends it, with what the data says of it."""
    said = {
        "paperId": pid,
        "title": " ".join(p.title.split()),
        "abstract": p.abstract,
        "year": p.year,
        "citationCount": p.cites,
    }
    return cast("S2Paper", cast("object", said))


def telling_title(title: str) -> str:
    """The same for titles that name one work, and "" for one too short to tell."""
    plain = normal_title(title)
    # The program also asks for one year or one first author. That is left out here, as
    # the data has no authors, and a preprint and what came of it often differ in years.
    return plain if len(plain) >= TELLING_TITLE else ""


def grade_rules() -> str:
    """What the skill tells Claude about the grades, word for word."""
    skill = ROOT / "skills" / "paper-survey" / "SKILL.md"
    return rules_in(skill.read_text(encoding="utf-8"))


def rules_in(skill: str) -> str:
    """The list of the grades, with the paragraphs before and after it. Without the
    end of the last one when that leads on to something else, with a colon."""
    paragraphs = skill.split("\n\n")
    wanted = [str(grade) for grade in reversed(GRADES)]
    for n, paragraph in enumerate(paragraphs):
        if re.findall(r"^- \*\*(\d)\*\*", paragraph, re.MULTILINE) == wanted:
            around = "\n\n".join(paragraphs[n - 1 : n + 2])
            return re.sub(r"\s[^.]*:$", "", around)
    msg = "SKILL.md has no list of the grades any more, from 5 to 1, as '- **5** ...'"
    raise ValueError(msg)


@contextmanager
def _opened(folder: Path) -> Generator[Survey]:
    """A survey that is only read: opening one leaves a lock in it, so this opens a
    copy."""
    with TemporaryDirectory(prefix="paper-survey-evals-") as copy:
        skip = shutil.ignore_patterns(".cache", "notes", "*.html")
        _ = shutil.copytree(folder, copy, ignore=skip, dirs_exist_ok=True)
        yield Survey.open(Path(copy), _world())


@dataclass(frozen=True)
class Held:
    """A paper in a survey folder, and what became of it."""

    title: str
    doi: str  # "" when the survey has none
    year: int | None
    grade: int | None  # None while nobody has judged it
    is_unread: bool = False  # a rule gave the grade, and nobody has read the title
    is_followed: bool = False  # its references were brought in
    is_outside: bool = False  # the years of the survey leave it out, whatever its grade


def read_papers(folder: Path) -> list[Held]:
    """All papers of a survey folder."""
    with _opened(folder) as survey:
        return [
            Held(
                p.title,
                p.doi,
                p.year,
                p.grade,
                is_unread=p.is_set_aside_unread,
                is_followed="backward" in p.traced,
                is_outside=survey.is_outside(p),
            )
            for p in survey.papers.values()
        ]


def read_survey(folder: Path) -> Review:
    """The papers of a survey folder that someone judged, as a review to screen
    again."""
    with _opened(folder) as survey:
        judged = {
            p.id
            for p in survey.inside
            if p.grade is not None and not p.is_set_aside_unread
        }
        return Review(
            name=folder.resolve().name,
            domain="",
            field="",
            corpus=Corpus(
                papers=tuple(
                    Paper(p.id, p.title, p.abstract, p.year, p.cites)
                    for p in survey.papers.values()
                    if p.id in judged
                ),
                citations=tuple(c for c in survey.citations if judged.issuperset(c)),
            ),
            included=frozenset(judged & {p.id for p in survey.graded(IN_SURVEY)}),
        )
