from __future__ import annotations

import itertools
import json
import re
from itertools import combinations
from typing import TYPE_CHECKING

import pytest
from paper_survey.folder import Survey, SurveyError
from paper_survey.reading import set_aside, stretch
from paper_survey.world import World

from tests.support import Folder, commands_in, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Outside, Record, Result, Runner

KEEP = record("k1", "Keep paper number one with title")


def passes(folder: Folder) -> dict[str, int]:
    return {pid: p["pass"] for pid, p in folder.papers().items()}


def grades(folder: Folder) -> dict[str, int | None]:
    return {pid: p["grade"] for pid, p in folder.papers().items()}


# -- what a view lists ----------------------------------------------------------------
VIEWS = ["frontier", "survey", "left-out", "hubs"]


@pytest.mark.parametrize("view", VIEWS)
def test_the_views_to_grade_are_headed_by_what_decides_a_grade(
    folder: Folder, view: str
) -> None:
    folder.enter(record("k1", "Keep paper on speculative experts"), grade=4)
    assert folder.run("show", view).out.startswith(f"# {view} (")
    scope = "In: LLM serving.\nOut: vision."
    _ = folder.run("init", "--target", "Qwen3.5-35B-A3B", "--scope", scope)
    _ = folder.run("init", "--criterion", "Real\nhardware", "--criterion", "Has code")
    heading = "# scope: In: LLM serving. Out: vision.\n"
    heading += "# criterion: Real hardware\n# criterion: Has code\n"
    if view == "survey":  # these have their grades
        heading = ""
    assert folder.run("show", view).out.startswith(f"{heading}# {view} (")


def test_a_paper_the_human_named_is_marked_in_every_list(folder: Folder) -> None:
    title = "One long title that two records share"
    folder.enter(record("a1", title), record("a2", title))
    folder.set_meta(must_include={"2606.13705": "a2", "2601.22484": None})
    mark = f"[must-include] {title}"
    assert folder.run("show", "frontier").out.count(mark) == 1
    assert f" · {mark}\n" in folder.run("show", "a2").out
    assert f"p0|{mark}\n" in folder.run("dupes").out


def test_a_paper_without_a_date_is_marked_when_the_survey_has_years(
    folder: Folder,
) -> None:
    folder.enter({**record("a1", "Of who knows when"), "year": None})
    folder.enter(record("a2", "Of a year", 2024))
    assert "a1|?|10|Of who knows when\n" in folder.run("show", "frontier").out
    _ = folder.run("init", "--years", "-2024")
    out = folder.run("show", "frontier").out
    assert "a1|?|10|[maybe outside the years] Of who knows when\n" in out
    assert "a2|2024|10|Of a year\n" in out
    assert "[maybe outside the years] Of who" in folder.run("show", "a1").out


def test_a_paper_with_only_a_title_is_marked(folder: Folder) -> None:
    """So that nobody asks for an abstract that is not there."""
    folder.enter({**record("a1", "Only a title"), "abstract": None})
    folder.enter(
        {**record("a2", "In short"), "abstract": None, "tldr": {"text": "It."}}
    )
    folder.enter(record("a3", "With an abstract"))
    out = folder.run("show", "frontier").out
    assert re.findall(r"\[no abstract\] (.*)", out) == ["Only a title"]


def test_the_ids_of_a_view_go_back_into_triage(folder: Folder) -> None:
    ids = ["0123456789", "0123456799", "2222222222"]
    folder.enter(*(record(pid, f"Candidate {pid}") for pid in ids))
    # As short as can be, but for two that begin alike.
    shown = folder.listed("frontier")
    assert sorted(shown) == ["0123456789", "0123456799", "22222222"]
    _ = folder.judge(*(f"{pid} 3" for pid in shown))
    assert set(grades(folder).values()) == {3}


def test_a_view_says_what_it_lists_and_what_comes_next(linked: Folder) -> None:
    out = linked.run("show", "frontier", "--top", 1).out
    assert (
        out
        == f"""\
# frontier (3, 1 shown): papers nobody has judged yet, by their words and \
their links to the survey
# id|date|cites|title
c1|2025|10|Niche
{name_of_rest(out)}|all of the above without a line of their own
next: survey.py triage {linked.dir}  # takes 'ID GRADE [THREAD]' lines
"""
    )
    out = linked.run("show", "survey", "--top", 1).out
    assert (
        "(3, 1 shown): papers in the survey, which have grade 3 and up, by grade,"
        in out
    )
    assert "\n# id|date|cites|grade, pass, thread|title\nk2|2025|50|5 p1|Keep" in out
    assert commands_in(out) == [
        ["show", str(linked.dir), "frontier"],
        ["note", str(linked.dir), "ID"],
    ]
    out = linked.run("show", "left-out").out
    assert out.startswith("# left-out (0, 0 shown): papers with a grade below 3")
    assert "next:" not in out


def name_of_rest(listing: str) -> str:
    """What stands for the rest of a list, as the list itself says."""
    found = re.search(r"^(rest-[\w-]+)\|all of the above", listing, re.MULTILINE)
    assert found
    return found[1]


@pytest.mark.parametrize("view", ["frontier", "left-out", "hubs"])
def test_a_list_is_cut_to_what_can_be_read_at_once(folder: Folder, view: str) -> None:
    grade = None if view == "frontier" else 2
    papers = [record(f"p{n}", f"Paper {n}") for n in range(60)]
    folder.enter(*papers, grade=grade)
    folder.enter(record("in", "One that belongs"), grade=4)
    folder.cite(*(("in", f"p{n}") for n in range(60)))
    assert f"# {view} (60, 50 shown)" in folder.run("show", view).out
    assert len(folder.listed(view, "--top", 55)) == 55


def test_the_frontier_lists_no_more_than_fits_in_one_output(folder: Folder) -> None:
    folder.enter(*(record(f"p{n}", f"{n} {'x' * 200}") for n in range(400)))
    out = folder.run("show", "frontier", "--top", 300).out
    assert 20_000 < len(out) < 30_000
    shown = re.findall(r"^(p\d+)\|", out, re.MULTILINE)
    assert f"(400, {len(shown)} shown, as more do not fit in one output)" in out
    # The rest is of these, and not of all that were asked for.
    _ = folder.judge(f"{name_of_rest(out)} 1")
    assert {pid for pid, grade in grades(folder).items() if grade} == set(shown)
    # A list that no line grades as a whole may go to a file.
    assert len(folder.listed("left-out", "--top", 300)) == len(shown)
    _ = folder.run("set-aside", "--early")
    assert len(folder.listed("left-out", "--top", 300)) == 300


def test_papers_are_shown_with_their_abstracts_by_their_ids(linked: Folder) -> None:
    linked.enter({**record("a1", "Of interest"), "abstract": "What\nit found."})
    out = linked.run("show", "a1", "k3").out
    assert (
        out
        == f"""### a1 · 2025 · - p0 · Of interest
What it found.

### k3 · 2025 · 4 p2 · Keep read
Abstract of Keep read.

next: survey.py triage {linked.dir}  # takes 'ID GRADE [THREAD]' lines
"""
    )


def test_a_wrong_id_costs_none_of_the_others(linked: Folder) -> None:
    done = linked.run("show", "c1", "nosuch", "k", "k3", code=1)
    assert re.findall(r"^### (\w+)", done.out, re.MULTILINE) == ["c1", "k3"]
    assert done.err == (
        "no paper of the survey has the id 'nosuch'\n"
        "3 papers have an id that starts with 'k': give more\n"
    )


def test_papers_that_do_not_fit_in_one_output_come_in_the_next(folder: Folder) -> None:
    ids = [f"p{n}" for n in range(7)]
    folder.enter(*({**record(pid, "Long"), "abstract": "x" * 8000} for pid in ids))
    shown: list[list[str]] = []
    asked = ["show", str(folder.dir), *ids]
    while asked[0] == "show":
        out = folder.run("show", *asked[2:]).out
        assert len(out) < 30_000
        shown.append(re.findall(r"^### (\w+)", out, re.MULTILINE))
        (asked,) = commands_in(out)
    assert shown == [ids[:3], ids[3:6], ids[6:]]
    # One that is too long by itself is shown all the same.
    folder.enter({**record("big", "Longer"), "abstract": "x" * 40_000})
    assert "### big" in folder.run("show", "big", "p1").out


def test_what_is_neither_a_view_nor_an_id_is_told_both(linked: Folder) -> None:
    done = linked.run("show", "everything", code=1)
    assert "no paper of the survey has the id 'everything'" in done.err
    assert "takes one view: frontier, survey, left-out, hubs, regrade" in done.err


# -- what the views list -------------------------------------------------------------
@pytest.fixture
def linked(folder: Folder) -> Folder:
    """Three papers in the survey, one of them deep-read. All cite a famous paper, two a
    niche one."""
    folder.enter(record("k1", "Keep one", cites=50), grade=3)
    folder.enter(record("k2", "Keep two", cites=50), grade=5)
    read = {"grade": 4, "pass": 2}
    folder.enter(record("k3", "Keep read", cites=50), **read)
    folder.enter(
        record("c0", "Unconnected"),
        record("c1", "Niche", arxiv="2401.00001"),
        record("c2", "Famous", cites=100_000),
    )
    folder.cite(("k1", "c1"), ("k2", "c1"), ("k1", "k2"))
    folder.cite(("k1", "c2"), ("k2", "c2"), ("k3", "c2"))
    # These tie nothing to the survey: one is between candidates, two lead out.
    folder.cite(("c0", "c1"), ("k1", "gone"), ("gone", "k1"))
    return folder


def test_the_frontier_ranks_rare_ties_to_the_survey_above_many(linked: Folder) -> None:
    assert linked.listed("frontier") == ["c1", "c2", "c0"]


def test_the_frontier_has_what_was_read_and_only_lacks_a_grade(folder: Folder) -> None:
    folder.enter(record("a1", "A paper"), **{"pass": 2}, thread="A")
    marked = "[read in depth, no grade] A paper\n"
    assert f"\na1|2025|10|{marked}" in folder.run("show", "frontier").out
    assert f"### a1 · 2025 · - p2 A · {marked}" in folder.run("show", "a1").out


def test_every_view_can_be_narrowed(linked: Folder) -> None:
    assert linked.listed("frontier", "--top", 1) == ["c1"]
    assert linked.listed("frontier", "--title", "NICHE, famous") == ["c1", "c2"]
    assert linked.listed("frontier", "--not-title", "niche") == ["c2", "c0"]
    assert linked.listed("frontier", "--not-title", "niche, famous") == ["c0"]
    for view in VIEWS:
        whole = linked.listed(view)
        one, *others = whole or [""]
        assert linked.listed(view, "--top", 1) == whole[:1]
        title = linked.papers()[one]["title"] if one else "-"
        assert linked.listed(view, "--title", title) == whole[:1]
        assert linked.listed(view, "--not-title", title) == others


def test_how_often_a_paper_is_cited_does_not_lift_it(folder: Folder) -> None:
    for grade in (None, 4):
        folder.enter(
            record(f"a{grade}", "Same", year=2020, cites=9999),
            record(f"b{grade}", "Same", year=2021, cites=1),
            grade=grade,
        )
    assert folder.listed("frontier") == ["bNone", "aNone"]
    assert folder.listed("survey") == ["b4", "a4"]


def test_the_papers_left_out_are_ranked_and_searched_by_title(
    folder: Folder,
) -> None:
    folder.enter(record("k1", "Speculative and in"), grade=4)
    folder.enter(
        record("d1", "Vision paper", cites=99),
        record("d2", "Speculative decoding"),
        record("d3", "Speculative sampling"),
        grade=1,
    )
    folder.cite(("k1", "d3"))
    assert folder.listed("left-out") == ["d3", "d2", "d1"]
    assert folder.listed("left-out", "--top", 1) == ["d3"]
    flags = ("--title", "speculative", "--not-title", "sampling")
    assert folder.listed("left-out", *flags) == ["d2"]


def test_a_row_has_the_start_of_a_title_and_an_id_gives_all_of_it(
    folder: Folder,
) -> None:
    folder.enter(record("0123456789abcdef", "x" * 200))
    row = f"\n01234567|2025|10|{'x' * 110}\n"
    assert row in folder.run("show", "frontier").out
    assert f" · {'x' * 200}\n" in folder.run("show", "01234567").out


@pytest.mark.parametrize(
    ("facts", "shown"),
    [
        ({"abstract": "word\n" * 400 + "end"}, f"\n{'word ' * 400}end\n"),
        ({"tldr": {"text": "In short."}}, "\nAbstract of A paper.\n"),
        ({"abstract": None, "tldr": {"text": "In short."}}, "\nIn short.\n"),
        ({"abstract": None, "tldr": None}, " · [no abstract] A paper\n\n"),
        ({"year": None}, "### c1 · ? · - p0 · A paper\n"),
    ],
)
def test_a_paper_is_shown_with_the_best_there_is(
    folder: Folder, facts: Record, shown: str
) -> None:
    folder.enter({**record("c1", "A paper"), **facts})
    assert shown in folder.run("show", "c1").out


def test_the_hubs_are_what_the_survey_builds_on(linked: Folder) -> None:
    # A paper that cites all in the survey builds on them, not they on it.
    linked.enter(record("n1", "New and uncited", cites=0))
    linked.cite(("n1", "k1"), ("n1", "k2"), ("n1", "k3"), ("k2", "c0"))
    _ = linked.judge("c1 2")
    out = linked.run("show", "hubs").out
    assert (
        out
        == """\
# hubs (4, 4 shown): what the survey builds on, whatever its grade, by how many papers \
in the survey cite them
# id|cites here|date|cites|grade, pass, thread|title
c2|3|2025|100000|- p0|Famous
c1|2|2025|10|2 p1|Niche
c0|1|2025|10|- p0|Unconnected
k2|1|2025|50|5 p1|Keep two
"""
    )


@pytest.mark.parametrize("view", ["frontier", "left-out", "hubs"])
def test_only_the_survey_can_be_listed_in_several_orders(
    linked: Folder, view: str
) -> None:
    done = linked.run("show", view, "--by", "recent", code=2)
    assert f"{view} has an order of its own" in done.err


# -- the order of what waits to be judged ---------------------------------------------
LOOPS = "Repetition loops in text generation"
VISION = "Image segmentation in radiology"
OTHER = "Crop yields under drought"


def unjudged(folder: Folder, **titles: str) -> None:
    """Candidates by id, each with its title and no abstract."""
    for pid, title in titles.items():
        folder.enter({**record(pid, title), "abstract": None})


def test_the_frontier_learns_from_what_was_graded(folder: Folder) -> None:
    folder.enter(record("k1", "How repetition loops arise"), grade=3)
    folder.enter(record("d1", "Radiology and its image data"), grade=2)
    unjudged(folder, vision=VISION, other=OTHER, loops=LOOPS)
    assert folder.listed("frontier") == ["loops", "other", "vision"]
    _ = folder.judge("k1 2", "d1 3")
    assert folder.listed("frontier") == ["vision", "other", "loops"]


def test_an_abstract_counts_or_else_its_short_form(folder: Folder) -> None:
    folder.enter(record("k1", LOOPS), grade=5)
    untold = {**record("a1", "Untitled"), "abstract": None}
    folder.enter(untold, {**untold, "paperId": "b1", "tldr": {"text": LOOPS}})
    folder.enter({**untold, "paperId": "c1", "abstract": f"{LOOPS} and {LOOPS}"})
    assert folder.listed("frontier")[-1] == "a1"


def test_a_paper_nobody_read_teaches_nothing(folder: Folder) -> None:
    folder.enter(record("k1", LOOPS), grade=5)
    unjudged(folder, vision=VISION, other=OTHER)
    before = folder.run("show", "frontier").out
    folder.enter(record("s1", VISION), grade=1, **{"pass": 0})
    assert folder.run("show", "frontier").out == before
    folder.enter(record("r1", VISION), grade=1)
    assert folder.listed("frontier") == ["other", "vision"]


@pytest.mark.parametrize(
    "asked",
    [
        {"question": "Why do models fall into repetition?"},
        {"target": "a detector of loops"},
        {"criteria": ["about repetition", "has code"]},
        {"seed_queries": ["repetition loops"]},
    ],
)
def test_before_the_first_grade_the_frontier_goes_by_what_was_asked(
    folder: Folder, asked: Record
) -> None:
    unjudged(folder, vision=VISION, loops=LOOPS, other=OTHER)
    folder.set_meta(question="")
    folder.set_meta(**asked)
    assert folder.listed("frontier")[0] == "loops"


def test_the_scope_does_not_count_as_it_names_what_is_out_too(folder: Folder) -> None:
    unjudged(folder, vision=VISION, loops=LOOPS, other=OTHER)
    folder.set_meta(question="Repetition loops", scope=f"Out: {VISION}")
    assert folder.listed("frontier") == ["loops", "other", "vision"]


def test_a_named_paper_is_an_example_until_it_has_a_grade(folder: Folder) -> None:
    unjudged(folder, m1="Loops of repetition", vision=VISION, loops=LOOPS)
    folder.set_meta(must_include={"2606.13705": "m1", "x": "m1", "2601.22484": None})
    assert folder.listed("frontier") == ["m1", "loops", "vision"]
    _ = folder.judge("m1 1")
    assert folder.listed("frontier") == ["vision", "loops"]


def test_the_papers_left_out_come_in_the_order_of_the_frontier(folder: Folder) -> None:
    folder.enter(record("k1", "How repetition loops arise"), grade=3)
    unjudged(folder, vision=VISION, other=OTHER, loops=LOOPS)
    _ = folder.judge("vision 2", "other 2", "loops 1")
    folder.enter(record("unread", LOOPS), grade=1, **{"pass": 0})
    # Whatever the grade is, and first the one that nobody has judged by its title.
    assert folder.listed("left-out", "--top", 2) == ["unread", "loops"]


def test_ties_and_words_count_alike(folder: Folder) -> None:
    keep = (record("k1", "How repetition loops arise"), record("k2", LOOPS))
    folder.enter(*keep, grade=4)
    folder.enter(record("d1", VISION), grade=1)
    # The one with the closest ties reads worst, and the one that reads best has none.
    unjudged(folder, y_tied=VISION, z_loops=f"{LOOPS} models")
    middle = {"a": "Bridges", "b": "Rivers", "c": "Clouds", "d": "Stones"}
    unjudged(folder, **middle)
    folder.cite(("y_tied", "k1"), ("y_tied", "k2"), *((pid, "k1") for pid in middle))
    listed = folder.listed("frontier")
    assert set(listed[:2]) == {"y_tied", "z_loops"}
    assert set(listed[2:]) == set(middle)


# -- importance ----------------------------------------------------------------------
@pytest.fixture
def ranked(folder: Folder) -> Folder:
    """Three papers of one grade, each first in one of the orders, and one of a higher
    grade, which would be last in all of them but for its grade."""
    folder.enter(record("e5", "Alone, old", year=1999), grade=5)
    folder.enter(record("a4", "Closest ties", year=2020, cites=3), grade=4)
    folder.enter(record("b4", "Most built on", year=2019, cites=90_000), grade=4)
    folder.enter(record("c4", "Newest", year=2026), grade=4)
    folder.enter(record("d3", "Cites them", year=2020), grade=3)
    folder.enter(record("f3", "Cites one", year=2020), grade=3)
    folder.cite(("d3", "a4"), ("d3", "b4"), ("f3", "b4"))
    return folder


@pytest.mark.parametrize(
    ("order", "of_grade_4"),
    [
        ((), ["a4", "b4", "c4"]),
        (("--by", "links"), ["a4", "b4", "c4"]),
        (("--by", "foundations"), ["b4", "a4", "c4"]),
    ],
)
def test_the_grade_decides_and_then_the_order_asked_for(
    ranked: Folder, order: tuple[str, ...], of_grade_4: list[str]
) -> None:
    assert ranked.listed("survey", *order) == ["e5", *of_grade_4, "d3", "f3"]
    assert ranked.listed("survey", *order, "--min-grade", 4) == ["e5", *of_grade_4]


def test_the_newest_come_first_whatever_their_grade(ranked: Folder) -> None:
    ranked.enter(record("g3", "Newest of all", year=2027), grade=3)
    newest = ["g3", "c4", "a4", "d3", "f3", "b4", "e5"]
    assert ranked.listed("survey", "--by", "recent") == newest
    assert ranked.listed("survey", "--by", "recent", "--min-grade", 4) == [
        *("c4", "a4", "b4", "e5")
    ]


def test_a_list_shows_what_its_order_goes_by(ranked: Folder) -> None:
    out = ranked.run("show", "survey", "--by", "foundations").out
    assert ", by grade, then most cited by the survey\n" in out
    assert "b4|2|2019|90000|4 p1|Most built on\n" in out
    out = ranked.run("show", "survey", "--by", "recent").out
    assert ", by date, the latest first\n" in out
    assert "c4|2026|10|4 p1|Newest\n" in out


def test_what_an_order_leaves_equal_goes_by_links(folder: Folder) -> None:
    folder.enter(*(record(pid, "Alike") for pid in ("a4", "b4", "c4")), grade=4)
    folder.cite(("b4", "d1"), ("c4", "b4"))
    for order in ("recent", "links"):
        assert folder.listed("survey", "--by", order) == ["b4", "c4", "a4"]


def test_what_to_read_next_is_what_nobody_has_read_in_depth(linked: Folder) -> None:
    assert linked.listed("survey") == ["k2", "k3", "k1"]
    assert linked.listed("survey", "--to-read") == ["k2", "k1"]


# -- recording grades ----------------------------------------------------------------
def test_triage_changes_what_it_is_given(frontier: Folder) -> None:
    _ = frontier.judge("aaaa1111 5 A")
    _ = frontier.judge("aaaa1111 3")
    _ = frontier.judge("aaaa1111 - B")
    paper = frontier.papers()["aaaa1111"]
    assert (paper["grade"], paper["thread"], paper["pass"]) == (3, "B", 1)
    _ = frontier.judge("aaaa2222 - A")  # on a thread, and still to be judged
    assert "aaaa2222" in frontier.listed("frontier")


# What a paper and meta.json may hold beside what triage sets, "extra" being a key
# that the program does not know.
KEPT = {
    "traced_back": True,
    "traced_fwd": True,
    "hub_skipped": 9000,
    "extra": ["kept"],
}
# What a grade changes of one that a list had at its top.
GRADED = {"grade": 5, "graded_for": 0, "pass": 1, "drawn": 1, "drawn_for": 0}


@pytest.mark.parametrize(
    ("command", "stdin", "changed"),
    [
        (("triage",), "aaaa1111 5 -\n", GRADED),
        (("triage",), "aaaa1 5 A\n", {**GRADED, "thread": "A"}),
        (
            ("set-aside", "--reviewed"),
            "",
            {"grade": 1, "graded_for": 0, "pass": 1},
        ),
        (
            ("merge", "aaaa1111", "cccc"),
            "",
            {"aliases": ["cccc4444"], "graded_for": 0},
        ),
    ],
)
def test_a_save_changes_nothing_else(
    folder: Folder, command: tuple[object, ...], stdin: str, changed: dict[str, object]
) -> None:
    accented = {"authors": [{"name": "Zoë Ångström"}]}
    paper = {**record("aaaa1111", "The candidaté 1", arxiv="2401.1"), **accented}
    folder.enter(paper, **KEPT)
    other = record("bbbb2222", "The candidate 2", arxiv="2401.2")
    folder.enter(other, **KEPT, **{"pass": 1})  # someone saw it, so no rule takes it
    folder.enter(record("cccc4444", "The candidate 2 again"), **KEPT)
    folder.set_meta(target="Qwen", traces=[{"round": 1, "sources": 1}], extra="kept")
    papers, meta = folder.papers(), folder.meta()
    _ = folder.run("show", "frontier")
    _ = folder.run(*command, stdin=stdin)
    _ = folder.judge("aaaa1111 -")  # reads what the first one wrote
    assert "Zoë Ångström" in folder.files()["papers.jsonl"]  # not as an escape
    assert folder.papers()["aaaa1111"] == {**papers["aaaa1111"], **changed}
    assert folder.papers()["bbbb2222"] == papers["bbbb2222"]
    after = {k: v for k, v in folder.meta().items() if k != "auto_rules"}
    assert after == meta


def test_triage_takes_short_ids_and_comments(frontier: Folder) -> None:
    lines = "# a comment\n\naaaa1 5 A\nbbbb 2  # another\n"
    done = frontier.run("triage", stdin=lines)
    assert (
        done.out
        == f"""recorded 2 paper(s): 1 of grade 5, 1 of grade 2
search: not known yet: 1 paper(s) wait to be judged
next: survey.py show {frontier.dir} frontier  # lists them
"""
    )
    paper = frontier.papers()["aaaa1111"]
    assert (paper["grade"], paper["thread"]) == (5, "A")
    assert frontier.papers()["bbbb3333"]["grade"] == 2
    assert passes(frontier) == {"aaaa1111": 1, "aaaa2222": 0, "bbbb3333": 1}


def test_triage_of_a_read_paper_leaves_its_pass_and_thread(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, thread="A", **{"pass": 3})
    _ = folder.judge("k1 5")
    paper = folder.papers()["k1"]
    assert (paper["grade"], paper["thread"], paper["pass"]) == (5, "A", 3)


def test_lines_about_one_paper_count_one_after_the_other(frontier: Folder) -> None:
    done = frontier.run("triage", stdin="aaaa1 5 A\naaaa1 3\naaaa1 -\n")
    tally = "1 of grade 5, 1 of grade 3, 1 with the grade as it was\n"
    assert f"recorded 3 paper(s): {tally}" in done.out
    paper = frontier.papers()["aaaa1111"]
    assert (paper["grade"], paper["thread"]) == (3, "A")


def test_the_file_has_papers_by_grade_then_citations(folder: Folder) -> None:
    folder.enter(record("a", "Untriaged"), record("b", "Famous", cites=99))
    folder.enter(record("c", "Of little use"), grade=2)
    _ = folder.judge("a - A")
    assert list(folder.papers()) == ["c", "b", "a"]


def test_the_rest_of_a_list_takes_one_line(folder: Folder) -> None:
    folder.enter(*(record(f"p{n}", f"Paper {n}") for n in range(9)))
    shown = folder.listed("frontier", "--top", 6)
    rest = name_of_rest(folder.run("show", "frontier", "--top", 6).out)
    # Someone else grades one of them meanwhile.
    _ = folder.judge(f"{shown[1]} 3")
    _ = folder.run("init", "--thread", "A:Alpha")
    out = folder.judge(f"{rest} 1", f"{shown[0]} 5 A", f"{shown[2]} 2").out
    assert "recorded 5 paper(s): 1 of grade 5, 1 of grade 2, 3 of grade 1" in out
    given = grades(folder)
    assert [given[pid] for pid in shown] == [5, 3, 2, 1, 1, 1]
    # Nobody has seen the others.
    others = given.keys() - set(shown)
    assert {given[pid] for pid in others} == {None}


def test_the_rest_of_a_list_stays_that_when_others_are_shown(folder: Folder) -> None:
    folder.enter(*(record(f"p{n}", f"Paper {n}") for n in range(9)))
    shown = folder.listed("frontier", "--top", 6)
    rest = name_of_rest(folder.run("show", "frontier", "--top", 6).out)
    _ = folder.run("show", "frontier")
    _ = folder.judge(f"{rest} 2")
    assert {pid for pid, grade in grades(folder).items() if grade} == set(shown)


@pytest.mark.parametrize("name", ["rest-", "rest-0000", "rest-/../../meta.json"])
def test_a_name_that_no_list_had_is_refused(folder: Folder, name: str) -> None:
    folder.enter(record("a1", "Paper"))
    _ = folder.run("show", "frontier")
    done = folder.judge(f"{name} 1", code=1)
    assert f"no list ended with {name!r}: list again" in done.err
    assert grades(folder) == {"a1": None}


def test_a_full_id_is_no_prefix(folder: Folder) -> None:
    folder.enter(record("aa", "One paper"), record("aaa", "Another paper"))
    _ = folder.run("triage", stdin="aa 5\n")
    assert grades(folder) == {"aa": 5, "aaa": None}


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("aaaa 3", "line 2: 2 papers have an id that starts with 'aaaa': give"),
        ("zzzz 3", "line 2: no paper of the survey has the id 'zzzz'"),
        ("bbbb 9", "line 2: the grade must be 1-5 or -, got '9'"),
        ("zzzz 9", "has the id 'zzzz'; the grade must be 1-5"),
        ("bbbb 12", "line 2: the grade must be 1-5"),
        ("bbbb", "line 2: want 'ID GRADE [THREAD]', got 'bbbb'"),
        ("bbbb 5 A B", "line 2: want 'ID GRADE [THREAD]'"),
        ("bbbb 5 Z", "line 2: no thread 'Z': the survey has A, B, so"),
    ],
)
def test_triage_records_nothing_when_a_line_is_wrong(
    frontier: Folder, line: str, problem: str
) -> None:
    before = frontier.files()
    done = frontier.run("triage", stdin=f"aaaa1 5\n{line}\n", code=1)
    assert problem in done.err
    assert "nothing recorded" in done.err
    assert frontier.files() == before


def kept_lines(refusal: str) -> str:
    """What stands for the lines without a mistake, as the refusal says."""
    found = re.search(r"takes the line '(lines-\w+)' for the", refusal)
    assert found
    return found[1]


def test_a_mistake_costs_no_more_than_its_own_line(long: Folder) -> None:
    rest = name_of_rest(long.run("show", "frontier").out)
    done = long.judge("c010 4", "c0200 4", "c030 - ", f"{rest} 1", code=1)
    kept = kept_lines(done.err)
    why = f"takes the line '{kept}' for the 3 without a mistake, and the 1 above once"
    assert done.err.endswith(f" triage {long.dir}  # {why} mended\n")
    assert set(grades(long).values()) == {4, None}  # of the one that was there before
    # It is as if the whole had come at once, in another mistake too.
    again = long.judge(kept, "c020 9", code=1)
    out = long.judge("c020 4", kept_lines(again.err)).out
    assert "recorded 50 paper(s): 2 of grade 4, 47 of grade 1, 1 " in out
    assert grades(long)["c030"] is None
    assert read_in_a_row(long) == 9  # from c021 to c029, as c030 was passed over


def test_kept_lines_do_not_go_without_the_ones_that_were_to_mend(long: Folder) -> None:
    rest = name_of_rest(long.run("show", "frontier").out)
    kept = kept_lines(long.judge("c0200 3", "c021 8", f"{rest} 1", code=1).err)
    before = grades(long)
    for lines in ((kept,), (kept, "c020 3")):
        done = long.judge(*lines, code=1)
        assert f"{kept} came with 2 wrong line(s): send these too, mended\n" in done.err
    # A mended line stands for one that was wrong, not for one of each batch.
    other = kept_lines(long.judge("c022 2", "c0233 4", code=1).err)
    done = long.judge(kept, other, "c020 3", "c021 3", code=1)
    assert " came with 3 wrong line(s): send these too, mended\n" in done.err
    for line in (f"{kept} 1", f"{kept}\t1"):
        assert "so give the name alone" in long.judge(line, code=1).err
    done = long.judge("lines-0000", code=1)
    assert "no lines were kept as 'lines-0000': send them all" in done.err
    assert grades(long) == before


def test_a_thread_that_is_missing_can_be_defined(frontier: Folder) -> None:
    lines = ("aaaa1 5 Z", "aaaa2 9 Z", "bbbb 3 Y")
    done = frontier.judge(*lines, code=1)
    assert (
        "got '9'; no thread 'Z': the survey has A, B, so define it first\n" in done.err
    )
    place = str(frontier.dir)
    steps = [["init", place, "--thread", f"{tid}:NAME"] for tid in "ZY"]
    assert commands_in(done.err) == steps
    for command, _, *flags in steps:
        _ = frontier.run(command, *flags)
    _ = frontier.judge("aaaa1 5 Z", "bbbb 3 Y")


def test_every_wrong_line_is_named_and_so_is_an_empty_input(frontier: Folder) -> None:
    done = frontier.judge("aaaa 9 Z", "zzzz 1", code=1)
    assert (
        done.err
        == f"""\
line 1: 2 papers have an id that starts with 'aaaa': give more; the grade must be 1-5 \
or -, got '9'; no thread 'Z': the survey has A, B, so define it first
line 2: no paper of the survey has the id 'zzzz'
nothing recorded
next: survey.py init {frontier.dir} --thread Z:NAME  # defines it
"""
    )
    done = frontier.judge("", "# only a comment", code=1)
    assert "write a 'ID GRADE [THREAD]' line per paper" in done.err


@pytest.mark.parametrize("line", ["bbbb 5 keep A", "bbbb 2 discard", "bbbb - maybe"])
def test_a_line_from_before_the_grades_is_told_the_new_form(
    frontier: Folder, line: str
) -> None:
    done = frontier.judge(line, code=1)
    assert "line 1: want 'ID GRADE [THREAD]' without '" in done.err
    assert f"3 and up is in the survey: got '{line}'\n" in done.err
    # Not that a thread of that name is missing.
    assert commands_in(done.err) == []


def test_a_thread_may_have_the_name_of_an_old_decision(frontier: Folder) -> None:
    _ = frontier.run("init", "--thread", "keep:Keeping up")
    _ = frontier.judge("bbbb 5 keep")
    assert frontier.papers()["bbbb3333"]["thread"] == "keep"


# -- leaving the rest unread ---------------------------------------------------------
@pytest.fixture
def long(folder: Folder) -> Folder:
    """A paper in the survey and 100 candidates, each newer than the next, that nothing
    else tells apart. So they are listed from c000 on. With one paper found it takes 96
    of them in a row."""
    folder.enter(KEEP, grade=4)
    for n in range(100):
        candidate = {**record(f"c{n:03}", "Crop yields", year=2020 - n)}
        folder.enter({**candidate, "abstract": None})
    return folder


def grade(folder: Folder, *numbers: int, to: int = 2) -> Result:
    """Judge these candidates, once a list had them."""
    _ = folder.run("show", "frontier", "--top", 100)
    return folder.judge(*(f"c{n:03} {to}" for n in numbers))


def to_leave_the_rest(folder: Folder) -> list[list[str]]:
    """The commands named once enough was read: a look at the rest by words first."""
    look = ["show", str(folder.dir), "frontier", "--title", "WORDS"]
    return [look, ["set-aside", str(folder.dir)]]


def test_the_rest_goes_unread_once_enough_in_a_row_held_nothing(long: Folder) -> None:
    out = grade(long, *range(95)).out
    row = "95 titles in a row from the top are below grade 4, and it takes 96 to leave"
    assert f"5 paper(s) wait to be judged; {row} the rest unread\n" in out
    assert commands_in(out) == [["show", str(long.dir), "frontier"]]
    before = long.files()
    done = long.run("set-aside", code=1)
    assert f"nothing set aside: read on, as {row}" in done.err
    assert long.files() == before

    assert commands_in(grade(long, 95).out) == to_leave_the_rest(long)
    why = "after 96 in a row without one of grade 4 and up, from the top of the list; "
    why += "so very likely the survey has at least 4 in 5 of all such papers that the "
    done = long.run("set-aside")
    assert "set aside 4 paper(s)\nnobody read them, even by title. " in done.out
    assert (
        f"They were left {why}search had brought in\nsearch: not saturated" in done.out
    )
    out = long.run("status", "--provenance").out
    assert "never read, even by title: 4 of 101 papers, set aside by a rule\n" in out
    assert "- **Never read, even by title:** 4 of 101 papers, set aside by a" in out
    assert re.search(
        r"Set aside unread \(\d{4}-\d\d-\d\d\):\*\* 4 papers at the time, after 96", out
    )
    assert "|1 p0|" in long.run("show", "left-out", "--top", 101).out
    assert long.listed("frontier") == []


def read_in_a_row(folder: Folder) -> int:
    """As the refusal to set the rest aside has it."""
    found = re.search(
        r"as (\d+) titles in a row from", folder.run("set-aside", code=1).err
    )
    return int(found[1]) if found else -1


def test_a_paper_worth_tracing_starts_the_row_again(long: Folder) -> None:
    _ = grade(long, *range(20))
    assert read_in_a_row(long) == 20
    # One batch holds papers from before and after it, in whatever order they are told.
    _ = long.judge("c022 2", "c023 1", "c021 4", "c020 2")
    assert read_in_a_row(long) == 2
    _ = grade(long, 23, to=5)  # on second thoughts
    assert read_in_a_row(long) == 0
    _ = grade(long, 23)
    assert read_in_a_row(long) == 2


def test_a_paper_that_is_only_cited_ends_no_row(long: Folder) -> None:
    long.enter(*(record(f"k{n}", f"Kept {n}") for n in range(20)), grade=4)
    _ = grade(long, *range(30))
    _ = grade(long, 30, to=3)
    assert commands_in(grade(long, *range(31, 50)).out) == to_leave_the_rest(long)


def test_with_few_to_trace_the_row_without_any_of_the_survey_is_enough(
    long: Folder,
) -> None:
    long.enter(*(record(f"k{n}", f"Kept {n}") for n in range(20)), grade=3)
    _ = grade(long, 0, to=3)
    out = grade(long, *range(1, 20)).out
    row = "19 titles in a row from the top are below grade 3, and it takes 50 to"
    assert row in out
    assert commands_in(grade(long, *range(20, 51)).out) == to_leave_the_rest(long)
    assert (
        "after 50 in a row without one of grade 3 and up" in long.run("set-aside").out
    )


def test_a_find_from_elsewhere_does_not_end_the_row(long: Folder) -> None:
    _ = grade(long, *range(65))
    # Judged out of turn.
    out = long.judge("c090 1", "c091 4", "c092 2").out
    assert "65 titles in a row from the top are below grade 4, and it takes 93" in out


@pytest.mark.parametrize(
    ("flags", "row"),
    [(["--title", "wheat"], 65), (["--not-title", "rice"], 65), ([], 0)],
)
def test_what_a_part_of_the_list_showed_was_not_read_from_the_top(
    folder: Folder, flags: list[str], row: int
) -> None:
    """Even when it is the next one there."""
    folder.enter(KEEP, grade=4)
    folder.enter(*(record(f"r{n:03}", "Rice", year=2020 - n) for n in range(65)))
    folder.enter(*(record(f"w{n:03}", "Wheat", year=1950 - n) for n in range(35)))
    folder.enter(record("rye", "Rye and rice", year=1900))
    _ = folder.judge(*(f"{pid} 2" for pid in folder.listed("frontier", "--top", 65)))
    assert read_in_a_row(folder) == 65
    found = folder.run("show", "frontier", "--top", 1, *flags).out
    assert "\nw000|" in found
    _ = folder.judge(f"{name_of_rest(found)} 4")
    assert grades(folder)["w000"] == 4
    assert read_in_a_row(folder) == row


def test_only_papers_from_the_top_count_as_read_in_a_row(long: Folder) -> None:
    _ = grade(long, *range(60, 80))  # sixty are passed over
    assert read_in_a_row(long) == 0
    _ = grade(long, *range(10), *range(12, 40))  # two are passed over
    assert read_in_a_row(long) == 10
    _ = grade(long, *range(40, 60))  # and still are
    assert read_in_a_row(long) == 10
    _ = grade(long, 0, 2)  # they have a grade, so they are not read again
    _ = long.judge("c010 - A")
    assert read_in_a_row(long) == 10
    _ = grade(long, 10, 11)
    assert read_in_a_row(long) == 12


def test_a_paper_that_is_never_set_aside_may_be_passed_over(long: Folder) -> None:
    long.set_meta(must_include={"2606.13705": "c005"})
    _ = grade(long, *range(5), *range(6, 10))
    assert read_in_a_row(long) == 9


@pytest.mark.parametrize(("read", "code"), [(range(50), 0), (range(50, 100), 1)])
def test_only_the_worse_half_of_a_list_can_be_set_aside(
    long: Folder, read: range, code: int
) -> None:
    # With 21 found 50 in a row are enough, and that is half of the list.
    long.enter(*(record(f"k{n}", f"Kept {n}") for n in range(20)), grade=4)
    _ = grade(long, *read)
    assert ("set aside 50" in long.run("set-aside", code=code).out) == (code == 0)


def test_new_papers_start_the_row_again(long: Folder) -> None:
    _ = grade(long, *range(20))
    hits = [record("c000", "Crop yields")]
    long.outside.hits["crops"] = hits
    _ = long.run("seed", "--query", "crops")
    assert read_in_a_row(long) == 20
    hits.append(record("n1", "A new one"))
    long.outside.hits["other crops"] = hits
    _ = long.run("seed", "--query", "other crops")
    assert read_in_a_row(long) == 0
    # They say of the old ones what they said before, once the new one is judged.
    _ = long.judge("n1 4")
    assert read_in_a_row(long) == 20


@pytest.mark.parametrize("came_after", [1, 10])
def test_a_better_record_of_what_waits_is_no_new_paper(
    long: Folder, came_after: int
) -> None:
    title = "Crop yields, crop yields, crop yields"
    waits = {**record("w1", title, 1900), "abstract": None}
    better = {**record("w2", title, 1900, arxiv="2401.00009"), "abstract": None}
    long.outside.hits = {"late": [waits], "better": [better]}
    _ = grade(long, *range(came_after))
    _ = long.run("seed", "--query", "late")
    _ = grade(long, *range(came_after, 20))
    assert read_in_a_row(long) == 20 - came_after
    _ = long.run("seed", "--query", "better")
    assert long.papers()["w2"]["aliases"] == ["w1"]
    assert read_in_a_row(long) == 20 - came_after


@pytest.mark.parametrize("merged", [("c004", "x1"), ("x1", "c004")])
def test_a_merge_leaves_the_row_as_it_is(long: Folder, merged: tuple[str, str]) -> None:
    long.enter(record("x1", "Another record"), grade=1)
    _ = grade(long, *range(20))
    _ = long.run("merge", *merged)
    assert read_in_a_row(long) == 20


@pytest.mark.parametrize("is_new_kept", [True, False])
@pytest.mark.parametrize(("to", "row"), [(4, 9), (2, 20)])
def test_a_merge_with_a_record_that_came_later_leaves_the_row_as_it_is(
    long: Folder, to: int, row: int, *, is_new_kept: bool
) -> None:
    _ = grade(long, *range(10))
    _ = grade(long, 10, to=to)
    _ = grade(long, *range(11, 20))
    long.outside.hits["q"] = [record("x1", "Another record")]
    _ = long.run("seed", "--query", "q")
    _ = long.run("merge", *["x1", "c010"][:: 1 if is_new_kept else -1])
    assert read_in_a_row(long) == row


@pytest.mark.parametrize("other", ["x0", "c050"])
def test_a_paper_that_came_late_stays_so_after_a_merge(
    long: Folder, other: str
) -> None:
    """With a record from other years, which was never on the list, and with one that
    was on it from the start."""
    _ = long.run("init", "--years", "1900-2020")
    long.enter(record("x0", "Another record", 2025))
    _ = grade(long, *range(20))
    late = record("x1", "Crop yield", 1910)
    long.outside.hits["q"] = [late]
    _ = long.run("seed", "--query", "q")
    assert read_in_a_row(long) == 0
    _ = long.run("merge", "x1", other)
    assert read_in_a_row(long) == 0


@pytest.mark.parametrize("merged", [("c004", "c010"), ("c010", "c004")])
def test_two_records_that_were_read_count_where_the_last_one_was(
    long: Folder, merged: tuple[str, str]
) -> None:
    _ = grade(long, *range(4), *range(5, 10))
    _ = grade(long, 4, to=4)
    _ = grade(long, *range(10, 20))
    _ = long.run("merge", *merged)
    assert read_in_a_row(long) == 9


@pytest.mark.parametrize(
    ("change", "row"),
    [
        (("--question", "Something else"), 0),
        (("--scope", "In: more"), 0),
        (("--target", "Another system"), 0),
        (("--criterion", "Has code"), 0),
        (("--thread", "A:Yields"), 20),
        (("--field", "size=How large it is"), 20),
    ],
)
def test_what_the_papers_are_judged_against_starts_the_row_again(
    long: Folder, change: tuple[str, str], row: int
) -> None:
    _ = grade(long, *range(20))
    _ = long.run("init", *change)
    assert read_in_a_row(long) == row


def test_papers_that_come_in_meanwhile_are_not_set_aside(long: Folder) -> None:
    _ = grade(long, *range(96))
    survey = Survey.open(long.dir, World())
    assert stretch(survey).is_enough
    long.outside.hits["new"] = [record("n1", "A new one")]
    _ = long.run("seed", "--query", "new")
    with pytest.raises(SurveyError, match="nothing set aside: read on"):
        _ = set_aside(survey)
    assert grades(long)["n1"] is None


def test_the_count_is_over_when_nothing_is_left_to_set_aside(long: Folder) -> None:
    long.set_meta(must_include={"2606.13705": "c099"})
    _ = grade(long, *range(95))
    out = long.run("set-aside").out
    assert "set aside 4 paper(s)" in out
    assert "search: not known yet: 1 paper(s) wait to be judged\n" in out


def test_a_short_list_is_read_to_its_end(frontier: Folder) -> None:
    frontier.enter(KEEP, grade=4)
    out = frontier.judge("aaaa1 2", "aaaa2 1").out
    assert "not known yet: 1 paper(s) wait to be judged\n" in out
    done = frontier.run("set-aside", code=1)
    assert "are below grade 4, and none of the rest may go unread" in done.err


def test_the_human_may_leave_the_rest_early_and_the_coverage_says_so(
    long: Folder,
) -> None:
    _ = grade(long, *range(20))
    assert "set aside 80 paper(s)\n" in long.run("set-aside", "--early").out
    why = "before the stop rule allowed it: it asks for 96 in a row without one of "
    why += "grade 4 and up, and there were 20"
    assert f"80 papers at the time, {why}.\n" in long.run("status", "--provenance").out
    done = long.run("set-aside", "--early", "--reviewed", code=2)
    assert "not allowed with" in done.err


def test_a_row_from_before_is_told_by_the_grade_that_ended_it(long: Folder) -> None:
    """Which was that of a paper in the survey."""
    row = {"read_in_a_row": 96, "enough_in_a_row": 96}
    left = {"date": "2026-01-02", "count": 4, "reviewed": False, **row}
    long.set_meta(auto_rules=[left])
    out = long.run("status", "--provenance").out
    assert "4 papers at the time, after 96 in a row without one of grade 3 and" in out


def test_a_list_left_before_its_first_paper_was_read_is_told_as_one(
    long: Folder,
) -> None:
    out = long.run("set-aside", "--early").out
    assert "They were left before the stop rule allowed it: it asks for " in out
    assert "in a row without one of grade 4 and up, and there were none\n" in out


@pytest.mark.parametrize("line", ["aaaa1111 1", "aaaa1111 4 A"])
def test_a_paper_set_aside_unread_is_read_once_someone_grades_it(
    frontier: Folder, line: str
) -> None:
    _ = frontier.run("set-aside", "--early")
    _ = frontier.judge("aaaa1111 - A")  # says nothing of having read it
    assert "never read, even by title: 3 of 3" in frontier.run("status").out
    _ = frontier.judge(line)
    assert "never read, even by title: 2 of 3" in frontier.run("status").out


@pytest.mark.parametrize("how", ["--reviewed", "--early"])
def test_what_the_user_named_or_someone_read_is_not_set_aside(
    frontier: Folder, how: str
) -> None:
    frontier.enter(record("j1", "Judged, unread"), grade=4, **{"pass": 0})
    frontier.enter(record("r1", "Read, not judged"), **{"pass": 1})
    frontier.set_meta(must_include={"2606.13705": "bbbb3333"})
    done = frontier.run("set-aside", how)
    assert done.out.startswith("set aside 2 paper(s)\n")
    assert "search: not known yet: 2 paper(s) wait to be judged\n" in done.out
    others = {"j1": 4, "r1": None, "bbbb3333": None}
    assert grades(frontier) == {**others, "aaaa1111": 1, "aaaa2222": 1}
    # Nothing that is left may go, so no step leads there and none goes on record.
    assert commands_in(done.out) == [["show", str(frontier.dir), "frontier"]]
    assert "set aside 0 paper(s)\n" in frontier.run("set-aside").out
    assert len(frontier.meta()["auto_rules"]) == 1


def test_papers_whose_titles_were_read_do_not_count_as_unread(frontier: Folder) -> None:
    done = frontier.run("set-aside", "--reviewed")
    assert "set aside 3 paper(s)\nsearch:" in done.out
    stats = frontier.run("status", "--provenance").out
    assert "Set aside by title:** 3 papers" in stats
    assert "never read, even by title: 0 of 3" in stats
    assert "Set aside unread" not in stats


def test_a_rule_from_before_stays_on_record(frontier: Folder) -> None:
    few_ties = {"date": "2026-01-02", "max_conn": 1, "count": 7, "unless_title": "a|b"}
    frontier.set_meta(auto_rules=[few_ties])
    _ = frontier.run("set-aside", "--early")
    first, second = frontier.meta()["auto_rules"]
    assert (first, second["count"]) == (few_ties, 3)
    out = frontier.run("status", "--provenance").out
    assert (
        "- **Set aside unread (2026-01-02):** 7 papers at the time, with ≤1 ties" in out
    )
    assert " to the survey and titles not matching `a|b`.\n" in out


def test_a_hint_can_be_typed_as_it_is(tmp_path: Path, runner: Runner) -> None:
    there = Folder(tmp_path / "it's my survey", runner)
    _ = there.run("init")
    there.enter(KEEP)
    ((command, place, view),) = commands_in(there.run("status").out)
    assert (command, place, view) == ("show", str(there.dir), "frontier")


# -- duplicates ----------------------------------------------------------------------
@pytest.fixture
def doubled(folder: Folder) -> Folder:
    """A paper entered twice, as folders from before S2 records were matched have."""
    title = "Same Paper Under Two Ids For Testing"
    folder.enter(record("keep1", title, arxiv="2401.1"), grade=1)
    again = record("dup22", title.lower(), arxiv="2401.1")
    folder.enter(again, grade=5, thread="A", **{"pass": 2})
    folder.enter(record("other", "An unrelated third paper title"), grade=3)
    folder.cite(("other", "keep1"), ("other", "dup22"), ("dup22", "keep1"))
    return folder


def test_duplicates_are_reported(doubled: Folder) -> None:
    before = doubled.files()
    done = doubled.run("dupes")
    assert (
        done.out
        == f"""# 1 group(s) with one arXiv id, DOI, or title and author
arxiv:2401.1:
  keep1|2025|10|1 p1|Same Paper Under Two Ids For Testing
  dup22|2025|10|5 p2 A|same paper under two ids for testing
next: survey.py merge {doubled.dir}  # folds each of these groups into one
# 0 group(s) that may be one work by their titles: check each
"""
    )
    assert doubled.files() == before


def test_merging_duplicates_keeps_the_best_triage_and_the_edges(
    doubled: Folder,
) -> None:
    _ = doubled.run("merge")
    papers = doubled.papers()
    assert set(papers) == {"keep1", "other"}
    assert (papers["keep1"]["pass"], papers["keep1"]["grade"]) == (2, 5)
    assert papers["keep1"]["aliases"] == ["dup22"]
    edges = (doubled.dir / "edges.jsonl").read_text(encoding="utf-8")
    assert edges == '{"src": "other", "dst": "keep1", "rel": "cites"}\n'
    stats = doubled.run("status", "--provenance").out
    assert "Duplicates folded:** 1 S2 record(s)" in stats


@pytest.mark.parametrize(
    ("mine", "other", "kept"),
    [
        (3, 1, 3),
        (1, 3, 3),
        (None, 1, 1),
        (3, 4, 4),
    ],
)
def test_a_merge_keeps_the_higher_grade(
    folder: Folder, mine: int | None, other: int, kept: int
) -> None:
    folder.enter(record("a1", "One"), grade=mine)
    folder.enter(record("b2", "Two"), grade=other)
    _ = folder.run("merge", "a1", "b2")
    assert grades(folder) == {"a1": kept}


UNREAD: Record = {"grade": 1, "pass": 0}


@pytest.mark.parametrize(
    ("other", "unread"),
    [
        (UNREAD, 1),
        ({"grade": None, "pass": 0}, 1),
        ({"grade": 1}, 0),
        ({"grade": 4}, 0),
    ],
)
@pytest.mark.parametrize("into", ["a1", "b2"])
def test_a_merged_paper_is_unread_only_if_nobody_read_either(
    folder: Folder, other: Record, unread: int, into: str
) -> None:
    folder.enter(record("a1", "One"), **UNREAD)
    folder.enter(record("b2", "Two"), **other)
    _ = folder.run("merge", into, "a1", "b2")
    assert f"never read, even by title: {unread} of 1" in folder.run("status").out


@pytest.mark.parametrize("into", ["a1", "b2", "c3"])
def test_the_grade_of_a_rule_ends_when_a_merge_shows_that_someone_read_the_work(
    folder: Folder, into: str
) -> None:
    folder.enter(record("a1", "One"), record("b2", "Two"), **UNREAD)
    folder.enter(record("c3", "Three"), **{"pass": 1})  # and left without a grade
    _ = folder.run("merge", into, "a1", "b2", "c3")
    assert folder.listed("frontier") == [into]
    assert passes(folder) == {into: 1}


@pytest.mark.parametrize(("into", "gone"), [("weak1", "best2"), ("best2", "weak1")])
def test_a_merge_keeps_the_best_of_both_whichever_way_it_goes(
    folder: Folder, into: str, gone: str
) -> None:
    weak = {"grade": 3, "pass": 1, "traced_back": True}
    best = {"grade": 4, "pass": 2, "traced_fwd": True}
    folder.enter(record("weak1", "One"), **weak, aliases=["old1"])
    folder.enter(record("best2", "Two"), **best, aliases=["old2", "weak1"], thread="B")
    _ = folder.run("merge", into, into, gone)
    ((pid, paper),) = folder.papers().items()
    assert (pid, folder.papers()[pid]["pass"]) == (into, 2)
    assert (paper["grade"], paper["thread"]) == (4, "B")
    # S2 was asked for the citations of each record alone.
    mine = weak if into == "weak1" else best
    assert {name for name in paper if name.startswith("traced")} == {
        name for name in mine if name.startswith("traced")
    }
    assert sorted(paper["aliases"]) == sorted(["old1", "old2", gone])


def test_a_merge_keeps_the_thread_a_paper_has(folder: Folder) -> None:
    folder.enter(record("one", "One"), thread="A")
    folder.enter(record("two", "Two"), thread="B")
    _ = folder.run("merge", "one", "two")
    ((pid, paper),) = folder.papers().items()
    assert (pid, paper["thread"]) == ("one", "A")


SAME = "Same Paper Under Two Ids For Testing"
# What makes a record the one to go by, each time against more of what counts less.
RECORDS: list[tuple[Record, Record]] = [
    (
        {"referenceCount": 1, "citationCount": 1},
        {"referenceCount": 0, "externalIds": {"ArXiv": "2401.1"}, "citationCount": 99},
    ),
    (
        {"referenceCount": 1, "externalIds": {"ArXiv": "2401.1"}, "citationCount": 1},
        {"referenceCount": 60, "citationCount": 99},
    ),
    ({"citationCount": 11}, {"citationCount": 10}),
]


@pytest.mark.parametrize("ids", [("a1", "b2"), ("b2", "a1")])
@pytest.mark.parametrize(("better", "worse"), RECORDS)
def test_duplicates_fold_into_the_record_that_has_most(
    folder: Folder, better: Record, worse: Record, ids: tuple[str, str]
) -> None:
    good, poor = ids
    grade: Record = {"grade": 4, "pass": 2, "thread": "A"}
    for pid in sorted(ids):
        is_good = pid == good
        folder.enter(
            {**record(pid, SAME), **(better if is_good else worse)},
            **({} if is_good else grade),
        )
    _ = folder.run("merge")
    ((pid, paper),) = folder.papers().items()
    assert (pid, paper["aliases"]) == (good, [poor])
    assert {name: paper[name] for name in grade} == grade


def test_a_doi_or_a_long_title_and_its_year_mark_duplicates(folder: Folder) -> None:
    folder.enter({**record("d1", "One name"), "externalIds": {"DOI": "10.1/X"}})
    folder.enter({**record("d2", "Another"), "externalIds": {"DOI": "10.1/x"}})
    folder.enter(record("a1", "A preprint", arxiv="2401.1"))
    arxiv = {"DOI": "10.48550/arXiv.2401.1"}
    folder.enter({**record("a2", "The same, renamed"), "externalIds": arxiv})
    folder.enter(record("t1", "Sorting: a Survey of Everything"))
    folder.enter(record("t2", "Sorting, A Survey Of Everything"))
    folder.enter(record("t3", "Sorting, A Survey Of Everything", 2020, by="B B"))
    folder.enter(record("s1", "Mixture-of-Experts"), record("s2", "Mixture of Experts"))
    done = folder.run("dupes")
    certain, similar = done.out.split("next: ", 1)
    assert "# 3 group(s)" in certain
    found = set(re.findall(r"^  (\w\d)\|", certain, re.MULTILINE))
    assert found == {"a1", "a2", "d1", "d2", "t1", "t2"}
    # What is certain is not asked about again. One title of two authors is.
    assert "# 2 group(s)" in similar
    assert "arxiv" not in similar


def test_a_long_title_and_its_first_author_mark_a_work_whatever_the_year(
    folder: Folder, outside: Outside
) -> None:
    title = "Sorting: a Survey of Everything"
    folder.enter(record("talk", title, 2015), grade=4)
    nobody: Record = {**record("none", title, 2010), "authors": []}
    outside.hits["q"] = [
        record("article", title.upper(), 2017, by="A. Lovelace"),
        record("other", title, 2020, by="Grace Hopper"),
        *(nobody, {**nobody, "paperId": "nil", "year": 2011}),
    ]
    _ = folder.run("seed", "--query", "q")
    assert set(folder.papers()) == {"talk", "other", "none", "nil"}


@pytest.mark.parametrize(
    "other",
    [
        "The Journal of Sorting Sorting Out the Order of Everything",
        "Sorting Out the Order of Everything: Lessons of Ten Years",
    ],
)
@pytest.mark.parametrize(
    ("author", "reported"), [("A Lovelace", 1), ("", 1), ("Grace Hopper", 0)]
)
def test_a_title_inside_another_is_reported_unless_the_authors_differ(
    folder: Folder, other: str, author: str, reported: int
) -> None:
    folder.enter(record("p1", "Sorting out the order of everything", 2010))
    folder.enter({**record("p2", other, 2020), "authors": [{"name": author}]})
    out = folder.run("dupes").out
    assert f"# {reported} group(s) that may be one work" in out
    assert out.count("one title is in the other:\n") == reported


def test_one_title_under_other_authors_is_to_be_checked(folder: Folder) -> None:
    theirs = {**record("b2", SAME), "authors": [{"authorId": "9", "name": "B Bose"}]}
    folder.enter(record("a1", SAME), theirs)
    out = folder.run("dupes").out
    assert "# 0 group(s) with one arXiv id" in out
    assert "\ntitles 1.000 alike, but no author in common:\n" in out
    assert folder.run("merge").out.startswith("nothing to fold")


@pytest.mark.parametrize("order", [*itertools.permutations(range(3))])
def test_a_record_without_authors_makes_no_one_work_of_two(
    folder: Folder, order: tuple[int, ...]
) -> None:
    theirs = {**record("b2", SAME), "authors": [{"authorId": "9", "name": "B Bose"}]}
    nobody: Record = {**record("c3", SAME), "authors": []}
    known = [record("a1", SAME), theirs, nobody]
    outside = folder.outside
    outside.hits["q1"] = [known[i] for i in order]
    _ = folder.run("seed", "--query", "q1")
    assert set(folder.papers()) == {"a1", "b2", "c3"}
    out = folder.run("dupes").out
    assert "# 0 group(s) with one arXiv id" in out
    assert out.count("\ntitles 1.000 alike:\n") == 2
    assert folder.run("merge").out.startswith("nothing to fold")


@pytest.mark.parametrize("order", [*itertools.permutations(range(3))])
def test_two_records_that_share_authors_with_a_third_are_one_work(
    folder: Folder, order: tuple[int, ...]
) -> None:
    ada, bo = {"authorId": "1", "name": "A Ada"}, {"authorId": "2", "name": "B Bo"}
    teams = [[ada], [bo], [{"authorId": "3", "name": "C Coe"}, ada, bo]]
    known = [{**record(f"p{i}", SAME), "authors": team} for i, team in enumerate(teams)]
    folder.enter(*(known[i] for i in order))
    _ = folder.run("merge")
    assert len(folder.papers()) == 1


def test_groups_of_duplicates_that_overlap_become_one_paper(folder: Folder) -> None:
    both = {"ArXiv": "2401.1", "DOI": "10.1/x"}
    folder.enter(record("one", "One", arxiv="2401.1"), grade=4)
    folder.enter({**record("two", "Two"), "externalIds": both})
    folder.enter({**record("six", "Six"), "externalIds": {"DOI": "10.1/x"}})
    # `two` has the DOI that ties `six` to `one`.
    done = folder.run("merge")
    assert set(folder.papers()) == {"one"}
    assert "folded 2 into one (One)" in done.out
    assert commands_in(done.out) == []  # there is no note to look after


@pytest.mark.parametrize("ids", [*itertools.permutations(("a1", "b2", "c3"))])
def test_the_best_record_of_all_groups_that_overlap_is_kept(
    folder: Folder, ids: tuple[str, str, str]
) -> None:
    arxiv, doi = {"ArXiv": "2401.1"}, {"DOI": "10.1/x"}
    best, tie, second = ids
    folder.enter(
        {**record(best, "One"), "externalIds": arxiv, "referenceCount": 9},
        {**record(tie, "Two"), "externalIds": arxiv | doi, "referenceCount": 0},
        {**record(second, "Six"), "externalIds": doi, "referenceCount": 9},
    )
    _ = folder.run("merge")
    assert set(folder.papers()) == {best}


def test_a_record_finds_its_work_past_another_of_the_same_title(folder: Folder) -> None:
    ada, bose, coe = ({"authorId": n, "name": n} for n in ("A Ada", "B Bose", "C Coe"))
    folder.outside.hits["q1"] = [
        {**record("b2", SAME), "authors": [bose]},
        {**record("a1", SAME), "authors": [ada]},
        {**record("c3", SAME), "authors": [coe, ada]},
    ]
    _ = folder.run("seed", "--query", "q1")
    assert set(folder.papers()) == {"b2", "a1"}
    assert folder.papers()["a1"]["aliases"] == ["c3"]


def test_papers_can_be_merged_by_hand(doubled: Folder) -> None:
    _ = doubled.run("merge", "keep1", "dup2")
    paper = doubled.papers()["keep1"]
    assert (paper["grade"], paper["thread"]) == (5, "A")
    assert doubled.edges() == [("other", "keep1")]


def test_a_merge_of_several_papers_moves_the_edges_of_each(folder: Folder) -> None:
    one, two, three, other = (record(p, f"Paper {p}") for p in ("p1", "p2", "p3", "o"))
    folder.enter(one, two, three, other)
    folder.cite(("o", "p2"), ("p3", "o"))
    _ = folder.run("merge", "p1", "p2", "p3")
    assert set(folder.papers()) == {"p1", "o"}
    assert folder.edges() == [("o", "p1"), ("p1", "o")]


def test_a_merge_of_an_unknown_paper_changes_nothing(doubled: Folder) -> None:
    before = doubled.files()
    done = doubled.run("merge", "keep1", "zzzz", code=1)
    assert "no paper of the survey has the id 'zzzz'" in done.err
    assert doubled.files() == before


def test_groups_to_check_have_the_same_order_in_every_run(folder: Folder) -> None:
    title = "Sorting out the order of everything"
    same = [f"a{n}" for n in range(5)]
    longer = [f"b{n}" for n in range(5)]
    folder.enter(*(record(p, title, 2000 + n, by=p) for n, p in enumerate(same)))
    parts = ("by hand", "in trees and heaps", "with no memory", "at sea", "for ever")
    for pid, part in zip(longer, parts, strict=True):
        folder.enter(record(pid, f"{title} {part} and then all of the rest", by="a0"))
    commands = commands_in(folder.run("dupes").out)
    pairs = [sorted(ids) for command, _, *ids in commands if command == "merge"]
    assert pairs[:10] == [list(pair) for pair in combinations(same, 2)]
    assert [pair for pair in pairs if pair[0] == "a0"][4:] == [
        ["a0", pid] for pid in longer
    ]


def test_near_titles_in_adjacent_years_are_reported_and_never_merged(
    folder: Folder,
) -> None:
    title = (
        "Speculative Verification, Exploiting Information Gain {} Speculative Decoding"
    )
    folder.enter(
        record("aa", title.format("for"), 2026, cites=20),
        record("bb", title.format("to Refine"), 2025),
        record("cc", title.format("to Refine") + "!", 2021, by="B B"),
        record("dd", "A completely different paper about expert offloading", 2025),
    )
    out = folder.run("dupes").out
    assert "# 2 group(s) that may be one work" in out
    assert re.search(r"^titles 0\.\d{3} alike:\n  aa\|", out, re.MULTILINE)
    # Of one title the year does not matter.
    assert re.search(r"^titles 1\.000 alike:\n  bb\|.*\n  cc\|", out, re.MULTILINE)
    assert f"next: survey.py merge {folder.dir} aa bb  # if they are one work" in out
    assert "nothing to fold" in folder.run("merge").out
    assert len(folder.papers()) == 4
    undated = {**record("ee", title.format("for") + "?", by="E E"), "year": None}
    folder.enter(undated)
    # Any year may be the year of ee. The most alike come first.
    commands = commands_in(folder.run("dupes").out)
    pairs = [set(ids) for command, _, *ids in commands if command == "merge"]
    assert {"aa", "ee"} in pairs[:2]
    assert sum("ee" in pair for pair in pairs) == 3


def test_near_titles_are_reported_in_any_script(folder: Folder) -> None:
    title = "Спекулятивное декодирование {} больших языковых моделей"
    folder.enter(record("aa", title.format("для")), record("bb", title.format("при")))
    assert "# 1 group(s) that may be one work" in folder.run("dupes").out


def test_papers_that_are_all_left_out_need_no_check(folder: Folder) -> None:
    """Unless the survey cites two of them, which make one hub."""
    title = "Speculative Verification of Information Gain {} Speculative Decoding"
    folder.enter(record("aa", title.format("for")), record("bb", title.format("to")))
    alike = "1 group(s) that may be one work"
    _ = folder.judge("aa 1")
    assert alike in folder.run("dupes").out
    _ = folder.judge("bb 2")
    assert alike not in folder.run("dupes").out
    _ = folder.judge("bb 3")
    assert alike in folder.run("dupes").out
    _ = folder.judge("bb 2")
    folder.enter(*(record(f"k{n}", f"It cites {n}") for n in range(1, 5)), grade=3)
    folder.cite(("k1", "aa"), ("k2", "aa"))
    assert alike not in folder.run("dupes").out
    folder.cite(("k2", "bb"))
    assert alike in folder.run("dupes").out
    # Fifty that are cited more leave them off the list of hubs even as one.
    for n in range(50):
        folder.enter(record(f"h{n}", f"Hub {n}"), grade=1)
        folder.cite(*((f"k{k}", f"h{n}") for k in range(1, 5)))
    assert alike not in folder.run("dupes").out


def test_a_retitled_work_is_known_by_its_name_and_first_author(folder: Folder) -> None:
    def named(pid: str, title: str, year: int, author: str = "Zi-Kun Li") -> Record:
        return {**record(pid, title, year), "authors": [{"name": author}]}

    folder.enter(
        named("a1", "AdaServe: SLO-Customized LLM Serving", 2023, "Zikun Li"),
        named("a2", "AdaServe: Accelerating Multi-SLO Serving", 2026),
        named("a3", "ADAServe : Fine-Grained Decoding", 2026),
        named("b1", "AdaServe: Someone else took the name", 2026, "Ada Lovelace"),
        named("b2", "AdaServe-2: Not the same work", 2026),
        named("c1", "AdaServe", 2026),
        {**named("d1", "AdaServe: Nobody's", 2026), "authors": []},
        named("e1", ": No name at all", 2026),
        named("e2", ": No name either", 2026),
    )
    out = folder.run("dupes").out
    assert "# 1 group(s) that may be one work by their titles" in out
    assert "\none name and first author:\n  a1|" in out
    group = ["a1", "a2", "a3"]
    assert commands_in(out) == [
        ["merge", str(folder.dir), *group],
        ["dupes", str(folder.dir), "--apart", *group],
    ]
    _ = folder.run("merge", "a1", "a2", "a3")
    assert "# 0 group(s) that may be" in folder.run("dupes").out


def test_papers_that_were_found_to_be_two_works_are_not_reported_again(
    folder: Folder,
) -> None:
    def named(pid: str, title: str) -> Record:
        return {**record(pid, title), "authors": [{"name": "Zikun Li"}]}

    folder.enter(
        named("a1", "AdaServe: SLO-Customized LLM Serving"),
        named("a2", "AdaServe: Accelerating Multi-SLO Serving"),
        named("a3", "AdaServe: Fine-Grained Decoding"),
    )
    apart = ["dupes", str(folder.dir), "--apart", "a1", "a2", "a3"]
    assert apart in commands_in(folder.run("dupes").out)
    # Two of the group are one work, and the other is not.
    _ = folder.run("merge", "a1", "a2")
    noted = "noted that these 2 are works of their own\n"
    assert folder.run("dupes", "--apart", "a2", "a3").out == noted
    assert "# 0 group(s) that may be" in folder.run("dupes").out
    # A record that nobody has compared with them is.
    folder.enter(named("a4", "AdaServe: Extended Version"))
    out = folder.run("dupes").out
    assert ["merge", str(folder.dir), "a1", "a3", "a4"] in commands_in(out)


def test_two_works_with_one_title_are_not_folded(folder: Folder) -> None:
    title = "Editorial of the Special Issue on Testing"
    folder.enter(record("a1", title), record("a2", title))
    assert "# 1 group(s) with one arXiv id" in folder.run("dupes").out
    _ = folder.run("dupes", "--apart", "a1", "a2")
    assert "# 0 group(s) with one" in folder.run("dupes").out
    assert "nothing to fold" in folder.run("merge").out
    assert set(folder.papers()) == {"a1", "a2"}


def test_works_of_their_own_are_two_or_more(doubled: Folder) -> None:
    before = doubled.files()
    done = doubled.run("dupes", "--apart", "keep1", "keep1", code=1)
    assert "two or more" in done.err
    assert doubled.files() == before


def test_a_merge_needs_two_papers(doubled: Folder) -> None:
    before = doubled.files()
    for ids in (("keep1",), ("keep1", "keep1")):
        done = doubled.run("merge", *ids, code=1)
        assert "name the paper to keep and then the ones to fold into it" in done.err
    assert doubled.files() == before


# -- folders from before a field existed ---------------------------------------------
@pytest.mark.parametrize(
    ("view", "shown"),
    [
        (("frontier",), {"b1", "n1"}),
        (("left-out",), {"b3"}),
        (("survey",), {"b2", "n2"}),
        (("survey", "--to-read"), {"b2", "n2"}),
    ],
)
def test_papers_of_which_little_is_known_can_be_triaged(
    folder: Folder, view: tuple[str, ...], shown: set[str]
) -> None:
    fields = ("year", "venue", "abstract", "externalIds", "authors", "citationCount")
    nulls = dict.fromkeys(fields)
    bare: list[Record] = [
        {"paperId": "b1"},
        {"paperId": "b2", "decision": "keep", "pass": 1},
        {"paperId": "b3", "decision": "discard", "pass": 1},
        {"paperId": "n1", "title": None, **nulls, "aliases": None},
        {"paperId": "n2", "title": None, **nulls, "decision": "keep", "pass": 1},
    ]
    lines = "".join(json.dumps(paper) + "\n" for paper in bare)
    _ = (folder.dir / "papers.jsonl").write_text(lines, encoding="utf-8")
    folder.cite(("b2", "b1"), ("n2", "n1"))
    assert set(folder.listed(*view)) == shown
    assert "2 note(s) created" in folder.run("note").out
    assert "2 of grade 3" in folder.run("status").out
    assert "# 0 group(s)" in folder.run("dupes").out
    _ = folder.run("set-aside", "--early")
    assert grades(folder) == {
        "b1": 1,
        "b2": 3,
        "b3": 1,
        "n1": 1,
        "n2": 3,
    }


def test_blank_lines_in_the_files_are_passed_over(folder: Folder) -> None:
    folder.enter(KEEP, grade=4)
    folder.cite(("k1", "k2"))
    for name in ("papers.jsonl", "edges.jsonl"):
        path = folder.dir / name
        _ = path.write_text(f"\n{path.read_text(encoding='utf-8')}\n")
    assert "papers: 1   citations: 1" in folder.run("status").out


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_line_separator_in_a_text_is_no_end_of_a_record(
    folder: Folder, separator: str
) -> None:
    folder.enter({**KEEP, "abstract": f"One.{separator}Two."}, grade=4)
    _ = folder.judge("k1 5")
    assert "papers: 1" in folder.run("status").out
    assert folder.papers()["k1"]["grade"] == 5


def test_a_paper_without_a_citation_count_counts_as_uncited(folder: Folder) -> None:
    folder.enter({**record("k1", "One"), "citationCount": None}, grade=4)
    folder.enter({**record("k2", "Two"), "citationCount": None}, grade=4)
    folder.cite(("k1", "k2"))
    assert folder.run("show", "survey").out.count("|2025|0|4 p1|") == 2
