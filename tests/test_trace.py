from __future__ import annotations

from http.client import IncompleteRead
from typing import TYPE_CHECKING
from urllib.error import URLError

import pytest

from tests.support import Folder, Outside, commands_in, record, refusal

if TYPE_CHECKING:
    from collections.abc import Callable


KEEP1 = record("k1", "Keep paper number one with title")
KEEP2 = record("k2", "Keep paper number two with title")
# With so many links it is asked for by itself, after the papers before it.
LARGE2 = {**KEEP2, "referenceCount": 1500, "citationCount": 1500}
REFERENCE1 = record("r1", "Some referenced work with a title")
REFERENCE2 = record("r2", "Another referenced work with a title")
CITING = record("c1", "A citing work with quite a long title")


def test_a_round_goes_from_grade_4_and_up_to_what_they_cite_and_who_cites_them(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    folder.enter(KEEP2, grade=3)
    outside.references["k1"] = [REFERENCE1, KEEP2]
    outside.citations["k1"] = [CITING]
    done = folder.run("trace")
    assert "3 citing or cited papers seen, 2 of them new; 3 new citations" in done.out
    assert folder.edges() == [("c1", "k1"), ("k1", "k2"), ("k1", "r1")]
    found = {pid: p["discovered_via"] for pid, p in folder.papers().items()}
    assert (found["r1"], found["c1"]) == ("ref_of:k1", "cited_by:k1")
    assert folder.meta()["traces"] == [
        {
            "round": 1,
            "direction": "both",
            "picked": 0,
            "sources": 1,
            "skipped": 0,
            "hub_skipped": 0,
            "discovered": 3,
            "new": 2,
            "edges_added": 3,
        }
    ]
    assert "round 1: 1 paper(s) traced, 0 already traced" in done.out
    assert "search: not known yet: 2 paper(s) wait to be judged" in done.out
    assert commands_in(done.out) == [["show", str(folder.dir), "frontier"]]


def test_more_links_than_one_page_holds_are_all_read(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    outside.citations["k1"] = [
        record(f"c{i}", f"Citing work with the number {i}") for i in range(1500)
    ]
    _ = folder.run("trace", "--direction", "forward", "--limit", "1200")
    assert folder.meta()["traces"][0]["discovered"] == 1200


def test_a_direction_and_a_limit_bound_what_is_asked(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    outside.references["k1"] = [REFERENCE1, REFERENCE2]
    outside.citations["k1"] = [CITING, KEEP2]
    _ = folder.run("trace", "--direction", "backward", "--limit", 1)
    assert folder.edges() == [("k1", "r1")]
    _ = folder.run("trace", "--direction", "forward", "--limit", 1)
    assert folder.edges() == [("c1", "k1"), ("k1", "r1")]


def test_a_later_round_goes_on_from_the_new_papers(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    _ = folder.run("trace")
    folder.enter(KEEP2, grade=4)
    before = len(outside.asked)
    done = folder.run("trace")
    assert "round 2: 1 paper(s) traced, 1 already traced" in done.out
    assert folder.meta()["traces"][1]["skipped"] == 1
    assert all("/paper/k2/" in address for address in outside.asked[before:])


def test_sources_can_be_named_by_the_start_of_their_id(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(record("aaaa1", "One source"), record("bbbb1", "Another source"))
    outside.references["aaaa1"] = [REFERENCE1]
    done = folder.run("trace", "--from", "aaaa", "zz", code=1)
    assert "no paper of the survey has the id 'zz'" in done.err
    assert outside.asked == []
    _ = folder.run("trace", "--from", "aaaa", "--direction", "backward")
    assert folder.edges() == [("aaaa1", "r1")]


def test_there_must_be_something_to_trace(folder: Folder) -> None:
    done = folder.run("trace", code=1)
    assert "nothing to trace: no paper of grade 4 and up yet" in done.err


def test_an_edge_is_recorded_once_and_never_to_itself(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, grade=4)
    outside.references["k1"] = [KEEP1, KEEP2, REFERENCE1]
    outside.citations["k2"] = [KEEP1]
    assert "2 new citations" in folder.run("trace").out
    _ = folder.run("trace", "--from", "k1", "k2")
    assert folder.edges() == [("k1", "k2"), ("k1", "r1")]


def test_edges_name_the_paper_a_duplicate_record_folded_into(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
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
    folder.enter(SPECLA, grade=4)
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    hydra = record("hy", "Hydra: Sequentially-Dependent Draft Heads")
    outside.papers["ARXIV:2402.05109"] = hydra
    outside.titles[MEDUSA] = record("me", MEDUSA.title())
    outside.titles[WORKSHOP] = record("zz", "A wrong match S2 guessed for it")
    outside.titles["Switch"] = record("sw", "Switch")  # too short to tell papers apart
    done = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("k1", "hy"), ("k1", "me")]
    assert folder.papers()["hy"]["discovered_via"] == "arxiv_ref_of:k1"
    assert "S2 has no reference list for 1 of the traced papers" in done.out
    assert "Crossref had 0 and arXiv had 1\n" in done.out


def test_an_entry_that_the_survey_has_by_title_is_not_asked_for(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    folder.enter(record("me", MEDUSA.upper()), record("sw", "Switch"))
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    done = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("k1", "me")]
    assert "1 citing or cited papers seen, 0 of them new; 1 new citations" in done.out
    assert "Crossref had 0 and arXiv had 1\n" in done.out
    (searched,) = [a for a in outside.asked if "/search/match" in a]
    assert "workshop" in searched


def test_an_arxiv_page_is_fetched_politely_and_once(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    _ = folder.run("trace", "--direction", "backward")
    assert 3 in outside.waits
    _ = folder.run("trace", "--direction", "backward", "--from", "k1")
    assert outside.asked.count(PAGE) == 1


def test_a_page_without_a_bibliography_may_have_one_next_time(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    outside.pages["2607.16673"] = "<html>No references yet</html>"
    _ = folder.run("trace", "--direction", "backward")
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    _ = folder.run("trace", "--direction", "backward", "--from", "k1")
    assert folder.edges() == [("k1", "me")]


def test_a_source_without_a_bibliography_is_reported(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, record("k2", "A keep paper without an arXiv id"), grade=4)
    done = folder.run("trace", "--direction", "backward")
    assert "S2 has no reference list for 2 of the traced papers" in done.out
    assert "Crossref had 0 and arXiv had 0\n" in done.out
    without = "A keep paper without an arXiv id"
    assert f"at what 2 cite ({SPECLA['title']}; {without}): only searches" in done.out
    assert [a for a in outside.asked if a.startswith("arxiv.org")] == [PAGE]


def test_a_source_with_references_needs_no_arxiv_page(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    outside.references["k1"] = [REFERENCE1]
    done = folder.run("trace", "--direction", "backward")
    assert PAGE not in outside.asked
    assert "no S2 references" not in done.out


# -- many papers at once -------------------------------------------------------------
@pytest.fixture
def field(folder: Folder, outside: Outside) -> Folder:
    """Papers to trace of every kind there is."""
    folder.enter(
        record("k1", "Paper number one, cited by few"),
        record("k2", "Paper number two, tied to the first"),
        record("k3", "Paper number three, with many citers", cites=1200),
        record("k4", "Paper number four, gone from S2"),
        {**SPECLA, "paperId": "k5"},
        record("k6", "A hub", cites=9000),
        grade=4,
    )
    unnamed = {**record("", "A link S2 has no paper for"), "paperId": None}
    outside.references = {
        "k1": [REFERENCE1, unnamed, REFERENCE2],
        "k2": [REFERENCE2, KEEP1],
        "k3": [KEEP2],
        "k6": [record("r9", "What only the hub cites")],
    }
    outside.citations = {
        "k1": [CITING, KEEP2],
        "k3": [record(f"c{i}", f"Citing work number {i}") for i in range(1200)],
        "k5": [CITING],
    }
    outside.fails("k4", lambda: refusal(404))
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.papers["ARXIV:2402.05109"] = record("hy", "Hydra")
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.titles[WORKSHOP] = record("zz", "A wrong match S2 guessed for it")
    return folder


def test_a_trace_enters_what_s2_has_of_each_paper(field: Folder) -> None:
    done = field.run("trace")
    many = [f"c{i}" for i in range(1000)]  # as many as the limit allows
    assert field.edges() == sorted(
        [
            *[("k1", "r1"), ("k1", "r2"), ("c1", "k1"), ("k2", "k1")],
            *[("k2", "r2"), ("k3", "k2"), *((pid, "k3") for pid in many)],
            *[("k5", "hy"), ("k5", "me"), ("c1", "k5")],
        ]
    )
    # Which paper brought another in goes by the order of the sources.
    via = {pid: p["discovered_via"] for pid, p in field.papers().items()}
    found = {pid: how for pid, how in via.items() if how != "search:q"}
    assert found == {
        **dict.fromkeys(many, "cited_by:k3"),
        "r1": "ref_of:k1",
        "r2": "ref_of:k1",
        "c1": "cited_by:k1",
        "hy": "arxiv_ref_of:k5",
        "me": "arxiv_ref_of:k5",
    }
    (row,) = field.meta()["traces"]
    assert (row["sources"], row["hub_skipped"]) == (5, 1)
    assert "no reference list for 2 of the traced papers" in done.out
    assert (row["discovered"], row["new"], row["edges_added"]) == (1010, 1004, 1009)
    assert [ln for ln in done.err.splitlines() if ln.startswith("  [")] == [
        "  [1/6] Paper number one, cited by few  (backward+forward)",
        "  [2/6] Paper number two, tied to the first  (backward+forward)",
        "  [3/6] Paper number three, with many citers  (backward+forward)",
        "  [4/6] Paper number four, gone from S2  (backward+forward)",
        f"  [5/6] {str(SPECLA['title'])[:60]}  (backward+forward)",
        "  [6/6] skipped, as 9000 papers cite it: A hub  (name it to trace it: k6)",
    ]


def test_many_papers_are_traced_with_a_request_for_each_way(
    folder: Folder, outside: Outside
) -> None:
    pids = [f"k{i}" for i in range(49)]
    folder.enter(*(record(pid, f"Paper to trace {pid}") for pid in pids), grade=4)
    outside.references = {pid: [record(f"r-{pid}", f"R {pid}")] for pid in pids}
    outside.citations = {pid: [record(f"c-{pid}", f"C {pid}")] for pid in pids}
    _ = folder.run("trace")
    assert len(outside.asked) == 2
    assert len(folder.edges()) == 98


def test_tracing_some_of_the_papers_again_asks_nothing(
    field: Folder, outside: Outside
) -> None:
    _ = field.run("trace")
    before = len(outside.asked)
    _ = field.run("trace", "--from", "k3", "k2")
    _ = field.run("trace", "--from", "k5", "--direction", "backward")
    assert len(outside.asked) == before


# -- what counts as a round ----------------------------------------------------------
def test_a_run_that_traces_nothing_records_no_round(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace", "--direction", "backward")
    done = folder.run("trace", "--direction", "backward")
    assert "1 paper(s) traced before, 0 hub(s) skipped" in done.out
    assert "No round recorded" in done.out
    assert len(folder.meta()["traces"]) == 1


def test_tracing_a_paper_again_is_a_round_only_when_it_finds_something(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace")
    _ = folder.judge("r1 1")
    # S2 is not even asked: the answers are in the folder.
    done = folder.run("trace", "--from", "k1")
    assert "1 paper(s) traced before, 0 hub(s) skipped" in done.out
    assert "No round recorded" in done.out
    assert "Tracing a paper again reads the same answers" in done.out
    outside.references["k1"] = [REFERENCE1, REFERENCE2]
    for answer in (folder.dir / ".cache").glob("*.json"):
        answer.unlink()
    assert "round 2: 1 paper(s)" in folder.run("trace", "--from", "k1").out
    assert folder.meta()["traces"][1]["new"] == 1


def test_a_hub_is_skipped_and_not_left_pending(folder: Folder) -> None:
    folder.looked_wide()
    folder.enter(record("k1", "A paper everyone cites", cites=9000), grade=4)
    folder.set_meta(traces=[{"round": 1, "sources": 5}])
    done = folder.run("trace", "--max-cite", "400")
    assert "skipped, as 9000 papers cite it" in done.err
    assert "(name it to trace it: k1)" in done.err
    assert folder.papers()["k1"]["hub_skipped"] == 9000
    # It counts once it is all there is, as no citation was followed without it.
    status = folder.run("status").out
    assert "not saturated: very many papers cite each one of grade 4 and up" in status
    assert commands_in(status) == [["trace", str(folder.dir), "--from", "k1"]]
    _ = folder.run("trace", "--from", "k1")
    assert "none is left to trace" in folder.run("status").out


def test_a_round_beside_a_hub_says_that_it_skipped_one(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, record("k2", "A hub", cites=5001), grade=4)
    folder.enter(record("k3", "No hub yet", cites=5000), grade=4)
    outside.references["k1"] = [REFERENCE1]
    done = folder.run("trace")
    assert (
        "2 paper(s) traced, 0 already traced, 1 hub(s) skipped (>5000 cites)"
        in done.out
    )
    assert folder.meta()["traces"][0]["hub_skipped"] == 1


@pytest.mark.parametrize("flags", [("--from", "k1"), ("--max-cite", 9000)])
def test_a_hub_can_be_traced_all_the_same(
    folder: Folder, outside: Outside, flags: tuple[object, ...]
) -> None:
    folder.enter(record("k1", "A paper everyone cites", cites=9000), grade=4)
    outside.references["k1"] = [REFERENCE1]
    _ = folder.run("trace", *flags)
    assert folder.edges() == [("k1", "r1")]


# -- S2 stops answering part-way: the next run goes on with the same round -----------
@pytest.fixture
def interrupted(folder: Folder, outside: Outside) -> Folder:
    """Two papers to trace, and S2 answering for the first only."""
    folder.enter(KEEP1, LARGE2, grade=4)
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.goes_down_for("k2")
    return folder


def test_an_interrupted_round_resumes(interrupted: Folder, outside: Outside) -> None:
    folder = interrupted
    outside.citations["k1"] = [CITING]
    done = folder.run("trace", code=1)
    assert "round 1 is unfinished: 1 paper(s) traced so far" in done.out
    assert commands_in(done.err) == [["trace", str(folder.dir)]]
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


def test_a_resume_of_named_papers_counts_each_once(
    interrupted: Folder, outside: Outside
) -> None:
    flags = ("--from", "k1", "k2", "--direction", "backward")
    _ = interrupted.run("trace", *flags, code=1)
    outside.recovers()
    _ = interrupted.run("trace", *flags)
    (row,) = interrupted.meta()["traces"]
    assert (row["sources"], row["discovered"], row["new"]) == (2, 2, 2)


def test_a_resume_in_more_directions_keeps_the_round_straight(
    interrupted: Folder, outside: Outside
) -> None:
    _ = interrupted.run("trace", "--direction", "backward", code=1)
    outside.recovers()
    _ = interrupted.run("trace")
    (row,) = interrupted.meta()["traces"]
    assert (row["sources"], row["skipped"], row["discovered"]) == (2, 0, 2)


def test_a_stop_during_a_bibliography_keeps_the_papers_before_it(
    folder: Folder, outside: Outside
) -> None:
    folder.enter({**KEEP1, "paperId": "a1"}, SPECLA, grade=4)
    # What the first brings in is known by its title when the second names it.
    outside.references["a1"] = [record("me", MEDUSA)]
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.goes_down_for(WORKSHOP)
    done = folder.run("trace", "--direction", "backward", code=1)
    assert "round 1 is unfinished: 1 paper(s) traced so far" in done.out
    assert folder.edges() == [("a1", "me")]
    assert not any("Medusa" in address for address in outside.asked)
    outside.recovers()
    _ = folder.run("trace", "--direction", "backward")
    assert folder.edges() == [("a1", "me"), ("k1", "me")]


def test_a_stop_keeps_what_s2_had_answered_for_papers_not_yet_entered(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, grade=4)
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.citations["k2"] = [CITING]
    outside.goes_down_for("k1/citations")
    _ = folder.run("trace", code=1)
    assert folder.edges() == [("k1", "r1")]
    outside.recovers()
    before = len(outside.asked)
    done = folder.run("trace")
    # Only for the citations of both: the references came in the first run.
    assert len(outside.asked) == before + 1
    assert folder.edges() == [("c1", "k2"), ("k1", "r1"), ("k2", "r2")]
    assert "round 1: 2 paper(s) traced" in done.out


def test_a_change_of_the_survey_during_a_trace_is_kept(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
    outside.meanwhile("k1", lambda: folder.run("init", "--target", "Qwen"))
    _ = folder.run("trace")
    assert folder.meta()["target"] == "Qwen"
    folder.enter(KEEP2, grade=4)
    outside.goes_down_for("k2/citations")
    outside.meanwhile("k2", lambda: folder.run("init", "--target", "Mamba"))
    _ = folder.run("trace", code=1)
    assert folder.meta()["target"] == "Mamba"


def test_triage_during_a_trace_is_kept(folder: Folder, outside: Outside) -> None:
    folder.enter(KEEP1, LARGE2, grade=4)
    outside.references["k1"] = [REFERENCE1]
    outside.meanwhile("k2", lambda: folder.judge("r1 3"))
    _ = folder.run("trace")
    assert folder.papers()["r1"]["grade"] == 3


def test_a_run_that_dies_is_resumed(folder: Folder, outside: Outside) -> None:
    folder.enter(KEEP1, LARGE2, grade=4)
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.fails("k2", MemoryError)
    with pytest.raises(MemoryError):
        _ = folder.run("trace")
    outside.recovers()
    done = folder.run("trace")
    assert "round 1: 2 paper(s) traced" in done.out
    assert "2 citing or cited papers seen, 2 of them new; 2 new citations" in done.out


def test_a_source_merged_into_another_during_the_trace_counts_for_that_one(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, LARGE2, grade=4)
    outside.references = {"k1": [REFERENCE1], "k2": [REFERENCE2]}
    outside.meanwhile("k2", lambda: folder.run("merge", "k1", "k2"))
    done = folder.run("trace")
    assert set(folder.papers()) == {"k1", "r1", "r2"}
    assert folder.edges() == [("k1", "r1"), ("k1", "r2")]
    assert "1 paper(s) traced" in done.out
    assert "2 citing or cited papers seen, 2 of them new; 2 new citations" in done.out


def test_two_sources_that_become_one_have_one_reference_list_missing(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, LARGE2, grade=4)
    outside.fails(PAGE, lambda: URLError("down"))
    outside.meanwhile(PAGE, lambda: folder.run("merge", "k1", "k2"))
    done = folder.run("trace", "--direction", "backward")
    assert "S2 has no reference list for 1 of the traced papers" in done.out
    assert "Crossref had 0 and arXiv had 0\n" in done.out
    assert "no reference list for 1, and Crossref or arXiv" in folder.run("status").out
    outside.recovers()
    _ = folder.run("trace", "--direction", "backward", "--from", "k1")
    status = folder.run("status").out
    assert "1 have no reference list" in status


def test_a_run_with_nothing_left_still_closes_the_unfinished_round(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, grade=4)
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
    folder.enter(SPECLA, grade=4)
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
    folder.looked_wide()
    folder.enter(SPECLA, grade=4)
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.fails(PAGE, error)
    done = folder.run("trace")
    assert "arXiv did not answer for 1 paper(s)" in done.out
    assert "nobody looked at" not in done.out
    status = folder.run("status").out
    assert "round 1, from 1 paper(s): 0\n" in status
    assert (
        "; S2 has no reference list for 1, and Crossref or arXiv did not answer\n"
        in status
    )
    assert "have no reference list" not in status
    assert "SpecLA" in done.out
    # Nothing is left to trace, whether or not arXiv is up.
    assert "none is left to trace" in folder.run("status").out

    command, *_ = commands_in(done.out)
    name, survey, *flags = command
    assert (name, survey) == ("trace", str(folder.dir))
    again = folder.run("trace", *flags)
    assert "1 paper(s) traced before" in again.out
    assert "No round recorded" in again.out
    assert "reads the same answers" not in again.out
    assert commands_in(again.out)[0] == command
    assert len(folder.meta()["traces"]) == 1

    outside.recovers()
    done = folder.run("trace", *flags)
    assert "arXiv did not answer" not in done.out
    assert folder.edges() == [("k1", "me")]
    # What was looked at in the end does not count as lost.
    status = folder.run("status").out
    assert "have no reference list" not in status
    assert "arXiv did not answer" not in status


@pytest.mark.parametrize("way", ["both", "backward"])
def test_a_source_that_arxiv_has_nothing_for_in_the_end_is_lost(
    folder: Folder, outside: Outside, way: str
) -> None:
    folder.enter(SPECLA, grade=4)
    folder.enter(record("k2", "One that is not on arXiv"), grade=4)
    outside.fails(PAGE, lambda: URLError("down"))
    command, *_ = commands_in(folder.run("trace", "--direction", way).out)
    outside.recovers()
    outside.pages["2607.16673"] = "<html>no bibliography</html>"
    assert "No round recorded" in folder.run("trace", *command[2:]).out
    status = folder.run("status").out
    assert "2 have no reference list" in status
    assert f"cite ({SPECLA['title']}; One that is not on arXiv)\n" in status


def test_a_paper_counts_once_among_those_without_a_reference_list(
    folder: Folder,
) -> None:
    again = record("k2", "The same under another name")
    folder.enter(SPECLA, again, grade=4)
    _ = folder.run("trace")
    said = "have no reference list, so nobody looked at what they cite"
    _ = folder.run("merge", "k1", "k2")
    status = folder.run("status").out
    assert f"1 {said} ({SPECLA['title']})\n" in status


def test_a_reference_list_that_turns_up_is_no_longer_missing(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    _ = folder.run("trace")
    assert "have no reference list" in folder.run("status").out
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    _ = folder.run("trace", "--from", "k1")
    assert folder.edges() == [("k1", "me")]
    assert "have no reference list" not in folder.run("status").out


def test_a_paper_keeps_its_reference_list_when_none_comes_back(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    outside.references["k1"] = [REFERENCE2]
    _ = folder.run("trace")
    outside.references.clear()
    _ = folder.run("trace", "--from", "k1")
    assert "have no reference list" not in folder.run("status").out


def test_a_source_whose_better_record_turns_up_in_its_trace_is_traced_again(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP2, grade=4)
    better = {**KEEP2, "paperId": "k9", "referenceCount": 9}
    outside.references["k2"] = [better, REFERENCE2]
    outside.references["k9"] = [REFERENCE1]
    _ = folder.run("trace", "--direction", "backward")
    ids = {REFERENCE1["paperId"], REFERENCE2["paperId"]}
    assert folder.edges() == [("k9", REFERENCE2["paperId"])]
    assert folder.papers()["k9"]["aliases"] == ["k2"]
    _ = folder.run("trace", "--direction", "backward")
    assert set(folder.edges()) == {("k9", pid) for pid in ids}


def test_only_what_s2_was_asked_about_counts_as_traced(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP2, grade=4)
    better = {**KEEP2, "paperId": "k9", "referenceCount": 9}
    outside.references["k2"] = [better]
    outside.citations["k9"] = [REFERENCE1]
    _ = folder.run("trace")  # k9 is the node by the time S2 says who cites k2
    assert folder.edges() == []
    _ = folder.run("trace")
    assert folder.edges() == [(REFERENCE1["paperId"], "k9")]


def test_a_preprint_found_before_the_copy_is_answered_for_is_still_traced(
    folder: Folder, outside: Outside
) -> None:
    copy = {**KEEP2, "referenceCount": 0}
    folder.enter(record("a1", "First in the round"), copy, grade=4)
    outside.references["a1"] = [{**KEEP2, "paperId": "k9", "referenceCount": 9}]
    outside.references["k9"] = [REFERENCE1]
    _ = folder.run("trace")  # nobody has a list for the copy, which is told last
    _ = folder.run("trace")
    assert ("k9", REFERENCE1["paperId"]) in folder.edges()


def test_a_record_merged_into_is_traced_itself(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP2, grade=4, traced_back=True, traced_fwd=True)
    folder.enter(record("k9", "The same under another title"))
    outside.references["k9"] = [REFERENCE1]
    _ = folder.run("merge", "k9", "k2")
    _ = folder.run("trace")
    assert folder.edges() == [("k9", REFERENCE1["paperId"])]


def test_one_reference_list_is_enough_for_two_records_of_a_work(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, KEEP2, grade=4)
    outside.references["k2"] = [REFERENCE2]
    _ = folder.run("trace")
    assert "1 have no" in folder.run("status").out
    _ = folder.run("merge", "k1", "k2")
    assert "have no reference list" not in folder.run("status").out


def test_a_reference_list_stays_known_through_two_merges(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP2, grade=4)
    outside.references["k2"] = [REFERENCE2]
    _ = folder.run("trace")
    folder.enter(record("k8", "A second title"), record("k9", "A third title"))
    _ = folder.run("merge", "k9", "k2")
    _ = folder.run("merge", "k9", "k8")
    _ = folder.run("trace")  # S2 has none for the record that is kept
    assert "have no reference list" not in folder.run("status").out


def test_what_arxiv_answers_at_last_is_evidence_even_without_a_new_paper(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    folder.enter(record("me", MEDUSA), grade=1)
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.fails(PAGE, lambda: URLError("down"))
    _ = folder.run("trace")
    outside.recovers()
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    done = folder.run("trace", "--direction", "backward", "--from", "k1")
    assert "round 2: 1 paper(s) traced" in done.out
    assert folder.edges() == [("k1", "me")]


def test_arxiv_without_an_answer_is_still_reported_when_the_round_resumes(
    folder: Folder, outside: Outside
) -> None:
    other = record("k2", "Another preprint S2 has no list for", arxiv="2607.00002")
    folder.enter(SPECLA, other, grade=4)
    outside.fails(PAGE, lambda: URLError("down"))
    outside.pages["2607.00002"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    outside.goes_down_for(MEDUSA)
    done = folder.run("trace", "--direction", "backward", code=1)
    assert "round 1 is unfinished: 0 paper(s) traced so far" in done.out

    outside.recovers()
    outside.fails(PAGE, lambda: URLError("down"))
    done = folder.run("trace", "--direction", "backward")
    assert "arXiv did not answer for 1 paper(s)" in done.out
    assert "SpecLA" in done.out
    assert ["--direction", "backward"] in [c[-2:] for c in commands_in(done.out)]
    assert "round 1: 2 paper(s) traced" in done.out
    assert "for 2 of the traced papers" in done.out
    assert "Crossref had 0 and arXiv had 1\n" in done.out


def test_a_resumed_round_in_which_nobody_answered_tells_so_until_someone_does(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, LARGE2, grade=4)
    outside.fails(PAGE, lambda: URLError("down"))
    outside.goes_down_for("k2")
    _ = folder.run("trace", "--direction", "backward", code=1)
    _ = folder.judge("k2 1")
    done = folder.run("trace", "--direction", "backward")
    assert "arXiv did not answer for 1 paper(s)" in done.out
    status = folder.run("status").out
    assert "no reference list for 1, and Crossref or arXiv did not answer" in status
    outside.recovers()  # and k1 can be asked for at once
    outside.pages["2607.16673"] = "<html>no bibliography</html>"
    _ = folder.run("trace", "--direction", "backward", "--from", "k1")
    status = folder.run("status").out
    assert "1 have no reference list" in status


def test_a_source_s2_no_longer_has_does_not_block_the_others(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(KEEP1, KEEP2, grade=4)
    outside.fails("k1", lambda: refusal(404))
    outside.references["k2"] = [REFERENCE2]
    done = folder.run("trace")
    assert "S2 has no such paper" in done.err
    assert folder.edges() == [("k2", "r2")]
    assert len(folder.meta()["traces"]) == 1


def test_a_page_without_arxiv_html_is_no_failure(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    done = folder.run("trace")
    assert PAGE in outside.asked
    assert "nobody looked at what 1 cite" in done.out
    assert "arXiv did not answer" not in done.out


def test_half_a_page_left_by_an_older_run_is_fetched_again(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(SPECLA, grade=4)
    outside.pages["2607.16673"] = BIBLIOGRAPHY
    outside.titles[MEDUSA] = record("me", MEDUSA)
    half = BIBLIOGRAPHY[: BIBLIOGRAPHY.index("</li>") + 5]
    page = folder.dir / ".cache" / "arxiv-html-2607.16673.html"
    _ = page.write_text(half, encoding="utf-8")
    _ = folder.run("trace")
    assert folder.edges() == [("k1", "me")]
    assert page.read_text(encoding="utf-8") == BIBLIOGRAPHY
