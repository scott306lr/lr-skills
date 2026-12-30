"""Sheets for Claude to grade, and what its grades are worth."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

from evals import __main__ as command
from evals.frames import GRADES, SURVEYS, Frame
from evals.grades import Key, auc, draw, kappa, parse, sheet
from evals.program import grade_rules, rules_in
from evals.simulation import Corpus, Review
from evals.support import paper

if TYPE_CHECKING:
    from pathlib import Path

FRAME: Frame = {
    "question": "What do frogs do?",
    "scope": "Ponds.",
    "criterion": "Hops.",
}
RULES = "- **5** hops"


def test_a_sheet_mixes_both_labels_and_keeps_them_to_the_key(review: Review) -> None:
    text, key = sheet(review, FRAME, RULES)
    heads = re.finditer(r"^### (p\d{3})\. (.*) \(2020\)$", text, re.MULTILINE)
    papers = {head[1]: head[2] for head in heads}
    assert len(papers) == 50
    # By their titles, frogs were included and trains were not.
    assert key["included"] == {n: "frogs" in title for n, title in papers.items()}
    assert "A study of frogs and ponds, in3." in text
    assert "question: What do frogs do?\nscope: Ponds.\ncriterion: Hops." in text
    assert RULES in text
    assert review.name == key["review"]
    assert review.name not in text
    assert not re.search("includ|reject|expert", text)


def test_a_sheet_takes_seventy_at_most_and_does_not_sort_them() -> None:
    frogs = [paper(f"in{n}", "frogs") for n in range(10)]
    trains = [paper(f"out{n}", "trains") for n in range(700)]
    corpus = Corpus((*frogs, *trains), ())
    review = Review("Tiny_2020", "", "", corpus, frozenset(p.id for p in frogs))
    _, key = sheet(review, FRAME, RULES)
    labels = list(key["included"].values())
    assert (sum(labels), len(labels)) == (10, 80)
    places = [n for n, included in enumerate(labels) if included]
    assert places[0] < 40 < places[-1]
    assert sheet(review, FRAME, RULES)[1] == key


def test_a_sheet_that_changes_gets_a_new_name(review: Review, tmp_path: Path) -> None:
    first = draw(review, FRAME, tmp_path)
    assert draw(review, FRAME, tmp_path) == first
    second = draw(review, {**FRAME, "scope": "Lakes."}, tmp_path)
    assert second != first
    assert {p.stem for p in (tmp_path / "keys").iterdir()} == {first.stem, second.stem}


def test_the_rules_are_those_of_the_skill() -> None:
    rules = grade_rules()
    assert re.findall(r"^- \*\*(\d)\*\* \w", rules, re.MULTILINE) == list("54321")
    listed = "\n".join(f"- **{n}** is {n}" for n in (5, 4, 3, 2, 1))
    skill = f"# Skill\n\nGrade so:\n\n{listed}\n\nIn doubt,\n3.\nLike this:\n\nx 3"
    assert rules_in(skill) == f"Grade so:\n\n{listed}\n\nIn doubt,\n3."
    with pytest.raises(ValueError, match="no list of the grades"):
        _ = rules_in(skill.replace("- **2** is 2\n", ""))


def test_every_frame_is_complete() -> None:
    for frame in (*GRADES.values(), *SURVEYS.values()):
        assert frame.keys() == Frame.__annotations__.keys()
        assert all(frame.values())


def test_auc_counts_the_pairs_in_the_right_order() -> None:
    # Of six pairs five are in the right order, and in one both have a 3.
    assert auc([5, 3], [3, 1, 1]) == pytest.approx(5.5 / 6)
    assert auc([2, 2], [2]) == 0.5


def test_kappa_is_the_agreement_beyond_chance() -> None:
    # 20 times both say yes, 15 times both say no, and 15 times they differ: they
    # agree on 0.7, and by chance on 0.5 * 0.6 + 0.5 * 0.4 = 0.5.
    one = [True] * 25 + [False] * 25
    other = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    assert kappa(one, other) == pytest.approx(0.4)
    assert kappa([True, False], [False, True]) == -1
    assert kappa([True, True], [True, True]) is None


KEY: Key = {
    "review": "Tiny_2020",
    "included": {"p001": True, "p002": False, "p003": True, "p004": False},
}


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("p001 5\np002 1\np003 4", "no grade for p004"),
        ("p001 5\np001 4", "got 'p001 4'"),
        ("p001 6", "got 'p001 6'"),
        ("p005 1", "got 'p005 1'"),
        ("Here are my grades:", "got 'Here are"),
    ],
)
def test_an_answer_that_is_not_one_grade_for_each_is_refused(
    answer: str, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        _ = parse(answer, KEY)


def test_the_command_scores_every_grader(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "grades"
    (folder / "keys").mkdir(parents=True)
    for name in ("ab12", "cd34"):  # two sheets of one review
        _ = (folder / "keys" / f"{name}.json").write_text(json.dumps(KEY), "utf-8")
    with pytest.raises(ValueError, match="no grades in"):
        _ = command.main(["grades"], tmp_path)
    answers = {
        "ab12.a": (5, 3, 3, 1),
        "ab12.v5.6": (5, 1, 4, 1),
        "cd34.a": (4, 3, 4, 3),
    }
    for name, grades in answers.items():
        lines = "".join(f"p{n:03} {grade}\n" for n, grade in enumerate(grades, 1))
        _ = (folder / f"{name}.txt").write_text(f"{lines}\n", "utf-8")
    assert command.main(["grades"], tmp_path) == 0
    rows = [
        line.strip("| ").split(" | ")
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("| Tiny")
    ]
    a, b, new = "Tiny_2020 ab12, a", "Tiny_2020 ab12, v5.6", "Tiny_2020 cd34, a"
    assert rows == [
        # Of the pairs of a, 5 against 3 and 1 and 3 against 1 are right, and 3
        # against 3 is half right.
        [a, "1 0 1 0 0", "0 0 1 0 1", "0.875", "50%", "0%", "100%", "50%"],
        [b, "1 1 0 0 0", "0 0 0 0 2", "1.000", "100%", "0%", "100%", "0%"],
        [new, "0 2 0 0 0", "0 0 2 0 0", "1.000", "100%", "0%", "100%", "100%"],
        # On which side of 3: yes yes yes no, and yes no yes no. They agree on 0.75,
        # by chance on 0.75 * 0.5 + 0.25 * 0.5 = 0.5. The 3 and the 1 are two apart.
        ["Tiny_2020 ab12, a and v5.6", "0.50", "75%"],
    ]
