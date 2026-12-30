from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, commands_in, record

if TYPE_CHECKING:
    from tests.support import Record


@pytest.fixture
def folder(folder: Folder) -> Folder:
    """A survey with its wide search made, the first on record."""
    folder.looked_wide()
    return folder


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


def search(folder: Folder, query: str, *found: Record, limit: int = 100) -> str:
    """What `seed` says of a search for up to `limit` of these papers."""
    folder.outside.hits[query] = list(found)
    return folder.run("seed", "--query", query, "--limit", limit).out


def known(folder: Folder) -> list[Record]:
    """Twenty papers worth tracing, all of them traced. When new searches return 10 of
    them and no other, the search is done."""
    papers = [record(f"on{n}", f"On the question {n}") for n in range(20)]
    folder.enter(*papers, grade=4, **TRACED)
    return papers


def off_topic(folder: Folder, count: int) -> list[Record]:
    """So many papers that someone read and left out."""
    papers = [record(f"off{n}", f"Cucumbers {n}") for n in range(count)]
    folder.enter(*papers, grade=1)
    return papers


def test_status_counts_the_papers(frontier: Folder) -> None:
    frontier.enter(KEEP, grade=4)
    out = frontier.run("status").out
    assert "papers: 4   citations: 0   to judge: 3" in out
    assert "grades: 1 of grade 4, 3 without a grade\n" in out
    assert "in the survey, from grade 3 up: 1 at pass 1\n" in out
    assert "never read, even by title: 0 of 4 papers" in out


def test_status_counts_the_papers_of_each_thread(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, thread="A")
    folder.enter(record("k2", "One more case"), grade=3, thread="A")
    folder.enter(record("d1", "Left out"), grade=2, thread="B")
    folder.enter(record("k3", "Without a thread"), grade=3)
    # The thread that nobody found a paper for is the one to see.
    rows = """\
  threads, each with its papers in the survey:
    A Alpha: 2, of them 1 of grade 4 and up
    B Beta: none
    on no thread: 1
"""
    assert rows in folder.run("status").out


def test_a_survey_may_have_no_threads_yet(folder: Folder) -> None:
    folder.set_meta(threads={})
    assert "threads, each" not in folder.run("status").out
    folder.enter(KEEP, grade=4)
    rows = "  threads, each with its papers in the survey:\n    on no thread: 1\n"
    assert rows in folder.run("status").out


def test_a_search_is_saturated_once_new_searches_find_only_what_is_known(
    folder: Folder,
) -> None:
    papers = known(folder)
    # However many rounds were empty, they all looked in one place.
    out = status_after(folder, 5, 3, 3)
    stands = "search: not saturated: none is left to trace, but since the last new "
    stands += "paper of grade 4 and up new searches found 0 of the 20 known ones again"
    assert f"{stands}, and it takes 10\n" in out
    assert f"next: survey.py seed {folder.dir} --query ... " in out
    assert "found 9 of the 20" in search(folder, "one", *papers[:9])
    # A paper counts once, however many searches return it.
    assert "found 9 of the 20" in search(folder, "two", *papers[:5])
    out = search(folder, "three", *papers[5:10])
    done = "SATURATED: none is left to trace, and since the last new paper of grade 4"
    done += " and up 3 new search(es) found 10 of the 20 known ones again and no other"
    assert f"{done}\n" in out
    assert f"next: survey.py show {folder.dir} survey " in out


def test_searches_that_miss_the_topic_bring_the_end_no_nearer(folder: Folder) -> None:
    papers = known(folder)
    junk = off_topic(folder, 500)
    for n in range(5):
        out = search(folder, f"cucumbers {n}", *junk[n * 100 :][:100])
        assert "not saturated: none is left to trace" in out
        assert "found 0 of the 20" in out
    assert "found 1 of the 20" in search(folder, "salad", papers[0], *junk)


@pytest.mark.parametrize(("count", "code"), [(4, "not saturated"), (5, "SATURATED")])
def test_a_few_papers_cannot_show_that_none_is_missing(
    folder: Folder, count: int, code: str
) -> None:
    papers = [record(f"on{n}", f"On the question {n}") for n in range(count)]
    folder.enter(*papers, grade=4, **TRACED)
    out = search(folder, "one", *papers)
    assert f"search: {code}: none is left to trace" in out
    few = "found 4 of the 4 known ones again, and so few cannot show that the "
    few += "survey has at least 4 in 5 of all"
    assert (few in out) == (count == 4)


def test_a_search_made_again_is_no_new_one(folder: Folder) -> None:
    papers = known(folder)
    _ = status_after(folder, 5)
    for _ in range(2):
        assert "found 4 of the 20" in search(folder, "one", *papers[:9], limit=4)
    # With a higher limit it looks at those that come after, and not with a lower one.
    assert "found 9 of the 20" in search(folder, "one", *papers[:9])
    _ = search(folder, "one", *papers[:9], limit=5)
    _ = search(folder, "One,", *papers[:9])
    steps = """\
    1 search(es): 20
    round 1, from 5 paper(s): 0
    """
    assert f"{steps}2 search(es): 0\n" in folder.run("status").out
    # It is told all the same when it brings a paper, and only where it was made.
    _ = search(folder, "One", record("n1", "Came out since"), *papers[:9])
    assert f"{steps}3 search(es): 0\n" in folder.run("status").out


def test_a_widely_cited_paper_that_a_search_finds_does_not_hold_it_up(
    folder: Folder,
) -> None:
    papers = known(folder)
    _ = status_after(folder, 5)
    _ = search(folder, "one", record("hub", "Cited by all", cites=9000), *papers)
    _ = folder.judge("hub 4")
    # It is passed over, so no round comes after the search.
    assert "No round recorded" in folder.run("trace").out
    assert "found 0 of the 21" in folder.run("status").out
    assert "SATURATED: " in search(folder, "two", *papers)


def test_a_paper_to_trace_takes_new_searches_after_it(folder: Folder) -> None:
    papers = known(folder)
    _ = off_topic(folder, 2)
    _ = status_after(folder, 5)
    _ = search(folder, "one", record("k2", "Found by new words"), *papers)
    assert "SATURATED" in folder.judge("k2 3").out
    out = folder.judge("k2 4").out
    assert "not saturated: 1 paper(s) of grade 4 and up not traced both ways" in out
    assert commands_in(out) == [["trace", str(folder.dir)]]
    assert "found 0 of the 21" in folder.run("trace").out
    assert "SATURATED: " in search(folder, "two", *papers)
    # One of an older paper changes nothing but that it has to be traced.
    assert "not saturated: 1 paper(s)" in folder.judge("off1 4").out
    assert "SATURATED: " in folder.run("trace").out


def test_papers_traced_by_hand_prove_nothing(folder: Folder) -> None:
    folder.enter(KEEP, grade=4)
    folder.enter(record("m1", "Good to know"), record("m2", "This too"), grade=3)
    _ = folder.run("trace")
    _ = folder.run("trace", "--from", "m1")
    _ = folder.run("trace", "--from", "m2", "--direction", "forward")
    out = folder.run("status", "--provenance").out
    assert "not saturated: none is left to trace" in out
    assert (
        """
  - round 1, from 1 paper(s): 0
  - round 2, from 1 paper(s), 1 hand-picked: 0
  - round 3, forward only, from 1 paper(s), 1 hand-picked: 0
"""
        in out
    )


def test_every_step_is_told_with_what_it_brought(folder: Folder) -> None:
    outside = folder.outside
    _ = search(folder, "one", record("s1", "First"), record("s2", "Second"))
    folder.set_meta(traces=[{"round": 1, "sources": 3}])
    folder.enter(KEEP, record("k2", "Keep two"), grade=4, round=1)
    # What someone names is no find of the searches made before.
    outside.papers["10.1/named"] = record("n1", "Named")
    _ = folder.run("seed", "--id", "10.1/named")
    folder.set_meta(traces=[*folder.meta()["traces"], {"round": 2, "sources": 2}])
    _ = search(folder, "two", record("s3", "Third"))
    _ = search(folder, "three", record("s3", "Third"), record("s4", "Fourth"))
    _ = search(folder, "nothing has these words")
    _ = folder.judge("s1 4", "s2 1", "s3 5", "s4 3", "n1 4")
    assert (
        """
  steps, each with its new papers of grade 4 and up:
    2 search(es): 1
    round 1, from 3 paper(s): 2
    1 paper(s) named by id or title: 1
    round 2, from 2 paper(s): 0
    3 search(es): 1
"""
        in folder.run("status").out
    )


def test_searches_from_before_they_were_on_record_are_no_new_ones(
    folder: Folder,
) -> None:
    folder.set_meta(seed_queries=["one", "two"])
    papers = known(folder)
    assert "    3 search(es): 20\n" in status_after(folder, 5)
    assert "4 and up 1 new search(es) found" in search(folder, "three", *papers)


def test_searches_for_another_question_prove_nothing(folder: Folder) -> None:
    papers = known(folder)
    assert "SATURATED" in search(folder, "one", *papers)
    _ = folder.run("init", "--question", "Another one?")
    folder.outside.holding['("thing")'] = papers[:1]
    _ = folder.run("seed", "--terms", "thing")
    again = folder.judge(*(f"{pid} 4" for pid in folder.papers())).out
    assert "new searches found 0 of the 20" in again
    assert "SATURATED" in search(folder, "two", *papers)
    # In other words it is the question from before.
    _ = folder.run("init", "--question", "One more?", "--grades-hold")
    assert "SATURATED" in folder.run("status").out


def test_a_search_for_more_papers_proves_only_what_it_had_not_seen(
    folder: Folder,
) -> None:
    papers = known(folder)
    _ = search(folder, "one", *papers, limit=15)
    _ = search(folder, "two", record("n1", "Found by new words"))
    _ = folder.judge("n1 4")
    _ = folder.run("trace")
    assert "found 1 of the 21" in search(folder, "one", *papers, limit=16)
    assert "found 5 of the 21" in search(folder, "one", *papers, limit=20)


def test_searches_made_again_prove_nothing_in_other_words(folder: Folder) -> None:
    papers = known(folder)
    assert "SATURATED" in search(folder, "one", *papers)
    _ = folder.run("init", "--question", "The same in other words?", "--grades-hold")
    _ = search(folder, "two", record("n1", "Found by new words"))
    _ = folder.judge("n1 4")
    _ = folder.run("trace")
    assert "found 0 of the 21" in search(folder, "one", *papers)


def test_an_old_search_that_brings_more_is_told_where_it_was_made(
    folder: Folder,
) -> None:
    papers = known(folder)
    folder.set_meta(seed_queries=["one"], traces=[{"round": 1, "sources": 1}])
    new = [record(f"n{n}", f"New {n}") for n in range(30)]
    _ = search(folder, "one", *papers, *new)
    out = folder.judge(*(f"n{n} 1" for n in range(30))).out
    assert "found 0 of the 20" in out
    assert (
        """
    2 search(es): 20
    round 1, from 1 paper(s): 0
    1 search(es): 0
"""
        in folder.run("status").out
    )


def test_an_old_query_is_not_the_wide_search_of_its_words(folder: Folder) -> None:
    folder.set_meta(seed_queries=['"one"'], searches=[])
    papers = known(folder)
    folder.outside.holding['("one")'] = papers[:1]
    _ = folder.run("seed", "--terms", "one")
    # The one is from the wide search.
    assert "found 1 of the 20" in search(folder, '"one"', *papers)


def test_an_old_search_made_again_proves_nothing(folder: Folder) -> None:
    folder.set_meta(seed_queries=["one"])
    papers = known(folder)
    assert "found 0 of the 20" in search(folder, "one", *papers)
    assert "    2 search(es): 20\n" in folder.run("status").out


@pytest.mark.parametrize("merged", [("k1", "k3"), ("k3", "k1")])
def test_a_merge_changes_nothing_of_what_the_search_showed(
    folder: Folder, merged: tuple[str, str]
) -> None:
    papers = known(folder)
    _ = search(folder, "one", KEEP)
    folder.outside.references["k1"] = [record("k3", "The other record")]
    _ = folder.judge("k1 4")
    _ = folder.run("trace")
    _ = folder.judge("k3 1")
    assert "found 9 of the 21" in search(folder, "two", *papers[:9])
    again = search(folder, "three", record("k3", "The other record"))
    assert "found 9 of the 21" in again
    _ = folder.run("merge", *merged)
    _ = folder.run("trace")  # of the record that is kept, if S2 was not asked about it
    out = folder.run("status").out
    # The other record is one of a paper worth tracing now, which a search found again.
    assert "SATURATED" in out
    assert "found 10 of the 21" in out
    # The search came before the round, so it gets the paper.
    assert "2 search(es): 21\n    round 1, from 1 paper(s): 0" in out


def test_a_round_goes_the_ways_of_all_its_runs(folder: Folder) -> None:
    outside = folder.outside
    large = {**record("k2", "Keep two"), "referenceCount": 1500, "citationCount": 1500}
    folder.enter(KEEP, large, grade=4)
    outside.goes_down_for("k2")
    _ = folder.run("trace", "--direction", "forward", code=1)
    assert "round 1, cut short, forward only, from 1" in folder.run("status").out
    outside.recovers()
    _ = folder.run("trace", "--direction", "backward")
    assert "    round 1, from 2 paper(s)" in folder.run("status").out


def test_a_round_that_was_cut_short_is_told_as_one(folder: Folder) -> None:
    outside = folder.outside
    # With so many links it is asked for by itself, after the paper before it.
    large = {**record("k2", "Keep two"), "referenceCount": 1500, "citationCount": 1500}
    folder.enter(KEEP, large, grade=4)
    outside.references["k1"] = [record("r1", "A reference")]
    outside.goes_down_for("k2")
    _ = folder.run("trace", code=1)
    _ = folder.judge("r1 4")
    assert "    round 1, cut short, from 1 paper(s): 1\n" in folder.run("status").out


def test_a_round_says_how_many_of_its_papers_were_named_however_it_ends(
    folder: Folder,
) -> None:
    outside = folder.outside
    large = {**record("k2", "Keep two"), "referenceCount": 1500, "citationCount": 1500}
    folder.enter(KEEP, large, grade=4)
    outside.references["k1"] = [record("r1", "A reference")]
    outside.goes_down_for("k2")
    _ = folder.run("trace", "--from", "k1", "k2", code=1)
    picked = "round 1, cut short, from 1 paper(s), 1 hand-picked"
    assert picked in folder.run("status").out
    outside.recovers()
    _ = folder.run("trace")
    assert "round 1, from 2 paper(s), 1 hand-picked" in folder.run("status").out


def test_a_hub_that_was_passed_over_is_not_waited_for(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    folder.enter(record("k2", "A hub"), grade=4, hub_skipped=9000)
    assert "none is left to trace" in status_after(folder, 5, 3)


def test_a_saturated_survey_that_is_read_goes_on_to_its_summary(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED, **{"pass": 2})
    out = search(folder, "one", *known(folder))
    assert commands_in(out) == [["status", str(folder.dir), "--provenance"]]


def test_every_command_names_the_same_next_step(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **{"pass": 2})
    note = ["note", str(folder.dir), "ID"]

    def named() -> list[list[list[str]]]:
        asked = [("status",), ("show", "survey", "--min-grade", 4)]
        return [commands_in(folder.run(*command).out) for command in asked]

    trace = ["trace", str(folder.dir)]
    assert named() == [[trace], [trace, note]]
    _ = folder.run("trace")
    # One paper never shows that the search is done, and the human may end it here.
    again = ["seed", str(folder.dir), "--query", "..."]
    assert named() == [[again], [again, note]]
    ends = "ID  # once you end the search: names the ones to read"
    assert ends in folder.run("show", "survey").out
    _ = search(folder, "one", *known(folder))
    coverage = ["status", str(folder.dir), "--provenance"]
    assert named() == [[coverage], [note]]


def test_a_survey_without_a_paper_to_trace_needs_another_search(folder: Folder) -> None:
    folder.enter(KEEP, grade=3)
    out = folder.run("status").out
    assert "search: no paper of grade 4 and up to trace from" in out
    assert f"next: survey.py seed {folder.dir} --query ... " in out


def test_nothing_is_saturated_while_a_paper_waits_to_be_judged(
    frontier: Folder,
) -> None:
    papers = known(frontier)
    assert "not known yet: 3 paper(s) wait" in search(frontier, "one", *papers)
    assert "SATURATED" in frontier.run("set-aside", "--reviewed").out


def test_nothing_is_saturated_over_papers_that_were_left_unread_early(
    frontier: Folder,
) -> None:
    _ = search(frontier, "one", *known(frontier))
    out = frontier.run("set-aside", "--early").out
    assert "SATURATED" not in out
    assert "search: not saturated: none is left to trace, and since the last new" in out
    said = "again and no other, but papers were left unread without leave of the stop "
    said += "rule"
    assert f"{said}\n" in out
    # The human chose that, so the survey goes on to its reading.
    assert commands_in(out) == [["show", str(frontier.dir), "survey", "--to-read"]]
    coverage = frontier.run("status", "--provenance").out
    assert "- **Saturation:** not saturated: none is left to trace" in coverage
    assert f"{said}.\n" in coverage
    # Whoever reads them after all has the claim back.
    out = frontier.judge("aaaa1111 1", "aaaa2222 1", "bbbb3333 1").out
    assert "SATURATED" in out


@pytest.mark.parametrize(
    ("rule", "stands"),
    [
        ({"read_in_a_row": 96, "enough_in_a_row": 96}, "SATURATED"),
        ({"read_in_a_row": 95, "enough_in_a_row": 96}, "not saturated"),
        # From before the stop rule, by the ties to the survey.
        ({"max_conn": 1}, "not saturated"),
    ],
)
def test_the_claim_takes_a_list_read_until_the_stop_rule_let_the_rest_go(
    folder: Folder, rule: dict[str, int], stands: str
) -> None:
    _ = search(folder, "one", *known(folder))
    folder.enter(record("u1", "Never read"), grade=1, **{"pass": 0})
    left = {"date": "2026-01-02", "count": 1, "reviewed": False}
    folder.set_meta(auto_rules=[{**left, **rule}])
    assert f"search: {stands}: " in folder.run("status").out


@pytest.mark.parametrize("one_way", ["traced_back", "traced_fwd"])
def test_a_paper_traced_one_way_is_not_done(folder: Folder, one_way: str) -> None:
    folder.enter(KEEP, grade=4, **{one_way: True})
    out = status_after(folder, 5, 3)
    assert "not saturated: 1 paper(s) of grade 4 and up not traced both ways" in out
    assert commands_in(out) == [["trace", str(folder.dir)]]


def test_status_says_how_many_papers_were_traced(folder: Folder) -> None:
    folder.enter(KEEP, grade=4, **TRACED)
    folder.enter(record("k2", "One way"), grade=4, traced_back=True)
    traced = "1 of 2 papers of grade 4 and up traced both ways"
    assert f"  tracing: {traced}\n" in folder.run("status").out
    folder.enter(record("k3", "A hub"), grade=4, hub_skipped=9000)
    # One that was traced and has a lower grade by now is not told of.
    folder.enter(record("d1", "Near it"), grade=2, reference_list="none", **TRACED)
    assert "reference list" not in folder.run("status").out
    # A hub that was named after all is traced like any other.
    folder.enter(record("k4", "Named"), grade=4, hub_skipped=9000, **TRACED)
    traced = f"2 of 4{traced[6:]} (1 passed over, as very many papers cite"
    assert f"  tracing: {traced}" in folder.run("status").out
    assert f"- **Tracing:** {traced}" in folder.run("status", "--provenance").out


def test_status_says_how_many_papers_have_no_reference_list(folder: Folder) -> None:
    # These rounds only counted them.
    traced = [KEEP, *(record(f"m{n}", f"More {n}") for n in range(9))]
    folder.enter(*traced, grade=4, **TRACED)
    folder.enter(record("k2", "Never traced"), grade=4)
    rounds = [
        {"round": 1, "sources": 8, "no_refs": 5, "arxiv_recovered": 2},
        {"round": 2, "sources": 2, "no_refs": 2, "arxiv_recovered": 1},
    ]
    folder.set_meta(traces=rounds)
    said = (
        "10 of 11 papers of grade 4 and up traced both ways; S2 has no "
        "reference list for 7, and Crossref was not asked for "
        "them yet"
    )
    out = folder.run("status", "--provenance").out
    assert f"  tracing: {said}\n" in out
    assert f"- **Tracing:** {said}.\n" in out


def test_what_people_share_does_not_say_where_the_folder_is(folder: Folder) -> None:
    folder.enter(KEEP, grade=4)
    where = str(folder.dir.parent)
    status, _, coverage = folder.run("status", "--provenance").out.partition("\n\n")
    assert where in status
    assert "**Survey:** 1 papers" in coverage
    assert where not in coverage
    _ = folder.run("note")
    _ = folder.run("atlas")
    shared = [*folder.files().values(), (folder.dir / "atlas.html").read_text("utf-8")]
    assert not any(where in text for text in shared)


def test_status_names_the_papers_without_a_reference_list_when_they_are_few(
    folder: Folder,
) -> None:
    folder.enter(KEEP, grade=4)
    _ = folder.run("trace")
    cite = "1 have no reference list, so nobody looked at what"
    out = folder.run("status", "--provenance").out
    assert out.count(f"{cite} they cite ({KEEP['title']})") == 2
    folder.enter(*(record(f"m{n}", f"More {n}") for n in range(8)), grade=4)
    _ = folder.run("trace")
    said = "9 have no reference list, so nobody looked at what"
    assert f"{said} they cite\n" in folder.run("status").out


def test_the_provenance_for_a_summary_comes_from_the_folder(folder: Folder) -> None:
    folder.enter(KEEP, record("k2", "Keep two"), grade=4, round=1)
    folder.enter(record("k3", "Keep three"), grade=4, **{"pass": 2})
    folder.enter(record("k4", "Of no known round"), grade=4, round=None)
    folder.enter(record("d1", "Out"), grade=1, aliases=["d2", "d3"])
    # A machine's summary is as good as an abstract, and so is a reading in depth.
    bare = {"abstract": None, "tldr": None}
    folder.enter({**record("k5", "Just a title"), **bare}, grade=3)
    folder.enter(
        {**record("k6", "In short"), **bare, "tldr": {"text": "It is."}}, grade=3
    )
    folder.enter({**record("k7", "Read"), **bare}, grade=3, **{"pass": 2})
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
    footer = """

- **Survey:** 9 papers, 2 citation edges.
- **Steps, each with its new papers of grade 4 and up:**
  - 2 search(es): 2
  - round 1, from 3 paper(s): 2
  - round 2, from 0 paper(s): 0
- **Tracing:** 0 of 4 papers of grade 4 and up traced both ways.
- **New work:** looked for up to 2027-01-15, among the 9 papers with "thing", and all \
came in.
- **Saturation:** not known yet: 1 paper(s) wait to be judged.
- **Grades:** 4 of grade 4, 3 of grade 3, 1 of grade 1, 1 without a grade.
- **Graded by title alone:** 1 of the 7 papers in the survey, as S2 has no abstract.
- **Never read, even by title:** 0 of 9 papers, set aside by a rule.
- **Reading depth, from grade 3 up:** pass 1: 5, pass 2: 2.
- **Set aside unread (2026-01-02):** 7 papers at the time, with ≤1 ties to the survey.
- **Set aside unread (2026-01-02):** 7 papers at the time, with ≤1 ties to the \
survey and titles not matching `moe`.
- **Set aside by title:** 10 papers in 2 batch(es), after a read of their titles.
- **Duplicates folded:** 2 S2 record(s) merged into existing nodes as aliases.
"""
    assert out.rstrip().endswith(footer.rstrip())
    assert "**Survey:**" not in folder.run("status").out
    assert "in the survey, from grade 3 up: 5 at pass 1, 2 at pass 2\n" in out
