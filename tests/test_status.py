from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, commands_in, record

if TYPE_CHECKING:
    from tests.support import Record

KEEP = record("k1", "Keep paper number one with title")
TRACED = {"traced_back": True, "traced_fwd": True}


# -- papers the user named -----------------------------------------------------------
def test_status_names_a_paper_s2_does_not_have(frontier: Folder) -> None:
    named = {"2606.13705": "aaaa1111", "arXiv:2606.13705": "aaaa1111"}
    frontier.set_meta(must_include={**named, "2601.22484": None})
    out = frontier.run("status", "--provenance").out
    assert "must-include not in S2: 2601.22484. Read each by itself" in out
    # Two spellings of one paper count once.
    assert "2 paper(s) named by id; not in S2: 2601.22484." in out


def test_a_named_paper_is_followed_through_a_merge(frontier: Folder) -> None:
    frontier.enter(record("cccc4444", "Not this one", cites=99), aliases=["other"])
    frontier.set_meta(must_include={"2606.13705": "aaaa1111"})
    _ = frontier.run("merge", "aaaa2222", "aaaa1111")
    assert "must-include" not in frontier.run("status").out
    _ = frontier.judge("aaaa2222 1")
    out = frontier.run("status", "--provenance").out
    assert "must-include left out: 2606.13705. Judge it again" in out
    assert "1 paper(s) named by id; left out: 2606.13705." in out


# -- where the search stands ----------------------------------------------------------
def status_after(folder: Folder, *sources: int) -> str:
    """What status says when these many sources were traced round by round."""
    rounds = [{"round": n, "sources": traced} for n, traced in enumerate(sources, 1)]
    folder.set_meta(traces=rounds)
    return folder.run("status").out


def test_status_counts_the_papers(frontier: Folder) -> None:
    frontier.enter(KEEP, grade=4)
    out = frontier.run("status").out
    assert "papers: 4   citations: 0   to judge: 3" in out
    assert "grades: 1 of grade 4, 3 without a grade\n" in out
    assert "in the survey, from grade 3 up: 1 at pass 1\n" in out
    assert "new papers of grade 4 and up by round: r0=1" in out
    assert "never read, even by title: 0 of 4 papers" in out


def test_two_rounds_without_a_new_paper_to_trace_saturate(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    assert "not saturated but stalled: 1 of 2 rounds" in status_after(folder, 5)
    out = status_after(folder, 5, 3)
    assert (
        "SATURATED: 2 traced rounds in a row without a new paper of grade 4 and up\n"
        in out
    )
    assert f"next: survey.py show {folder.dir} survey " in out


def test_a_paper_from_after_the_last_round_is_still_to_be_traced(
    folder: Folder,
) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    folder.enter(record("k2", "A hub"), grade=4, hub_skipped=9000)
    assert "SATURATED: " in status_after(folder, 5, 3)
    folder.enter(record("k3", "Seeded when the question changed"), grade=4)
    out = folder.run("status").out
    assert "SATURATED but for 1 paper(s) not traced both ways: 2 traced rounds" in out
    assert commands_in(out) == [["trace", str(folder.dir)]]


def test_a_saturated_survey_that_is_read_goes_on_to_its_summary(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED, **{"pass": 2})
    folder.enter(record("k2", "One that stays unread"), grade=4, **TRACED)
    assert f"status {folder.dir} --provenance " in status_after(folder, 5, 3)


def test_a_survey_without_a_paper_to_trace_needs_another_search(folder: Folder) -> None:
    folder.enter(KEEP, grade=3)
    out = folder.run("status").out
    assert "search: no paper of grade 4 and up to trace from" in out
    assert f"next: survey.py seed {folder.dir} --query ... " in out


def test_a_round_that_traced_nothing_is_no_evidence(folder: Folder) -> None:
    folder.enter(KEEP, grade=4)
    assert "not saturated: 1 of 2" in status_after(folder, 5, 0)


def test_nothing_is_saturated_while_a_paper_waits_to_be_judged(
    frontier: Folder,
) -> None:
    frontier.enter(KEEP, grade=4)
    assert "not known yet: 3 paper(s) wait" in status_after(frontier, 5, 3)
    _ = frontier.run("discard-rest", "--reviewed")
    assert "SATURATED" in frontier.run("status").out


def test_a_round_with_a_new_paper_to_trace_means_go_on(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, round=2)
    assert "not saturated: 0 of 2" in status_after(folder, 5, 3)


@pytest.mark.parametrize(
    ("traced", "verdict"),
    [
        (TRACED, "stalled: 1 of 2 rounds"),
        ({"hub_skipped": 9000}, "stalled: 1 of 2 rounds"),
        ({"traced_back": True}, "not saturated: 1 of 2"),
        ({"traced_fwd": True}, "not saturated: 1 of 2"),
    ],
)
def test_a_search_with_no_paper_left_to_trace_is_stalled(
    folder: Folder, traced: Record, verdict: str
) -> None:
    folder.enter(KEEP, grade=4, **traced)
    out = status_after(folder, 5)
    assert verdict in out
    (step,) = commands_in(out)
    assert step[0] == ("seed" if "stalled" in verdict else "trace")


def test_a_paper_of_grade_3_is_in_the_survey_and_no_reason_to_go_on(
    folder: Folder,
) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    folder.enter(record("m1", "Good to know"), grade=3, round=2)
    assert "SATURATED: 2 traced rounds" in status_after(folder, 5, 3)
    assert set(folder.listed("survey")) == {"k1", "m1"}
    _ = folder.judge("m1 4")
    out = status_after(folder, 5, 3)
    assert "not saturated: 0 of 2" in out
    assert "with 1 paper(s) not traced both ways" in out


def test_status_says_how_many_papers_were_traced(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    folder.enter(record("k2", "One way"), grade=4, traced_back=True)
    traced = "1 of 2 papers of grade 4 and up traced both ways"
    assert f"  tracing: {traced}\n" in folder.run("status").out
    folder.enter(record("k3", "A hub"), grade=4, hub_skipped=9000)
    # A hub that was named after all is traced like any other.
    folder.enter(record("k4", "Named"), grade=4, hub_skipped=9000, **TRACED)
    traced = f"2 of 4{traced[6:]} (1 passed over, as very many papers cite"
    assert f"  tracing: {traced}" in folder.run("status").out
    assert f"0 counted round(s); {traced}" in folder.run("status", "--provenance").out


def test_status_describes_the_last_trace(folder: Folder) -> None:
    last = {"round": 1, "direction": "both", "sources": 3, "discovered": 40, "new": 10}
    folder.set_meta(traces=[{"round": 0}, last])
    out = folder.run("status").out
    assert "last trace: both from 3 paper(s) → 40 found, 10 new" in out
    folder.enter(KEEP, grade=4)
    folder.set_meta(traces=[{"sources": 3}])  # from before rounds had numbers
    assert "not known: the rounds so far have no numbers" in folder.run("status").out


def test_papers_left_out_that_match_a_thread_are_pointed_out(folder: Folder) -> None:
    folder.enter(
        record("d1", "SpecLA: speculative decoding for hybrid linear attention"),
        record("d2", "Unrelated vision transformer pretraining study"),
        grade=1,
    )
    folder.enter(record("k1", "A hybrid that was kept"), grade=4)
    assert "match the keywords" not in folder.run("status").out
    _ = folder.run("init", "--thread-keywords", "B=hybrid,deltanet")
    out = folder.run("status").out
    assert "1 paper(s) left out match the keywords of thread B" in out
    (again,) = [argv for argv in commands_in(out) if "left-out" in argv]
    assert folder.listed(*again[2:]) == ["d1"]
    _ = folder.run("init", "--thread-keywords", "B=Hybrid,VISION")
    assert "2 paper(s) left out match" in folder.run("status").out


def test_the_provenance_for_a_summary_comes_from_the_folder(folder: Folder) -> None:
    folder.enter(KEEP, record("k2", "Keep two"), grade=4, round=1)
    folder.enter(record("k3", "Keep three"), grade=4, **{"pass": 2})
    folder.enter(record("k4", "Of no known round"), grade=4, round=None)
    folder.enter(record("d1", "Out"), grade=1, aliases=["d2", "d3"])
    folder.enter(record("n1", "Unread"))
    folder.cite(("k1", "k2"), ("k2", "k3"))
    by_rule = {"date": "2026-01-02", "max_conn": 1, "count": 7, "reviewed": False}
    by_eye = {"all": True, "count": 5, "reviewed": True}
    folder.set_meta(
        seed_queries=["q1"],
        traces=[{"round": 1, "sources": 3}, {"round": 2, "sources": 0}],
        auto_rules=[by_rule, {**by_rule, "unless_title": "moe"}, by_eye, by_eye],
    )
    out = folder.run("status", "--provenance").out
    footer = f"""

- **Survey:** `{folder.dir}`: 6 papers, 2 citation edges.
- **Seeding:** 1 queries.
- **Tracing:** 1 counted round(s); 0 of 4 papers of grade 4 and up traced both \
ways; new ones by round: r0=1, r1=2 (stop rule k=2).
- **Saturation:** not known yet: 1 paper(s) wait to be judged.
- **Grades:** 4 of grade 4, 1 of grade 1, 1 without a grade.
- **Never read, even by title:** 0 of 6 papers, set aside by a rule.
- **Reading depth, from grade 3 up:** pass 1: 3, pass 2: 1.
- **Set aside by rule (2026-01-02):** 7 papers with ≤1 ties to the survey, without a \
look at each.
- **Set aside by rule (2026-01-02):** 7 papers with ≤1 ties to the survey and titles \
not matching `moe`, without a look at each.
- **Set aside by title:** 10 papers in 2 batch(es), after a read of their titles.
- **Duplicates folded:** 2 S2 record(s) merged into existing nodes as aliases.
"""
    assert out.rstrip().endswith(footer.rstrip())
    assert "**Survey:**" not in folder.run("status").out
    assert "by round: r0=1, r1=2, r?=1" in out
    assert "in the survey, from grade 3 up: 3 at pass 1, 1 at pass 2\n" in out
