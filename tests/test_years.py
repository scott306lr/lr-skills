"""The years of a survey, which say of a paper that it is none of its business."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, Outside, commands_in, record

if TYPE_CHECKING:
    from tests.support import Record

TRACED = {"traced_back": True, "traced_fwd": True}
OLD = record("old", "An early paper", year=1999)
NEW = record("new", "A late paper", year=2024)
NOW = record("now", "A paper of its time", year=2020)
UNDATED = {**record("undated", "A paper without a year"), "year": None}


@pytest.fixture
def dated(folder: Folder) -> Folder:
    """Four papers without a grade, in a survey of papers from 2018 to 2022."""
    folder.enter(OLD, NEW, NOW, UNDATED)
    _ = folder.run("init", "--years", "2018-2022")
    return folder


def test_a_paper_from_outside_the_years_waits_for_no_grade(dated: Folder) -> None:
    # Without a year nobody knows, so someone has to look.
    assert set(dated.listed("frontier")) == {"now", "undated"}
    out = dated.run("status", "--provenance").out
    assert "papers: 4   citations: 0   to judge: 2" in out
    assert "  grades: 2 without a grade\n" in out
    left_out = "2 paper(s), which nobody had to judge"
    assert f"  from outside the years 2018-2022: {left_out}\n" in out
    assert f"- **From outside the years 2018-2022:** {left_out}.\n" in out
    assert "set aside 2 paper(s)" in dated.run("set-aside", "--early").out
    assert "never read, even by title: 2 of 2 papers" in dated.run("status").out
    assert dated.papers()["new"]["grade"] is None


@pytest.mark.parametrize(
    ("years", "waiting"),
    [
        ("2020", {"now", "undated"}),
        ("2020-", {"new", "now", "undated"}),
        ("-2020", {"old", "now", "undated"}),
        ("", {"old", "new", "now", "undated"}),
    ],
)
def test_the_years_can_be_open_and_can_change(
    dated: Folder, years: str, waiting: set[str]
) -> None:
    out = dated.run("init", "--years", years).out
    assert set(dated.listed("frontier")) == waiting
    assert ("  years: " in out) == bool(years)
    # What is not given stays.
    _ = dated.run("init", "--target", "A server")
    assert set(dated.listed("frontier")) == waiting


@pytest.mark.parametrize(
    "years", ["soon", "2022-2018", "2018-2020-2022", "2018,", "19-22"]
)
def test_years_that_make_no_sense_are_refused(dated: Folder, years: str) -> None:
    done = dated.run("init", "--years", years, code=2)
    assert f"want years such as 2019-, -2022 or 2018-2022, got '{years}'" in done.err


def test_a_paper_that_the_user_named_may_be_from_any_year(
    dated: Folder, outside: Outside
) -> None:
    outside.papers["10.1/old"] = OLD
    _ = dated.run("seed", "--id", "10.1/old")
    assert set(dated.listed("frontier")) == {"old", "now", "undated"}
    assert set(dated.listed("survey")) == set()
    _ = dated.judge("old 5")
    assert dated.listed("survey") == ["old"]


def test_a_paper_that_another_names_is_told_to_be_outside_the_years(
    dated: Folder,
) -> None:
    outside = "without a grade, from outside the years of the survey\n"
    named = ("--title", str(OLD["title"]), "--title", str(NOW["title"]))
    assert dated.run("seed", *named).err.count(outside) == 1


def test_a_search_asks_for_the_years_and_a_trace_leaves_the_others_out(
    dated: Folder, outside: Outside
) -> None:
    outside.hits["q"] = [NOW]
    _ = dated.run("seed", "--query", "q")
    assert "year=2018-2022" in outside.asked[-1]
    _ = dated.judge("now 4", "undated 1")
    outside.citations["now"] = [record("later", "Built on it", year=2025)]
    outside.references["now"] = [record("base", "What it built on", year=2019)]
    out = dated.run("trace").out
    assert "2 of them new" in out
    assert dated.listed("frontier") == ["base"]
    assert "years 2018-2022: 3 paper(s)" in dated.run("status").out


def test_a_grade_outlives_a_change_of_the_years(folder: Folder) -> None:
    folder.enter(NEW, NOW, grade=4, **TRACED)
    out = folder.run("init", "--years", "-2022").out
    assert "years: -2022; 1 paper(s) found are from outside them" in out
    assert folder.listed("survey") == ["now"]
    assert "1 of 1 papers of grade 4 and up" in folder.run("status").out
    assert folder.listed("left-out") == []
    # The years are no question of how much a paper matters.
    assert folder.listed("regrade") == []
    _ = folder.run("init", "--years", "")
    assert set(folder.listed("survey")) == {"new", "now"}


def test_a_grade_does_not_let_a_paper_in(dated: Folder) -> None:
    dated.cite(("now", "old"))
    done = dated.judge("old 4", "now 4")
    assert (
        "1 of them are from outside the years 2018-2022, so they stay out" in done.out
    )
    assert dated.listed("survey") == ["now"]
    assert "[outside the years] An early paper" in dated.run("show", "hubs").out


def test_wider_years_start_the_row_of_papers_read_again(folder: Folder) -> None:
    late = [record(f"late{n}", f"Late {n}", year=2024) for n in range(60)]
    folder.enter(*late, *(record(f"p{n}", f"Early {n}") for n in range(120)))
    folder.enter(record("in", "One that belongs"), grade=4)
    _ = folder.run("init", "--years", "2025")
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 50)))
    assert "the last 50 from the top held nothing" in folder.run("status").out
    _ = folder.run("init", "--years", "2024-")
    assert "from the top held nothing" not in folder.run("status").out


def test_a_work_that_turns_out_to_belong_starts_the_row_again(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(record("pre", "One work", year=2022, arxiv="2212.1"))
    folder.enter(*(record(f"p{n}", f"Off topic {n}", year=2024) for n in range(120)))
    folder.enter(record("in", "One that belongs", year=2024), grade=4)
    _ = folder.run("init", "--years", "2023-")
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 50)))
    row = "the last 50 from the top held nothing"
    assert row in folder.run("status").out
    outside.hits["q"] = [record("jour", "In print", year=2023, arxiv="2212.1")]
    _ = folder.run("seed", "--query", "q")
    assert "pre" in folder.listed("frontier", "--top", 100)
    assert row not in folder.run("status").out


def test_a_grade_for_a_paper_from_outside_ends_no_row(folder: Folder) -> None:
    folder.enter(OLD, *(record(f"p{n}", f"Off topic {n}") for n in range(120)))
    folder.enter(record("in", "One that belongs"), grade=4)
    _ = folder.run("init", "--years", "2010-")
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 50)))
    _ = folder.judge("old 5")
    assert "the last 50 from the top held nothing" in folder.run("status").out


def test_a_paper_from_outside_is_on_the_map_only_for_its_thread(folder: Folder) -> None:
    folder.enter(OLD, {**OLD, "paperId": "older", "title": "Another"}, NOW, grade=4)
    _ = folder.run("note")
    _ = folder.judge("old - A")
    _ = folder.run("init", "--years", "2010-")
    _ = folder.run("atlas")
    titles = {work["title"] for work in folder.page()["papers"]}
    assert titles == {OLD["title"], NOW["title"]}


def found_again(folder: Folder) -> list[Record]:
    """Twenty traced papers of grade 4, which the search for "q" returns, after a wide
    search for "thing", which returns one. Ten of them are enough to end the search."""
    folder.looked_wide()
    papers = [record(f"p{n}", f"On the question {n}") for n in range(20)]
    folder.enter(*papers, grade=4, **TRACED)
    folder.outside.hits["q"] = papers
    folder.outside.holding['("thing")'] = papers[:1]
    return papers


def test_searches_from_before_the_years_were_on_record_still_count(
    folder: Folder,
) -> None:
    _ = found_again(folder)
    seed = ("seed", "--query", "q", "--limit", 100)
    _ = folder.run(*seed)
    told = {"query": "q", "limit": 100, "made_for": 0, "after_round": 0}
    wide, *_ = folder.meta()["searches"]
    folder.set_meta(searches=[wide, {**told, "is_again": False}])
    assert "SATURATED" in folder.run("status").out
    assert "SATURATED" in folder.run(*seed).out


def test_searches_of_other_years_prove_nothing(folder: Folder) -> None:
    _ = found_again(folder)
    _ = folder.run("seed", "--query", "q", "--limit", 9)
    done = folder.run("seed", "--query", "q", "--limit", 10)
    assert "SATURATED" in done.out
    _ = folder.run("init", "--years", "2015-")
    out = folder.run("status").out
    lacks = "not saturated: no search was made for all with the key terms since the"
    assert f"{lacks} question or the years changed\n" in out
    (again,) = commands_in(out)
    query = ["--query", "q", "--limit", "10"]
    assert again == ["seed", str(folder.dir), *query, "--terms", "thing"]
    wide = folder.run("seed", *again[-2:]).out
    assert "found 0 of the 20" in wide
    assert commands_in(wide) == [["seed", str(folder.dir), *query]]
    assert "SATURATED" in folder.run("seed", *query).out


def test_a_search_counts_for_the_years_that_it_asked_for(
    folder: Folder, outside: Outside
) -> None:
    _ = found_again(folder)
    outside.meanwhile("q", lambda: folder.run("init", "--years", "2015-"))
    _ = folder.run("seed", "--query", "q", "--limit", 100)
    out = folder.run("seed", "--terms", "thing").out
    assert "found 0 of the 20" in out
    assert commands_in(out)[0][2:4] == ["--query", "q"]


def test_searches_from_before_the_record_are_made_again_for_other_years(
    folder: Folder, outside: Outside
) -> None:
    folder.set_meta(seed_queries=["one", "two"])
    outside.hits["one"] = found_again(folder)[:9]
    _ = folder.run("init", "--years", "2015-")
    (again,) = commands_in(folder.run("status").out)
    queries = ["--query", "one", "--query", "two"]
    assert again == ["seed", str(folder.dir), *queries, "--terms", "thing"]
    out = folder.run("seed", *again[2:]).out
    assert "found 9 of the 20" in out
    assert commands_in(out) == [["seed", str(folder.dir), "--query", "..."]]
    # Without years it is a search of before again. The last wide one was for others.
    _ = folder.run("init", "--years", "")
    (wide,) = commands_in(folder.run("status").out)
    assert wide == ["seed", str(folder.dir), "--terms", "thing"]
    out = folder.run("seed", *wide[2:]).out
    assert commands_in(out) == [["seed", str(folder.dir), "--query", "..."]]
    assert ", from the years" not in folder.run("status").out
    assert "found 0 of the 20" in folder.run("seed", *again[2:]).out


@pytest.mark.parametrize("keep", ["old", "now"])
def test_a_work_belongs_when_one_of_its_records_is_from_the_years(
    dated: Folder, keep: str
) -> None:
    _ = dated.run("merge", keep, "now" if keep == "old" else "old")
    assert set(dated.listed("frontier")) == {keep, "undated"}
    _ = dated.run("init", "--years", "-2000")
    assert keep in dated.listed("frontier")
    _ = dated.run("init", "--years", "2005-2010")
    assert set(dated.listed("frontier")) == {"undated"}


@pytest.mark.parametrize("first", [0, 1])
def test_a_work_belongs_whichever_of_its_records_came_first(
    dated: Folder, outside: Outside, first: int
) -> None:
    preprint = record("pre", "One work", year=2022, arxiv="2212.1")
    journal = record("jour", "One work, in print", year=2023, arxiv="2212.1")
    outside.hits["q"] = [preprint, journal][:: 1 - 2 * first]
    _ = dated.run("seed", "--query", "q")
    assert set(dated.listed("frontier")) & {"pre", "jour"}
