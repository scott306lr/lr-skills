from __future__ import annotations

import shlex
from http.client import IncompleteRead
from typing import TYPE_CHECKING
from urllib.error import URLError

import pytest

from tests.support import Folder, Outside, record, refusal

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import Runner

KEEP1 = record("k1", "Keep paper number one with title")
KEEP2 = record("k2", "Keep paper number two with title")
REFERENCE1 = record("r1", "Some referenced work with a title")
REFERENCE2 = record("r2", "Another referenced work with a title")
CITING = record("c1", "A citing work with quite a long title")


def test_a_round_brings_in_what_the_keeps_cite_and_who_cites_them(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    folder.enter(KEEP2, decision="maybe")
    outside.references["k1"] = [REFERENCE1, KEEP2]
    outside.citations["k1"] = [CITING]
    done = folder.run("trace")
    assert "3 refs/cites seen, 2 new papers, 3 new edges" in done.out
    assert folder.edges() == [("c1", "k1"), ("k1", "k2"), ("k1", "r1")]
    found = {pid: p["discovered_via"] for pid, p in folder.papers().items()}
    assert (found["r1"], found["c1"]) == ("ref_of:k1", "cited_by:k1")
    assert folder.meta()["traces"] == [
        {
            "round": 1,
            "direction": "both",
            "sources": 1,
            "skipped": 0,
            "hub_skipped": 0,
            "discovered": 3,
            "new": 2,
            "edges_added": 3,
            "saturation": 0.333,
            "no_refs": 0,
            "arxiv_recovered": 0,
        }
    ]
    assert "trace done (round 1): 1 source(s) traced, 0 already-traced" in done.out
    assert "to triage the 2 untriaged" in done.out


def test_more_links_than_one_page_holds_are_all_read(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.citations["k1"] = [
        record(f"c{i}", f"Citing work with the number {i}") for i in range(1500)
    ]
    _ = folder.run("trace", "--direction", "forward", "--limit", "1200")
    assert folder.meta()["traces"][0]["discovered"] == 1200


def test_a_direction_and_a_limit_bound_what_is_asked(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.references["k1"] = [REFERENCE1, REFERENCE2]
    outside.citations["k1"] = [CITING, KEEP2]
    _ = folder.run("trace", "--direction", "backward", "--limit", 1)
    assert folder.edges() == [("k1", "r1")]
    _ = folder.run("trace", "--direction", "forward", "--limit", 1)
    assert folder.edges() == [("c1", "k1"), ("k1", "r1")]


def test_a_later_round_goes_on_from_the_new_keeps(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    _ = folder.run("trace")
    folder.enter(KEEP2, decision="keep")
    before = len(outside.asked)
    done = folder.run("trace")
    assert "(round 2): 1 source(s) traced, 1 already-traced" in done.out
    assert folder.meta()["traces"][1]["skipped"] == 1
    assert all("/paper/k2/" in address for address in outside.asked[before:])


def test_sources_can_be_named_by_the_start_of_their_id(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(record("aaaa1", "One source"), record("bbbb1", "Another source"))
    outside.references["aaaa1"] = [REFERENCE1]
    done = folder.run("trace", "--from", "aaaa", "zz", "--direction", "backward")
    assert "warning: not in graph: zz, skipped" in done.err
    assert folder.edges() == [("aaaa1", "r1")]


def test_there_must_be_something_to_trace(
    folder: Folder, tmp_path: Path, runner: Runner
) -> None:
    done = folder.run("trace", code=1)
    assert "no source papers" in done.err
    done = Folder(tmp_path / "nothing", runner).run("trace", code=1)
    assert "is not initialised" in done.err


def test_an_edge_is_recorded_once_and_never_to_itself(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.references["k1"] = [KEEP1, KEEP2, REFERENCE1]
    outside.citations["k2"] = [KEEP1]
    assert "2 new edges" in folder.run("trace").out
    _ = folder.run("trace", "--force")
    assert folder.edges() == [("k1", "k2"), ("k1", "r1")]


def test_edges_name_the_paper_a_duplicate_record_folded_into(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    folder.enter(record("x1", "Existing paper with long title", arxiv="2301.00009"))
    outside.references["k1"] = [record("x2", "Existing, renamed", arxiv="2301.00009")]
    _ = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("k1", "x1")]
    assert "x2" not in folder.papers()


# -- the arXiv bibliography, for papers S2 has no references for yet -----------------
SPECLA = record(
    "k1", "SpecLA: speculative decoding for linear attention", arxiv="2607.1"
)
SPECLA["externalIds"] = {"ArXiv": "2607.16673"}
PAGE = "arxiv.org/html/2607.16673"
MEDUSA = "Medusa: Simple framework for accelerating LLM generation & more"
WORKSHOP = "An unindexed workshop paper title here"


def block(text: str, kind: str = "") -> str:
    inner = f'<span class="ltx_text ltx_bib_{kind}">{text}</span>' if kind else text
    return f'<span class="ltx_bibblock">{inner}</span>'


# The two styles arXiv pages use: blocks marked by kind, and plain authors-then-title.
ENTRIES = (
    block("Z. Ankner", "author")
    + block("Hydra: sequentially-dependent draft heads", "title")
    + block("Note: arXiv preprint arXiv:2402.05109"),
    block("Cai, T., and Dao, T.")
    + block(MEDUSA.replace("&", "&amp;") + ".")
    + block("GitHub, 2023."),
    block("Someone.") + block(f"{WORKSHOP}."),
    block("Fedus, W.") + block("Switch."),
)
ITEMS = "\n".join(
    f'<li id="bib.bib{i}" class="ltx_bibitem ltx_bib_misc">\n{entry}</li>'
    for i, entry in enumerate(ENTRIES, 1)
)
BIBLIOGRAPHY = f"<html>\n{ITEMS}\n</html>"


def test_a_source_without_references_falls_back_to_its_arxiv_bibliography(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    hydra = record("hy", "Hydra: Sequentially-Dependent Draft Heads")
    outside.papers["ARXIV:2402.05109"] = hydra
    outside.titles[MEDUSA] = record("me", MEDUSA.title())
    outside.titles[WORKSHOP] = record("zz", "A wrong match S2 guessed for it")
    outside.titles["Switch"] = record("sw", "Switch")  # too short to tell papers apart
    done = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("k1", "hy"), ("k1", "me")]
    assert folder.papers()["hy"]["discovered_via"] == "arxiv_ref_of:k1"
    assert "1 source(s) had no S2 references: 1 recovered" in done.out
    (row,) = folder.meta()["traces"]
    assert (row["no_refs"], row["arxiv_recovered"]) == (1, 1)


def test_an_arxiv_page_is_fetched_politely_and_once(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    _ = folder.run("trace", "--direction", "backward")
    assert 3 in outside.waits
    _ = folder.run("trace", "--direction", "backward", "--force")
    assert outside.asked.count(PAGE) == 1


def test_a_page_without_a_bibliography_may_have_one_next_time(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = "<html>No references yet</html>"
    _ = folder.run("trace", "--direction", "backward")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    _ = folder.run("trace", "--direction", "backward", "--force")
    assert folder.edges() == [("k1", "me")]


def test_a_source_without_a_bibliography_is_reported(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(
        SPECLA, record("k2", "A keep paper without an arXiv id"), decision="keep"
    )
    done = folder.run("trace", "--direction", "backward")
    assert "2 source(s) had no S2 references: 0 recovered" in done.out
    assert "2 still without backward edges: SpecLA" in done.out
    assert [a for a in outside.asked if a.startswith("arxiv.org")] == [PAGE]


def test_only_some_of_many_sources_without_references_are_named(
    folder: Folder,
) -> None:
    papers = [record(f"k{i}", f"Paper {i}") for i in range(6)]
    folder.enter(*papers[:5], decision="keep")
    out = folder.run("trace").out
    assert "5 still without backward edges: Paper 0; Paper 1;" in out
    assert "Paper 4\n" in out
    folder.enter(papers[5], decision="keep")
    out = folder.run("trace", "--force").out
    assert "6 still without backward edges: Paper 0; Paper 1;" in out
    assert "Paper 4 …\n" in out


def test_a_source_with_references_needs_no_arxiv_page(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.references["k1"] = [REFERENCE1]
    done = folder.run("trace", "--direction", "backward")
    assert PAGE not in outside.asked
    assert "no S2 references" not in done.out


# -- what counts as a round ----------------------------------------------------------
def test_a_run_that_traces_nothing_records_no_round(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace", "--direction", "backward")
    done = folder.run("trace", "--direction", "backward")
    assert "1 source(s) traced before, 0 hub-skipped" in done.out
    assert "No round recorded" in done.out
    assert len(folder.meta()["traces"]) == 1


def test_tracing_a_paper_again_is_a_round_only_when_it_finds_something(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace")
    _ = folder.store("set", "r1", "--decision", "discard")
    # S2 is not even asked: the answers are in the folder.
    done = folder.run("trace", "--force")
    assert "1 source(s) traced before, 0 hub-skipped" in done.out
    assert "No round recorded" in done.out
    assert "Tracing a paper again reads the same answers" in done.out
    assert "converging, stalled: 1/2" in folder.store("stats").out
    outside.references["k1"] = [REFERENCE1, REFERENCE2]
    for answer in (folder.dir / ".cache").glob("*.json"):
        answer.unlink()
    assert "trace done (round 2)" in folder.run("trace", "--force").out
    assert folder.meta()["traces"][1]["new"] == 1


def test_a_hub_is_skipped_and_not_left_pending(folder: Folder) -> None:
    folder.enter(record("k1", "A paper everyone cites", cites=9000), decision="keep")
    folder.set_meta(traces=[{"round": 1, "sources": 5}])
    done = folder.run("trace", "--max-cite", "400")
    assert "SKIP hub (9000c > 400)" in done.err
    assert folder.papers()["k1"]["hub_skipped"] == 9000
    assert "stalled" in folder.store("stats").out


def test_a_round_beside_a_hub_says_that_it_skipped_one(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, record("k2", "A hub", cites=5001), decision="keep")
    folder.enter(record("k3", "No hub yet", cites=5000), decision="keep")
    outside.references["k1"] = [REFERENCE1]
    done = folder.run("trace")
    assert "2 source(s) traced, 0 already-traced, 1 hub(s) skipped (>5000c)" in done.out
    assert folder.meta()["traces"][0]["hub_skipped"] == 1


@pytest.mark.parametrize("flags", [("--force",), ("--max-cite", "0")])
def test_a_hub_can_be_traced_all_the_same(
    folder: Folder, outside: Outside, flags: tuple[str, ...]
) -> None:
    folder.enter(record("k1", "A paper everyone cites", cites=9000), decision="keep")
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace", *flags)
    assert folder.edges() == [("k1", "r1")]


# -- S2 stops answering part-way: the next run goes on with the same round -----------
@pytest.fixture
def interrupted(folder: Folder, outside: Outside) -> Folder:
    """Two keeps, and S2 answering for the first only."""
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.goes_down_for("k2")
    return folder


def test_an_interrupted_round_resumes(interrupted: Folder, outside: Outside) -> None:
    folder = interrupted
    outside.citations["k1"] = [CITING]
    done = folder.run("trace", code=1)
    assert "Re-run to resume" in done.out
    meta = folder.meta()
    assert meta["traces"] == []
    assert set(meta["trace_partial"]["finished"]) == {"k1:backward", "k1:forward"}
    assert "r1" in folder.papers()
    assert ("k1", "r1") in folder.edges()

    outside.recovers()
    done = folder.run("trace")
    assert "trace_partial" not in folder.meta()
    (row,) = folder.meta()["traces"]
    assert (row["round"], row["sources"], row["skipped"]) == (1, 2, 0)
    assert (row["discovered"], row["new"], row["edges_added"]) == (3, 3, 3)
    assert folder.papers()["r2"]["round"] == 1


def test_a_forced_resume_counts_each_source_once(
    interrupted: Folder, outside: Outside
) -> None:
    flags = ("--force", "--direction", "backward")
    _ = interrupted.run("trace", *flags, code=1)
    outside.recovers()
    _ = interrupted.run("trace", *flags)
    (row,) = interrupted.meta()["traces"]
    assert (row["sources"], row["discovered"], row["new"]) == (2, 2, 2)
    assert row["saturation"] == pytest.approx(0.0)


def test_a_resume_in_more_directions_keeps_the_round_straight(
    interrupted: Folder, outside: Outside
) -> None:
    _ = interrupted.run("trace", "--direction", "backward", code=1)
    outside.recovers()
    _ = interrupted.run("trace")
    (row,) = interrupted.meta()["traces"]
    assert (row["sources"], row["skipped"], row["discovered"]) == (2, 0, 2)


def test_a_change_of_the_survey_during_a_trace_is_kept(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.meanwhile("k1", lambda: folder.store("init", "--target", "Qwen"))
    _ = folder.run("trace")
    assert folder.meta()["target"] == "Qwen"
    folder.enter(KEEP2, decision="keep")
    outside.goes_down_for("k2/citations")
    outside.meanwhile("k2", lambda: folder.store("init", "--target", "Mamba"))
    _ = folder.run("trace", code=1)
    assert folder.meta()["target"] == "Mamba"


def test_triage_during_a_trace_is_kept(folder: Folder, outside: Outside) -> None:
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.references["k1"] = [REFERENCE1]
    outside.meanwhile("k2", lambda: folder.store("set", "r1", "--decision", "maybe"))
    _ = folder.run("trace")
    assert folder.papers()["r1"]["decision"] == "maybe"


def test_a_run_that_dies_is_resumed(folder: Folder, outside: Outside) -> None:
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.fails("k2", MemoryError)
    with pytest.raises(MemoryError):
        _ = folder.run("trace")
    outside.recovers()
    done = folder.run("trace")
    assert "trace done (round 1): 2 source(s) traced" in done.out
    assert "2 refs/cites seen, 2 new papers, 2 new edges" in done.out


def test_a_source_merged_into_another_during_the_trace_counts_for_that_one(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.meanwhile("k2", lambda: folder.store("merge", "k1", "k2"))
    done = folder.run("trace")
    assert set(folder.papers()) == {"k1", "r1", "r2"}
    assert folder.edges() == [("k1", "r1"), ("k1", "r2")]
    assert "1 source(s) traced" in done.out
    assert "2 refs/cites seen, 2 new papers, 2 new edges" in done.out


def test_a_run_with_nothing_left_still_closes_the_unfinished_round(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, decision="keep")
    outside.references["k1"] = [REFERENCE1]
    outside.goes_down_for("k1/citations")
    _ = folder.run("trace", code=1)
    _ = folder.run("trace", "--direction", "backward")
    assert "trace_partial" not in folder.meta()
    rows = folder.meta()["traces"]
    rounds = [(row["round"], row["sources"], row["new"]) for row in rows]
    assert rounds == [(1, 1, 1)]


@pytest.mark.parametrize("error", [lambda: URLError("down"), lambda: refusal(504)])
def test_a_title_s2_never_answered_for_does_not_count_as_absent(
    folder: Folder, outside: Outside, error: Callable[[], Exception]
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.fails(MEDUSA, error)
    _ = folder.run("trace", "--direction", "backward", code=1)
    outside.recovers()
    _ = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("k1", "me")]


@pytest.mark.parametrize(
    "error",
    [lambda: URLError("down"), lambda: refusal(503), lambda: IncompleteRead(b"")],
)
def test_a_source_arxiv_does_not_answer_for_is_traced_and_can_be_asked_again(
    folder: Folder, outside: Outside, error: Callable[[], Exception]
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.fails(PAGE, error)
    done = folder.run("trace")
    assert "arXiv did not answer for 1 source(s)" in done.out
    assert "SpecLA" in done.out
    # A round without a new keep ends the search, whether or not arXiv is up.
    assert "converging, stalled: 1/2" in folder.store("stats").out

    script, survey, *flags = shlex.split(done.out.partition("`")[2].partition("`")[0])
    assert (script, survey) == ("trace.py", str(folder.dir))
    again = folder.run("trace", *flags)
    assert "0 source(s) traced before" in again.out
    assert "No round recorded" in again.out
    assert "reads the same answers" not in again.out
    assert f"`{shlex.join([script, survey, *flags])}`" in again.out
    # Nobody looked, so it is no second round without a new keep.
    assert "converging, stalled: 1/2" in folder.store("stats").out

    outside.recovers()
    done = folder.run("trace", *flags)
    assert "arXiv did not answer" not in done.out
    assert folder.edges() == [("k1", "me")]


def test_what_arxiv_answers_at_last_is_evidence_even_without_a_new_paper(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    folder.enter(record("me", MEDUSA), decision="discard")
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.fails(PAGE, lambda: URLError("down"))
    _ = folder.run("trace")
    outside.recovers()
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    done = folder.run("trace", "--direction", "backward", "--force", "--from", "k1")
    assert "trace done (round 2): 1 source(s) traced" in done.out
    assert folder.edges() == [("k1", "me")]


def test_arxiv_without_an_answer_is_still_reported_when_the_round_resumes(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, KEEP2, decision="keep")
    outside.fails(PAGE, lambda: URLError("down"))
    outside.goes_down_for("k2")
    done = folder.run("trace", "--direction", "backward", code=1)
    assert "round 1 is unfinished: 0 source(s) traced so far" in done.out
    assert "arXiv did not answer for 1 source(s)" in done.out

    outside.recovers()
    done = folder.run("trace", "--direction", "backward")
    assert "arXiv did not answer for 1 source(s)" in done.out
    assert "SpecLA" in done.out
    assert "--force --from k1`" in done.out
    (row,) = folder.meta()["traces"]
    assert (row["sources"], row["no_refs"], row["arxiv_recovered"]) == (1, 2, 0)


def test_a_resumed_round_in_which_nobody_answered_is_closed_and_not_counted(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, KEEP2, decision="keep")
    outside.fails(PAGE, lambda: URLError("down"))
    outside.goes_down_for("k2")
    _ = folder.run("trace", "--direction", "backward", code=1)
    _ = folder.store("set", "k2", "--decision", "discard")
    done = folder.run("trace", "--direction", "backward")
    assert "No round recorded" in done.out
    assert "arXiv did not answer for 1 source(s)" in done.out
    assert folder.meta()["traces"] == []
    outside.recovers()  # and k1 can be asked for at once
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    _ = folder.run("trace", "--direction", "backward", "--force", "--from", "k1")
    assert folder.edges() == [("k1", "me")]


def test_a_source_s2_no_longer_has_does_not_block_the_others(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, decision="keep")
    outside.fails("k1", lambda: refusal(404))
    outside.references["k2"] = [REFERENCE2]
    done = folder.run("trace")
    assert "S2 has no such paper" in done.err
    assert folder.edges() == [("k2", "r2")]
    assert len(folder.meta()["traces"]) == 1


def test_a_page_without_arxiv_html_is_no_failure(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    done = folder.run("trace")
    assert PAGE in outside.asked
    assert "still without backward edges: SpecLA" in done.out
    assert "arXiv did not answer" not in done.out


def test_half_a_page_left_by_an_older_run_is_fetched_again(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, decision="keep")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    half = BIBLIOGRAPHY[: BIBLIOGRAPHY.index("</li>") + 5]
    page = folder.dir / ".cache" / "arxiv-html-2607.16673.html"
    _ = page.write_text(half, encoding="utf-8")
    _ = folder.run("trace")
    assert folder.edges() == [("k1", "me")]
    assert page.read_text(encoding="utf-8") == BIBLIOGRAPHY
