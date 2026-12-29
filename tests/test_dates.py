"""When a work came out: what is new, and what no list may claim to know."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from paper_survey.dates import in_order, in_years

from tests.support import record

if TYPE_CHECKING:
    from tests.support import Folder, Outside

PREPRINT = record("pre", "One work", date="2024-01-30", arxiv="2401.1")
PRINTED = record("jour", "One work, in print", date="2025-12-01", arxiv="2401.1")
BETWEEN = record("mid", "Another work", date="2025-03-02")


# -- a date --------------------------------------------------------------------------
def test_dates_are_in_the_order_of_time() -> None:
    # What is not known of a date puts it in the middle of what it leaves open.
    dates = ["2023-12-31", "2024-01-01", "2024-06-30", "2024", "2024-07-02"]
    dates += ["2024-12-14", "2024-12", "2024-12-18", "2024-12-31", "2025-01"]
    as_text = sorted(dates)
    assert as_text != dates
    assert sorted(as_text, key=in_years) == dates
    assert 2024 < in_years("2024-01-01") < 2024.01
    assert 2024.99 < in_years("2024-12-31") < 2025


def test_a_fuller_date_stands_for_one_that_it_fits_into() -> None:
    assert in_order(["2024", "", "2025", "2024-05-03", "2024-05"]) == (
        "2024-05-03",
        "2025",
    )
    assert in_order(["2025-02-01", "2024", "2024"]) == ("2024", "2025-02-01")


# -- the date of a work --------------------------------------------------------------
def test_the_newest_come_first_also_within_a_year(folder: Folder) -> None:
    folder.enter(
        record("jan", "Of January", date="2025-01-15"),
        record("some", "Of some day in the year", year=2025),
        record("dec", "Of December", date="2025-12-15"),
        record("last", "Of the year before", date="2024-12-31"),
        {**record("none", "Of nobody knows when"), "year": None},
        grade=4,
    )
    in_time = ["dec", "some", "jan", "last", "none"]
    assert folder.listed("survey", "--by", "recent") == in_time


def test_a_list_shows_the_date_and_no_more_than_is_known(folder: Folder) -> None:
    unknown = {**record("none", "Of nobody knows when"), "year": None}
    folder.enter(BETWEEN, record("some", "Of some day", year=2025), unknown, grade=4)
    out = folder.run("show", "survey", "--by", "recent").out
    dates = re.findall(r"^\w+\|0\|0\.00\|(.+?)\|", out, re.MULTILINE)
    assert dates == ["2025", "2025-03-02", "?"]
    in_full = folder.run("show", "mid", "some", "none").out
    assert re.findall(r"^### \w+ · (\S+) ·", in_full, re.MULTILINE) == [
        "2025-03-02",
        "2025",
        "?",
    ]


def test_a_new_note_has_the_date(folder: Folder) -> None:
    folder.enter(BETWEEN, grade=4)
    _ = folder.run("note", "mid")
    assert "\ndate: 2025-03-02\n" in folder.note("mid").read_text(encoding="utf-8")


@pytest.mark.parametrize("found", [[PREPRINT, PRINTED], [PRINTED, PREPRINT]])
def test_a_work_is_as_old_as_its_first_record(
    folder: Folder, outside: Outside, found: list[dict[str, object]]
) -> None:
    outside.hits["q"] = [*found, BETWEEN]
    _ = folder.run("seed", "--query", "q")
    node = found[0]["paperId"]
    _ = folder.judge(f"{node} 4", "mid 4")
    assert folder.listed("survey", "--by", "recent") == ["mid", node]


@pytest.mark.parametrize("keep", ["pre", "jour"])
def test_a_work_is_as_old_as_the_first_of_what_is_merged(
    folder: Folder, keep: str
) -> None:
    folder.enter(PREPRINT, PRINTED, BETWEEN, grade=4)
    _ = folder.run("merge", keep, "jour" if keep == "pre" else "pre")
    assert folder.listed("survey", "--by", "recent") == ["mid", keep]
    # And it is from the years of either.
    for years, count in (("2024", 1), ("2025", 2), ("2023", 0), ("", 2)):
        _ = folder.run("init", "--years", years)
        assert len(folder.listed("survey")) == count


def test_a_title_marks_a_work_by_the_year_of_any_of_its_records(
    folder: Folder, outside: Outside
) -> None:
    title = "A title that is long enough to tell a work"
    folder.enter({**PREPRINT, "title": title}, {**PRINTED, "title": title})
    _ = folder.run("merge", "jour", "pre")
    again = [record("a", title, date="2025-06-01"), record("b", title, year=2024)]
    outside.hits["q"] = [*again, record("c", title, year=2020)]
    _ = folder.run("seed", "--query", "q")
    assert set(folder.papers()) == {"jour", "c"}


def undated(paper: dict[str, object], **more: object) -> dict[str, object]:
    """A paper as folders held it before its date was asked for."""
    kept = {k: v for k, v in paper.items() if k != "publicationDate"}
    return {**kept, **more}


def test_a_folder_that_holds_the_years_of_the_records_of_a_work_still_opens(
    folder: Folder,
) -> None:
    folder.enter(undated(PRINTED, other_years=[2024]), undated(BETWEEN), grade=4)
    assert folder.listed("survey", "--by", "recent") == ["mid", "jour"]
    for years, count in (("2024", 1), ("2025", 2), ("2023", 0)):
        _ = folder.run("init", "--years", years)
        assert len(folder.listed("survey")) == count


def test_a_day_that_was_known_stays_known(folder: Folder, outside: Outside) -> None:
    folder.enter(PREPRINT, grade=4)
    for now in (
        record("pre", "One work", date="2025-12-01"),
        record("pre", "One work", year=2024),
    ):
        outside.hits["q"] = [now]
        _ = folder.run("seed", "--query", "q")
        # Else the kept answer would come again.
        _ = [path.unlink() for path in (folder.dir / ".cache").glob("*.json")]
        assert "|2024-01-30|" in folder.run("show", "survey").out


def test_a_near_title_from_the_year_beside_that_of_any_record_is_one_to_check(
    folder: Folder,
) -> None:
    title = "A title that is long enough to tell a work"
    folder.enter({**PREPRINT, "title": title}, {**PRINTED, "title": title})
    folder.enter(
        record("near", f"{title} by", year=2026), record("far", f"{title}s", 2022)
    )
    _ = folder.run("merge", "pre", "jour")
    out = folder.run("dupes").out
    assert set(re.findall(r"^  (\w+)\|", out, re.MULTILINE)) == {"pre", "near"}
