"""What a survey has of what experts included."""

from __future__ import annotations

from dataclasses import replace

import pytest

from evals.program import Held
from evals.recall import report
from evals.synergy import Experts, Listed

REVIEW = Listed("Frogs of the whole wide world: a review", "10.1/review", 2020)


def held(name: str, grade: int | None, year: int | None = 2015) -> Held:
    return Held(f"A study of {name}", f"10.1/{name}", year, grade)


def listed(name: str) -> Listed:
    return Listed(f"A study of {name}", f"10.1/{name}", 2015)


def rows(text: str) -> dict[str, tuple[str, str]]:
    table = [line.strip("| ").split(" | ") for line in text.splitlines() if "|" in line]
    return {name: (share, size) for name, share, size in table[2:]}


def missed(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- ")]


PAPERS = [
    held("ponds", 5),
    held("hops", 4),
    held("skin", 3),
    held("toads", 2),
    replace(held("newts", 1), is_unread=True),
    held("eggs", None),
    # Not on the list of the experts.
    held("lakes", 5),
    held("trains", 1),
    held("rails", None, year=None),
]
NAMES = ("ponds", "hops", "skin", "toads", "newts", "eggs", "songs", "legs")


def test_a_paper_outside_the_years_is_not_in_the_survey() -> None:
    later = [replace(held(name, 5), is_outside=True) for name in ("ponds", "hops")]
    papers = [*later, held("hops", 3)]
    experts = Experts(REVIEW, tuple(map(listed, ("ponds", "hops"))))
    text = report(experts, papers)
    fate = "found, and outside the years of the survey"
    assert rows(text)["grade 3 and up"] == ("1 of 2 (50%)", "1")
    assert rows(text)[fate] == ("1 of 2 (50%)", "2")
    assert missed(text) == [f"- {fate}: A study of ponds (2015) 10.1/ponds"]


def test_every_included_paper_is_somewhere() -> None:
    text = report(Experts(REVIEW, tuple(map(listed, NAMES))), PAPERS)
    assert rows(text) == {
        "grade 5": ("1 of 8 (12%)", "2"),
        "grade 4 and up": ("2 of 8 (25%)", "3"),
        "grade 3 and up": ("3 of 8 (38%)", "4"),
        "read, and graded below 3": ("1 of 8 (12%)", "2"),
        "set aside unread": ("1 of 8 (12%)", "1"),
        "found, and not judged yet": ("1 of 8 (12%)", "2"),
        "found, and outside the years of the survey": ("0 of 8 (0%)", "0"),
        "never seen": ("2 of 8 (25%)", "0"),
    }
    assert missed(text) == [
        "- grade 2: A study of toads (2015) 10.1/toads",
        "- set aside unread: A study of newts (2015) 10.1/newts",
        "- found, and not judged yet: A study of eggs (2015) 10.1/eggs",
        "- never seen: A study of songs (2015) 10.1/songs",
        "- never seen: A study of legs (2015) 10.1/legs",
    ]


def test_the_core_is_the_ten_most_cited() -> None:
    names = [f"kind {n} of frog" for n in range(12)]  # the most cited first
    grades = [5, 3, 2, None, *[4] * 8]
    papers = [held(name, grade) for name, grade in zip(names, grades, strict=True)]
    text = report(Experts(REVIEW, tuple(map(listed, names))), papers[1:])
    said = "Of the 10 most cited that the experts included, 9 were found and 7 are at"
    assert f"{said} grade 3 and up." in text


def fate(one: Listed, *papers: Held) -> list[str]:
    """What the report says of one paper that is missed; nothing when it is not."""
    return missed(report(Experts(REVIEW, (one,)), papers))


def test_a_paper_is_known_by_its_doi_and_else_by_its_title() -> None:
    one = Listed("How frogs hop from pond to pond", "10.1/ABC", 2015)
    same_doi = replace(held("x", 4), title="Frog hops", doi="10.1/abc")
    same_title = replace(held("x", 4), title="How Frogs Hop from Pond to Pond.", doi="")
    preprint = replace(same_title, doi="10.48550/arxiv.1")
    for paper in (same_doi, same_title, preprint):
        assert not fate(one, paper)
    assert fate(one, replace(same_doi, doi="10.1/abcd")) == [
        "- never seen: How frogs hop from pond to pond (2015) 10.1/ABC"
    ]


@pytest.mark.parametrize("title", ["Editorial", "青蛙"])
def test_a_title_that_tells_little_does_not_make_two_papers_one(title: str) -> None:
    for doi in ("10.1/b", ""):
        paper = replace(held("x", 5), title=title, doi=doi)
        assert fate(Listed(title, "", 2015), paper) == [f"- never seen: {title} (2015)"]


def test_of_several_records_of_a_work_the_best_graded_one_counts() -> None:
    title = "How frogs hop from pond to pond"
    one = Listed(title, "10.1/a", 2015)
    preprint = Held(title, "10.48550/arxiv.1", 2013, 5)
    unread = Held(title, "10.1/a", 2015, 1, is_unread=True)
    read = replace(unread, is_unread=False)
    assert not fate(one, preprint, unread)
    assert not fate(one, unread, preprint)
    assert fate(one, unread, read) == [f"- grade 1: {title} (2015) 10.1/a"]


def test_what_the_experts_could_not_include_does_not_count() -> None:
    review = Held("Frogs of the whole wide world: a review", "10.1/review", 2020, 5)
    late = held("ponds", 5, year=2021)  # by the year that this source has
    papers = [review, late, held("moons", 5, year=2021), held("hops", 5, year=2020)]
    text = report(Experts(REVIEW, (listed("ponds"),)), papers)
    assert rows(text)["grade 5"] == ("1 of 1 (100%)", "2")
    assert "Papers from after 2020, which do not count: 1." in text
    assert "The review itself was found, and does not count: grade 5." in text


def test_a_survey_that_followed_the_review_had_the_answers() -> None:
    review = Held(
        "Frogs of the whole wide world: a review",
        "10.1/review",
        2020,
        5,
        is_followed=True,
    )
    experts = Experts(REVIEW, (listed("ponds"),))
    warning = "the survey had the list of the experts"
    assert warning in report(experts, [review])
    assert warning not in report(experts, [replace(review, is_followed=False)])
    preprint = replace(review, doi="10.48550/arxiv.1", grade=4)
    both = report(experts, [preprint, replace(review, is_followed=False)])
    assert warning in both
    assert "does not count: grade 5." in both
    assert rows(both)["grade 4 and up"] == ("0 of 1 (0%)", "0")
    assert "The review itself was not found." in report(experts, [])
