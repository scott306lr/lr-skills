from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from paper_survey.s2 import ADDRESS

from tests.support import Folder, Outside, commands_in, record, refusal

if TYPE_CHECKING:
    from tests.support import Record

NEURON = record("m1", "When can one neuron fix repetition loops")
SEEDED = record("a1", "First seeded paper with a long title")


def test_a_query_enters_what_it_finds(folder: Folder, outside: Outside) -> None:
    outside.hits["mixture of experts"] = [SEEDED]
    done = folder.run("seed", "--query", "mixture of experts")
    assert (
        done.out
        == f"""seeded: +1 new papers, 1 found so far
search: not known yet: 1 paper(s) wait to be judged
next: survey.py show {folder.dir} frontier  # lists them
"""
    )
    paper = folder.papers()["a1"]
    assert (paper["title"], paper["grade"]) == (SEEDED["title"], None)
    assert (paper["round"], paper["discovered_via"]) == (0, "search:mixture of experts")
    assert "mixture of experts" in folder.meta()["seed_queries"]


def test_a_paper_is_stored_as_s2_sent_it_with_its_triage_still_open(
    folder: Folder, outside: Outside
) -> None:
    kept: dict[str, object] = {
        "paperId": "a1",
        "title": "A paper",
        "year": 2025,
        "publicationDate": None,
        "venue": "ICML",
        "citationCount": 10,
        "referenceCount": 20,
        "influentialCitationCount": 3,
        "externalIds": {"DOI": "10.1/x"},
        "url": "https://s2/a1",
        "abstract": "Long.",
        "tldr": {"text": "Short."},
    }
    authors = [{"authorId": "1", "name": "Ada Lovelace"}]
    outside.hits["q1"] = [{**kept, "authors": authors, "publicationVenue": {}}]
    _ = folder.run("seed", "--query", "q1")
    (paper,) = folder.papers().values()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", paper["added"])
    assert paper == {
        **kept,
        "authors": ["Ada Lovelace"],
        "grade": None,
        "pass": 0,
        "thread": None,
        "role": "seed",
        "discovered_via": "search:q1",
        "round": 0,
        "after_round": 0,
        "after_search": 1,
        "last_search": 1,
        "by_query": True,
        "added": paper["added"],
    }


def test_a_record_merged_by_hand_does_not_come_back(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(record("a1", "The final title"), record("a2", "A working title"))
    _ = folder.run("merge", "a1", "a2")
    outside.hits["q1"] = [record("a2", "A working title")]
    done = folder.run("seed", "--query", "q1")
    assert "+0 new papers, 1 found so far" in done.out
    assert folder.papers()["a1"]["title"] == "The final title"


def test_seeding_again_keeps_the_triage(folder: Folder, outside: Outside) -> None:
    outside.hits["q1"] = [SEEDED]
    _ = folder.run("seed", "--query", "q1")
    _ = folder.judge("a1 4")
    outside.hits["q2"] = [record("a1", "First seeded paper, retitled")]
    done = folder.run("seed", "--query", "q2")
    assert "+0 new papers, 1 found so far" in done.out
    paper = folder.papers()["a1"]
    assert (paper["title"], paper["grade"]) == ("First seeded paper, retitled", 4)


def test_what_is_done_to_the_survey_while_seeding_is_kept(
    folder: Folder, outside: Outside
) -> None:
    def triage() -> None:
        _ = folder.judge("a1 4")
        _ = folder.run("init", "--thread", "C:Gamma")

    outside.hits = {"q1": [SEEDED], "q2": [record("a2", "Second seeded paper")]}
    outside.meanwhile("q2", triage)
    _ = folder.run("seed", "--query", "q1", "--query", "q2")
    assert folder.papers()["a1"]["grade"] == 4
    assert "a2" in folder.papers()
    assert "C" in folder.meta()["threads"]
    assert folder.meta()["seed_queries"] == ["q1", "q2"]


def test_a_run_that_dies_keeps_the_queries_it_finished(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q1"] = [SEEDED]
    outside.fails("q2", MemoryError)
    with pytest.raises(MemoryError):
        _ = folder.run("seed", "--id", "a9", "--query", "q1", "--query", "q2")
    assert set(folder.papers()) == {"a1"}
    assert folder.meta()["must_include"] == {"a9": None}


def test_two_records_of_one_arxiv_paper_are_one_paper(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q1"] = [
        record("p1", "Fast Thing One For Everybody", arxiv="2401.00001"),
        record("p2", "Fast Thing One (v2 retitled)", arxiv="2401.00001"),
    ]
    done = folder.run("seed", "--query", "q1")
    assert "2 hits, 1 new" in done.err
    papers = folder.papers()
    assert list(papers) == ["p1"]
    assert papers["p1"]["aliases"] == ["p2"]


WORK = "One work that S2 holds two records of"
PREPRINT = {**record("p1", WORK, arxiv="2401.00001"), "referenceCount": 40}
COPY = {**record("c2", WORK, doi="10.1/c", cites=50), "referenceCount": 0}


@pytest.mark.parametrize("found", [[PREPRINT, COPY], [COPY, PREPRINT]])
def test_a_work_goes_by_the_better_record_whichever_came_first(
    folder: Folder, outside: Outside, found: list[Record]
) -> None:
    outside.hits["q1"] = found
    assert "2 hits, 1 new" in folder.run("seed", "--query", "q1").err
    ((pid, paper),) = folder.papers().items()
    assert (pid, paper["aliases"]) == ("p1", ["c2"])


def test_a_better_record_takes_over_what_is_known_of_the_work(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(COPY, grade=4, thread="A", traced_back=True, traced_fwd=True)
    folder.enter(record("k1", "Another paper"), grade=1)
    folder.cite(("k1", "c2"))
    outside.hits = {"q1": [PREPRINT], "q2": [COPY]}
    done = folder.run("seed", "--query", "q1", "--query", "q2")
    assert "+0 new papers" in done.out
    paper = folder.papers()["p1"]
    assert (paper["grade"], paper["thread"], paper["aliases"]) == (4, "A", ["c2"])
    assert folder.edges() == [("k1", "p1")]
    outside.references["p1"] = [record("r1", "What only this record cites")]
    _ = folder.run("trace")
    assert ("p1", "r1") in folder.edges()


def test_a_work_came_in_by_what_found_it_first(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q1"] = [COPY]
    outside.papers["p1"] = PREPRINT
    _ = folder.run("seed", "--query", "q1")
    _ = folder.run("seed", "--id", "p1")
    ((pid, paper),) = folder.papers().items()
    assert (pid, paper["discovered_via"]) == ("p1", "search:q1")


def test_one_title_under_other_authors_becomes_no_alias(
    folder: Folder, outside: Outside
) -> None:
    theirs = {**COPY, "authors": [{"authorId": "9", "name": "Bibha Bose"}]}
    outside.hits["q1"] = [theirs, PREPRINT]
    _ = folder.run("seed", "--query", "q1")
    assert set(folder.papers()) == {"c2", "p1"}
    assert "but no author in common:\n  p1|" in folder.run("dupes").out


@pytest.mark.parametrize("doi", ["10.48550/arXiv.2401.00001", "10.48550/ARXIV.2401.1"])
def test_the_doi_of_arxiv_is_the_arxiv_id(
    folder: Folder, outside: Outside, doi: str
) -> None:
    arxiv = doi[len("10.48550/arxiv.") :]
    by_doi = {**record("p1", "Before its new name"), "externalIds": {"DOI": doi}}
    folder.enter(by_doi)
    _ = folder.run("note", "p1")
    note = folder.note("p1").read_text(encoding="utf-8")
    assert f"(https://arxiv.org/abs/{arxiv})" in note
    outside.hits["q1"] = [record("p2", "After it", arxiv=arxiv)]
    _ = folder.run("seed", "--query", "q1")
    assert folder.papers()["p1"]["aliases"] == ["p2"]


def test_an_arxiv_id_marks_a_paper_before_a_doi_and_that_before_a_title(
    folder: Folder, outside: Outside
) -> None:
    title = "One long title that two records share"
    doi = {"DOI": "10.1/x"}
    folder.enter(
        record("by-title", title),
        {**record("by-doi", "Another"), "externalIds": doi},
        record("by-arxiv", "A third", arxiv="2401.1"),
    )
    outside.hits["q1"] = [
        {**record("s1", title), "externalIds": {**doi, "ArXiv": "2401.1"}},
        {**record("s2", title), "externalIds": doi},
        record("s3", title),
    ]
    _ = folder.run("seed", "--query", "q1")
    held = {pid: paper.get("aliases") for pid, paper in folder.papers().items()}
    assert held == {"by-title": ["s3"], "by-doi": ["s2"], "by-arxiv": ["s1"]}


def test_a_long_title_and_year_mark_one_paper_but_a_short_title_does_not(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q1"] = [
        record("p1", "Harder Tasks Need More Experts: Dynamic Routing"),
        record("p2", "Harder tasks need more experts - dynamic routing"),
        record("s1", "Mixture-of-Experts"),
        record("s2", "Mixture of Experts"),
    ]
    _ = folder.run("seed", "--query", "q1")
    assert set(folder.papers()) == {"p1", "s1", "s2"}


def test_an_id_records_the_paper_and_names_one_s2_lacks(
    folder: Folder, outside: Outside
) -> None:
    outside.papers["ARXIV:2606.13705"] = NEURON
    done = folder.run("seed", "--id", "2606.13705", "--id", "2601.22484")
    assert "not in S2: 2601.22484" in done.out
    assert folder.meta()["must_include"] == {"2606.13705": "m1", "2601.22484": None}
    assert "m1" in folder.papers()


def test_a_search_can_be_narrowed_to_years(folder: Folder, outside: Outside) -> None:
    outside.hits["q1"] = [SEEDED]
    _ = folder.run("init", "--years", "2019-")
    _ = folder.run("seed", "--query", "q1", "--limit", 7)
    (address,) = outside.asked
    assert "&limit=7&" in address
    assert address.endswith("&year=2019-")


def test_a_query_or_an_id_is_needed(folder: Folder) -> None:
    done = folder.run("seed", code=2)
    assert "give at least one --query, --terms, --id or --title" in done.err


# -- S2 stops answering part-way: what is done is kept, and the same again goes on ---
def test_a_stopped_run_goes_on_when_it_is_started_again(
    folder: Folder, outside: Outside
) -> None:
    outside.hits = {"q1": [SEEDED], "q3": [record("a3", "Third seeded paper")]}
    outside.papers["ARXIV:2606.13705"] = NEURON
    outside.goes_down_for("q2")
    queries = ("--query", "q1", "--query", "q2", "--query", "q3")
    flags = ("--id", "2606.13705", *queries)
    done = folder.run("seed", *flags, code=1)
    assert "stopped: " in done.err
    assert set(folder.papers()) == {"m1", "a1"}
    assert folder.meta()["seed_queries"] == ["q1"]

    outside.recovers()
    outside.hits["q2"] = [record("a2", "Second seeded paper")]
    ((command, survey, *again),) = commands_in(done.err)
    assert (command, survey) == ("seed", str(folder.dir))
    before = len(outside.asked)
    assert "+2 new papers, 4 found so far" in folder.run("seed", *again).out
    # What was done is not asked for again.
    assert ["q2" in outside.asked[before], len(outside.asked)] == [True, before + 2]
    assert folder.meta()["seed_queries"] == ["q1", "q2", "q3"]


def test_a_run_stopped_on_an_id_does_not_go_on_to_the_queries(
    folder: Folder, outside: Outside
) -> None:
    outside.goes_down_for("ARXIV:2606.13705")
    _ = folder.run("seed", "--id", "2606.13705", "--query", "q1", code=1)
    assert not any("q1" in address for address in outside.asked)
    assert "2606.13705" not in folder.meta().get("must_include", {})


def test_a_key_that_s2_rejects_stops_the_run_at_once(
    folder: Folder, outside: Outside
) -> None:
    outside.env["S2_API_KEY"] = "k" * 40
    outside.fails("q1", lambda: refusal(403))
    done = folder.run("seed", "--query", "q1", "--query", "q2", code=1)
    assert "stopped: S2 rejected the API key from $S2_API_KEY" in done.err
    assert not any("q2" in address for address in outside.asked)


def test_a_query_s2_refuses_does_not_block_the_others(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q2"] = [SEEDED]
    outside.fails("q1", lambda: refusal(400))
    done = folder.run("seed", "--query", "q1", "--query", "q2", code=1)
    assert "refused: search 'q1': HTTP 400" in done.err
    assert "a1" in folder.papers()


def test_ids_that_mean_nothing_to_s2_do_not_block_the_queries(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["q1"] = [SEEDED]
    outside.fails(f"{ADDRESS}/paper/batch", lambda: refusal(400))
    done = folder.run("seed", "--id", "not an id", "--query", "q1")
    assert "not in S2: not an id" in done.out
    assert "a1" in folder.papers()


def test_many_ids_are_one_request_and_each_is_asked_for_once(
    folder: Folder, outside: Outside
) -> None:
    ids = [f"2601.0000{i}" for i in range(5)]
    for i in (*ids[:3], ids[4]):
        outside.papers[f"ARXIV:{i}"] = record(f"p{i[-1]}", f"Paper {i}", arxiv=i)
    flags = [flag for i in ids for flag in ("--id", i)]
    done = folder.run("seed", *flags[:-2])
    assert "seeded: +3 new papers" in done.out
    assert f"not in S2: {ids[3]}." in done.out
    assert len(outside.asked) == 1

    outside.papers[f"ARXIV:{ids[3]}"] = record("p3", "Paper that came late")
    assert "seeded: +2 new papers" in folder.run("seed", *flags).out
    assert set(folder.papers()) == {"p0", "p1", "p2", "p3", "p4"}
    assert outside.posted == [f"ARXIV:{i}" for i in ids[3:]]


def test_a_paper_that_another_names_is_looked_up_by_its_title(
    folder: Folder, outside: Outside
) -> None:
    title = str(NEURON["title"])
    outside.titles = {title.upper(): NEURON, "Some other work": NEURON}
    flags = ("--title", title.upper(), "--title", "Some other work")
    done = folder.run("seed", *flags, "--title", "One that S2 lacks")
    assert "seeded: +1 new papers" in done.out
    assert f"{title.upper()!r}: new, {title}\n" in done.err
    assert "'Some other work': S2 has none of this title" in done.err
    assert "'One that S2 lacks': S2 has none of this title" in done.err
    assert folder.listed("frontier") == ["m1"]
    _ = folder.judge("m1 4")
    out = folder.run("status").out
    assert "    1 paper(s) named by id or title: 1\n" in out
    assert "search(es):" not in out
    assert "must-include" not in folder.run("show", "survey").out
    asked = len(outside.asked)
    assert "found before, m1 of grade 4\n" in folder.run("seed", "--title", title).err
    assert len(outside.asked) == asked


def test_a_named_paper_that_was_left_out_is_told_with_its_grade(
    folder: Folder, outside: Outside
) -> None:
    title = str(NEURON["title"])
    folder.enter(NEURON)
    outside.titles = {f"{title}s": NEURON}
    # S2 knows it by a title that differs a little.
    named = ("seed", "--title", title, "--title", f"{title}s")
    before = "found before, m1 without a grade\n"
    assert folder.run(*named).err.count(before) == 2
    _ = folder.run("set-aside", "--early")
    before = "found before, m1 of grade 1, set aside unread\n"
    assert folder.run(*named).err.count(before) == 2


def test_titles_in_another_script_are_told_apart(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(record("a1", "基于BERT的文本分类"))
    outside.titles = {"基于BERT的情感分析": record("b2", "基于BERT的情感分析")}
    assert "+1 new" in folder.run("seed", "--title", "基于BERT的情感分析").out
