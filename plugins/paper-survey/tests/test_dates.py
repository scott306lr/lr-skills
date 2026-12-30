"""When a work came out: what is new, and what no list may claim to know."""

from __future__ import annotations

import re
from calendar import timegm
from typing import TYPE_CHECKING

import pytest
from paper_survey.dates import in_order, in_years

from tests.support import record, undated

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
    dates = re.findall(r"^\w+\|(.+?)\|10\|", out, re.MULTILINE)
    assert dates == ["2025", "2025-03-02", "?"]
    in_full = folder.run("show", "mid", "some", "none").out
    assert re.findall(r"^### \w+ · (\S+) ·", in_full, re.MULTILINE) == [
        "2025-03-02",
        "2025",
        "?",
    ]


def test_a_list_marks_a_date_that_is_still_to_come(
    folder: Folder, outside: Outside
) -> None:
    outside.clock = timegm((2026, 12, 29, 12, 0, 0))
    folder.enter(
        record("issue", "Of an issue to come", date="2027-01-01"),
        record("volume", "Of a volume to come", year=2027),
        record("today", "Of today", date="2026-12-29"),
        record("month", "Of this month", date="2026-12"),
        record("year", "Of this year", year=2026),
        grade=4,
    )
    out = folder.run("show", "survey").out
    mark = "[date of an issue to come] Of "
    marked = re.findall(rf"^(\w+)\|.*\|{re.escape(mark)}", out, re.MULTILINE)
    assert sorted(marked) == ["issue", "volume"]
    assert f"{mark}an issue" in folder.run("show", "issue").out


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
    # Each names another author first, so that the year alone tells.
    others = (("a", 2025), ("b", 2024), ("c", 2020))
    outside.hits["q"] = [record(pid, title, year, by=pid) for pid, year in others]
    _ = folder.run("seed", "--query", "q")
    assert set(folder.papers()) == {"jour", "c"}


def test_a_folder_that_holds_the_years_of_the_records_of_a_work_still_opens(
    folder: Folder,
) -> None:
    printed = {**undated("jour", "One work, in print"), "other_years": [2024]}
    folder.enter(printed, undated("mid", "Another work"), grade=4)
    assert folder.listed("survey", "--by", "recent") == ["mid", "jour"]
    assert "jour|2024|" in folder.run("show", "survey").out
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
        record("near", f"{title} by", year=2026, by="B B"),
        record("far", f"{title}s", 2022, by="C C"),
    )
    _ = folder.run("merge", "pre", "jour")
    out = folder.run("dupes").out
    assert set(re.findall(r"^  (\w+)\|", out, re.MULTILINE)) == {"pre", "near"}


# -- the dates of a survey from before they were asked for ---------------------------
@pytest.fixture
def old(folder: Folder, outside: Outside) -> Folder:
    """A survey of works that have only their years, though S2 knows more of all but
    one."""
    folder.enter(
        {**undated("jour", "One work, in print"), "aliases": ["pre"]},
        undated("mid", "Another work"),
        undated("vague", "Of some day in the year"),
        grade=4,
        traced_back=True,
        traced_fwd=True,
    )
    outside.papers = {str(p["paperId"]): p for p in (PREPRINT, PRINTED, BETWEEN)}
    return folder


DATED = ["vague", "mid", "jour"]


@pytest.mark.parametrize(
    "command", [("seed", "--query", "q"), ("trace", "--from", "mid"), ("atlas",)]
)
def test_an_old_survey_gets_its_dates_when_s2_is_asked_for_something(
    old: Folder, outside: Outside, command: tuple[str, ...]
) -> None:
    assert old.listed("survey", "--by", "recent") != DATED
    _ = old.run(*command)
    assert old.listed("survey", "--by", "recent") == DATED
    # It is one request, and also what S2 has no date for is asked for once.
    _ = old.run(*command)
    assert sum("?fields=publicationDate" in address for address in outside.asked) == 1


def test_a_paper_that_comes_with_its_date_leaves_those_folded_into_it_to_ask_for(
    old: Folder, outside: Outside
) -> None:
    outside.hits["q"] = [PRINTED]
    assert "of 3 record(s), once" in old.run("seed", "--query", "q").err
    assert old.listed("survey", "--by", "recent") == DATED
    assert "|2024-01-30|" in old.run("show", "survey").out


@pytest.mark.parametrize("command", [("seed", "--query", "q"), ("atlas",)])
def test_without_the_dates_every_command_does_what_it_did(
    old: Folder, outside: Outside, command: tuple[str, ...]
) -> None:
    outside.goes_down_for("mid")
    done = old.run(*command)
    assert "4 record(s), once" in done.err
    assert "still have only a year, until a later run asks again" in done.err
    assert "mid|2025|" in old.run("show", "survey").out
    outside.recovers()
    _ = old.run(*command)
    assert old.listed("survey", "--by", "recent") == DATED


def test_a_mistake_in_what_the_human_wrote_comes_before_any_date(
    old: Folder, outside: Outside
) -> None:
    _ = (old.dir / "atlas.json").write_text('{"tilte": "Map"}', encoding="utf-8")
    assert "tilte" in old.run("atlas", code=1).err
    assert outside.asked == []


def test_dates_come_for_500_records_at_a_time_and_those_that_came_stay(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(*(undated(f"p{n}", f"Off topic {n}") for n in range(1100)))
    outside.goes_down_for("p1000")
    assert "  100 still have only a year" in folder.run("seed", "--query", "q").err
    outside.recovers()
    outside.asked.clear()
    assert "of 100 record(s)" in folder.run("seed", "--query", "q").err
    assert len(outside.asked) == 1


@pytest.mark.parametrize("comes_again", [True, False])
def test_no_paper_leaves_the_survey_for_its_date(
    folder: Folder, outside: Outside, *, comes_again: bool
) -> None:
    folder.enter(undated("p", "In print by now", year=2024), grade=4)
    _ = folder.run("init", "--years", "-2024")
    printed = record("p", "In print by now", date="2025-02-01")
    outside.papers["p"] = printed
    outside.hits["q"] = [printed] if comes_again else []
    _ = folder.run("seed", "--query", "q")
    assert folder.listed("survey") == ["p"]
    assert "|2024|" in folder.run("show", "survey").out


def test_a_record_that_lacks_its_date_makes_its_work_lack_it(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(PRINTED, undated("pre", "One work", year=2024))
    outside.papers["pre"], outside.papers["jour"] = PREPRINT, PRINTED
    _ = folder.run("merge", "jour", "pre")
    assert "|2024|" in folder.run("show", "frontier").out
    _ = folder.run("seed", "--query", "q")
    assert "|2024-01-30|" in folder.run("show", "frontier").out
