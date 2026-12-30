"""What becomes of the grades when the question, scope, target or criteria that they
were given for change."""

from __future__ import annotations

import re

import pytest

from tests.support import Folder, commands_in, record

LOOPS = "Repetition loops in text generation"
DECODING = "Decoding against repetition"
VISION = "Image segmentation in radiology"
CROPS = "Crop yields under drought"
NEW = ("--criterion", "Measured on one GPU")


@pytest.fixture
def graded(folder: Folder) -> Folder:
    """Two papers in the survey and two left out, one of each kind on the topic. The
    grades came through the program, so it can know when."""
    titles = {"in_on": LOOPS, "in_off": VISION, "out_on": DECODING, "out_off": CROPS}
    for pid, title in titles.items():
        folder.enter({**record(pid, title), "abstract": None})
    _ = folder.judge("in_on 5", "in_off 3", "out_on 2", "out_off 1")
    _ = folder.run("init", "--question", "Why do models fall into repetition loops?")
    _ = folder.judge("in_on 5", "in_off 3", "out_on 2", "out_off 1")
    return folder


def to_regrade(folder: Folder) -> int:
    """How many grades status says are in doubt."""
    found = re.search(r"(\d+) grade\(s\) are from before", folder.run("status").out)
    return int(found[1]) if found else 0


# -- which grades are in doubt -------------------------------------------------------
@pytest.mark.parametrize(
    ("flag", "part"),
    [
        ("--question", "question"),
        ("--scope", "scope"),
        ("--target", "target"),
        ("--criterion", "criteria"),
    ],
)
def test_grades_are_in_doubt_once_what_they_go_by_changes(
    graded: Folder, flag: str, part: str
) -> None:
    assert to_regrade(graded) == 0
    out = graded.run("init", flag, "Something else").out
    doubt = f"not known yet: 4 grade(s) are from before the {part} changed\n"
    step = ["show", str(graded.dir), "regrade"]
    assert (f"search: {doubt}" in out, commands_in(out)) == (True, [step])
    out = graded.run("status").out
    assert (out.count("from before"), commands_in(out)) == (1, [step])
    assert f"search: {doubt}" in out


def test_the_grades_stand_when_nothing_they_go_by_changes(graded: Folder) -> None:
    _ = graded.run("init", *NEW, "--criterion", "Has code", "--grades-hold")
    same = ("--criterion", "Has  code ", "--criterion", "Measured on\none GPU")
    _ = graded.run("init", *same, "--thread", "C:New", "--field", "Speed")
    assert to_regrade(graded) == 0


def test_settling_the_frame_before_the_first_grade_is_no_change(
    frontier: Folder,
) -> None:
    _ = frontier.run("init", *NEW, "--scope", "LLMs")
    _ = frontier.judge("aaaa1111 4")
    assert to_regrade(frontier) == 0
    assert "changed (" not in frontier.run("status", "--provenance").out


def test_a_new_grade_is_no_longer_in_doubt(graded: Folder) -> None:
    _ = graded.run("init", *NEW)
    _ = graded.judge("in_on 5", "out_on 3")  # the same one again will do
    _ = graded.judge("in_off - A")  # which says nothing of the grade
    assert sorted(graded.listed("regrade")) == ["in_off", "out_off"]
    done = graded.judge("in_off 2", "out_off 1").out
    assert "from before" not in done
    assert to_regrade(graded) == 0
    assert graded.run("show", "regrade").out.count("next:") == 0


def test_a_paper_that_a_rule_left_out_is_in_doubt_too(graded: Folder) -> None:
    graded.enter(record("unread", "Loops that nobody looked at"))
    _ = graded.run("set-aside", "--early")
    _ = graded.run("init", *NEW)
    assert "unread" in graded.listed("regrade", "--not-title", "radiology, crop")
    _ = graded.run("init", "--grades-hold")
    graded.enter(record("later", "Another one"))
    _ = graded.run("set-aside", "--early")
    _ = graded.run("init", "--scope", "LLMs")
    assert to_regrade(graded) == 6


def test_the_other_grades_can_be_said_to_hold(graded: Folder) -> None:
    _ = graded.run("init", *NEW)
    _ = graded.judge("in_off 2")
    (_, hold) = commands_in(graded.run("show", "regrade").out)
    assert "from before" not in graded.run(hold[0], *hold[2:]).out
    assert to_regrade(graded) == 0
    # Only until the next change.
    _ = graded.run("init", "--target", "Qwen")
    assert to_regrade(graded) == 4


def test_new_words_for_the_same_question_leave_the_grades(graded: Folder) -> None:
    _ = graded.run("init", "--question", "Why does text repeat?", "--grades-hold")
    assert to_regrade(graded) == 0


@pytest.mark.parametrize(("again", "left"), [((), 4), (("in_on 5",), 3)])
def test_new_words_do_not_end_the_doubt_from_an_earlier_change(
    graded: Folder, again: tuple[str, ...], left: int
) -> None:
    _ = graded.run("init", *NEW)
    if again:
        _ = graded.judge(*again)
    out = graded.run("init", "--question", "Why does it repeat?", "--grades-hold").out
    assert f"{left} grade(s) are from before the " in out
    # The same command once more says nothing new.
    _ = graded.run("init", "--question", "Why does it repeat?", "--grades-hold")
    _ = graded.run("init", "--thread", "C:New")
    assert to_regrade(graded) == left
    _ = graded.run("init", "--grades-hold")
    assert to_regrade(graded) == 0


def test_a_mistake_that_is_put_right_leaves_no_trace(folder: Folder) -> None:
    both = (*NEW, "--criterion", "Has code")
    _ = folder.run("init", *both)
    folder.enter(*(record(f"c{n:03}", f"Candidate {n}") for n in range(100)))
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 60)))
    before = folder.run("status", "--provenance").out
    assert "60 titles in a row from the top" in before
    _ = folder.run("init", *NEW)  # which forgets the other one
    assert to_regrade(folder) == 60
    assert "from the top" not in folder.run("status").out
    _ = folder.run("init", *both)
    assert folder.run("status", "--provenance").out == before


def test_grades_count_again_when_their_question_comes_back(graded: Folder) -> None:
    question = graded.run("init").out.splitlines()[1].removeprefix("  question: ")
    _ = graded.run("init", "--question", "Something else")
    _ = graded.judge("in_on 1")
    _ = graded.run("init", "--question", question)
    assert graded.listed("regrade") == ["in_on"]


def test_grades_that_were_said_to_hold_do_so_after_a_mistake(graded: Folder) -> None:
    _ = graded.run("init", "--question", "Why does it repeat?", "--grades-hold")
    before = graded.run("status", "--provenance").out
    graded.outside.clock += 1e6
    _ = graded.run("init", *NEW)
    _ = graded.run("init", "--criterion", "")
    assert graded.run("status", "--provenance").out == before


def test_the_words_from_before_can_be_said_to_mean_the_same(graded: Folder) -> None:
    question = graded.run("init").out.splitlines()[1].removeprefix("  question: ")
    _ = graded.run("init", "--question", "Something else")
    _ = graded.judge("in_on 1")
    _ = graded.run("init", "--question", question, "--grades-hold")
    assert to_regrade(graded) == 0


def test_a_change_takes_back_what_was_graded_for_the_one_before(graded: Folder) -> None:
    _ = graded.run("init", *NEW)
    _ = graded.judge("in_on 4")
    _ = graded.run("init", "--target", "Qwen")
    out = graded.run("status").out
    assert "4 grade(s) are from before the criteria and target changed" in out
    _ = graded.judge("in_off 3", "out_on 2", "out_off 1")
    # What is left was graded for the new criteria.
    out = graded.run("status").out
    assert "1 grade(s) are from before the target changed" in out


def test_a_survey_that_cannot_know_when_it_was_graded_is_not_in_doubt(
    folder: Folder,
) -> None:
    folder.enter(record("k1", LOOPS), grade=4)
    folder.enter(record("d1", CROPS), grade=1)
    assert to_regrade(folder) == 0
    assert folder.listed("regrade") == []
    # From then on it does know.
    _ = folder.run("init", *NEW)
    assert to_regrade(folder) == 2


@pytest.mark.parametrize("into", ["old", "new"])
def test_a_merge_does_not_go_by_a_higher_grade_in_doubt(
    folder: Folder, into: str
) -> None:
    folder.enter(record("old", "One"), record("new", "Two"))
    _ = folder.judge("old 5")
    _ = folder.run("init", *NEW)
    _ = folder.judge("new 2")
    _ = folder.run("merge", into, "old", "new")
    assert folder.papers()[into]["grade"] == 2
    assert to_regrade(folder) == 0


@pytest.mark.parametrize("into", ["holds", "doubt"])
def test_a_merge_goes_by_the_grade_of_a_question_that_came_back(
    folder: Folder, into: str
) -> None:
    folder.enter(record("holds", "One"), record("doubt", "Two"))
    _ = folder.judge("holds 5")
    _ = folder.run("init", "--question", "Another")
    _ = folder.judge("doubt 2")
    _ = folder.run("init", "--question", "Q?")
    _ = folder.run("merge", into, "holds", "doubt")
    assert folder.papers()[into]["grade"] == 5
    assert to_regrade(folder) == 0


# -- looking at them again ------------------------------------------------------------
def test_the_grades_likeliest_to_change_come_first(graded: Folder) -> None:
    _ = graded.run("init", *NEW)
    # The one of the survey that reads least like it, the one left out that reads most
    # like it, and so on.
    assert graded.listed("regrade") == ["in_off", "out_on", "in_on", "out_off"]
    assert graded.listed("regrade", "--min-grade", 3) == ["in_off", "in_on"]
    out = graded.run("show", "regrade", "--top", 1).out
    assert "# criterion: Measured on one GPU\n# regrade (4, 1 shown): " in out
    assert [argv[0] for argv in commands_in(out)] == ["triage", "init"]


def test_a_grade_in_doubt_teaches_the_order_nothing(graded: Folder) -> None:
    titles = {"loops": LOOPS, "vision": VISION, "crops": CROPS}
    for pid, title in titles.items():
        graded.enter({**record(pid, title), "abstract": None})
    assert graded.listed("frontier") == ["loops", "vision", "crops"]
    _ = graded.run("init", "--question", "Which images show drought?")
    _ = graded.judge("in_on 1", "out_off 4")
    assert graded.listed("frontier") == ["crops", "vision", "loops"]
    assert graded.listed("regrade")[0] == "in_off"


def test_what_only_the_new_criterion_asks_for_comes_near_the_top(
    folder: Folder,
) -> None:
    # Many papers and searches from before, all for the old question.
    kept = [record(f"k{n}", f"{LOOPS}, part {n}") for n in range(20)]
    near = [record(f"n{n}", f"{DECODING}, part {n}") for n in range(20)]
    far = [record(f"f{n}", f"{CROPS}, part {n}") for n in range(20)]
    folder.enter(*kept, grade=5)
    folder.enter(*near, *far, record("fits", "Joules per token"), grade=2)
    folder.cite(*((f"k{n}", f"n{n}") for n in range(20)))
    folder.set_meta(
        question="Why do models fall into repetition loops?",
        seed_queries=[LOOPS, DECODING, "degenerate text", "neural text generation"],
        must_include={"2606.13705": "k1"},
    )
    assert folder.listed("left-out").index("fits") >= 10
    _ = folder.run("init", "--criterion", "Reports the joules it takes")
    assert folder.listed("left-out", "--top", 1) == ["fits"]
    out = folder.run("show", "left-out").out
    assert "read or not, by their words alone, as there are papers to regrade\n" in out
    assert folder.listed("regrade")[1] == "fits"
    # The grades given since teach it more of the same.
    folder.enter(record("more", "Energy, and what it costs"), grade=2)
    folder.enter(record("new", "Energy in joules, and what it costs"))
    before = folder.listed("regrade").index("more")
    _ = folder.judge("new 5")
    assert folder.listed("regrade").index("more") < before


def test_all_are_listed_when_one_side_has_more(graded: Folder) -> None:
    graded.enter(*(record(f"d{n}", f"{CROPS} {n}") for n in range(5)), grade=1)
    _ = graded.run("init", *NEW)
    listed = graded.listed("regrade")
    assert len(listed) == len(set(listed)) == 9
    assert listed[0:3:2] == ["in_off", "in_on"]


def test_triage_says_what_a_second_look_moved(graded: Folder) -> None:
    graded.enter(record("fresh", "A new one"))
    _ = graded.run("init", *NEW)
    out = graded.judge("in_on 4", "in_off 1", "out_on 3", "out_off 2", "fresh 5").out
    assert "4 had a grade before: 1 of them came into the survey, and 1 went out" in out
    graded.enter(record("last", "The last one"))
    assert "had a grade before" not in graded.judge("last 4").out


def test_papers_read_in_a_row_count_as_long_as_their_grades_hold(
    folder: Folder,
) -> None:
    # A new question counts them anew, which the tests of triage look at.
    folder.enter(*(record(f"c{n:03}", f"Candidate {n}") for n in range(100)))
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 60)))
    row = "60 titles in a row from the top"
    _ = folder.run("init", *NEW, "--grades-hold")
    assert row in folder.run("status").out
    _ = folder.run("init", "--target", "Qwen")
    assert row not in folder.run("status").out
    _ = folder.run("init", "--grades-hold")
    assert row in folder.run("status").out


def test_papers_read_for_another_question_never_count_for_a_third(
    folder: Folder,
) -> None:
    folder.enter(*(record(f"c{n:03}", f"Candidate {n}") for n in range(100)))
    _ = folder.judge("c000 1")
    _ = folder.run("init", "--question", "B")
    _ = folder.judge("c000 1")
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("frontier", "--top", 60)))
    assert "60 titles in a row from the top" in folder.run("status").out
    for flags in (["--question", "Q?"], ["--grades-hold"], ["--question", "C"]):
        _ = folder.run("init", *flags)
    _ = folder.judge(*(f"{pid} 1" for pid in folder.listed("regrade")))
    assert "from the top" not in folder.run("status").out


# -- what a reader of the summary is told ----------------------------------------------
def test_the_coverage_says_when_the_frame_changed(graded: Folder) -> None:
    graded.outside.clock = 1_800_000_000.0
    _ = graded.run("init", *NEW)
    # A second change before the next grade is part of the same one.
    _ = graded.run("init", "--target", "Qwen")
    _ = graded.judge("in_off 2")
    out = graded.run("status", "--provenance").out
    line = r"\n- \*\*Target and criteria changed \(\d{4}-\d\d-\d\d\):\*\* 3 grades are "
    assert re.search(line + r"from before that, 3 of them in doubt\.\n", out)
    assert "- **Saturation:** not known yet: 3 grade(s) are from before" in out
    _ = graded.run("init", "--grades-hold")
    out = graded.run("status", "--provenance").out
    assert re.search(line + r"from before that, and hold\.\n", out)


def test_a_change_stays_in_the_coverage_when_every_paper_has_a_new_grade(
    graded: Folder,
) -> None:
    again = ("in_on 4", "in_off 2", "out_on 2", "out_off 1")
    for flags in (NEW, ("--target", "Qwen")):
        _ = graded.run("init", *flags)
        _ = graded.judge(*again)
    out = graded.run("status", "--provenance").out
    said = re.findall(r"- \*\*(\w+) changed \(.*:\*\* (.*)\.", out)
    every = "every grade from before that was given again"
    assert said == [("Question", every), ("Criteria", every), ("Target", every)]
