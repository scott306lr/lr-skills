from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, commands_in, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Record, Runner

KEEP = record("k1", "Keep paper number one with title")


def passes(folder: Folder) -> dict[str, int]:
    return {pid: p["pass"] for pid, p in folder.papers().items()}


def decisions(folder: Folder) -> dict[str, str | None]:
    return {pid: p["decision"] for pid, p in folder.papers().items()}


# -- what a view lists ----------------------------------------------------------------
VIEWS = ["frontier", "maybes", "discarded", "keeps", "core", "hubs"]


@pytest.mark.parametrize("view", VIEWS)
def test_every_view_is_headed_by_what_to_judge_a_paper_against(
    folder: Folder, view: str
) -> None:
    folder.enter(record("k1", "Keep paper on speculative experts"), decision="keep")
    assert folder.run("show", view).out.startswith(f"# {view} (")
    scope = "In: LLM serving.\nOut: vision."
    _ = folder.run("init", "--target", "Qwen3.5-35B-A3B", "--scope", scope)
    heading = "# scope: In: LLM serving. Out: vision.\n# target: Qwen3.5-35B-A3B\n"
    assert folder.run("show", view).out.startswith(heading)


def test_a_paper_the_human_named_is_marked_in_every_list(folder: Folder) -> None:
    title = "One long title that two records share"
    folder.enter(record("a1", title), record("a2", title))
    folder.set_meta(must_include={"2606.13705": "a2", "2601.22484": None})
    mark = f"[must-include] {title}"
    assert folder.run("show", "frontier").out.count(mark) == 1
    assert f"### 2. {mark}\n" in folder.run("show", "frontier", "--full").out
    assert f"p0|{mark}\n" in folder.run("dupes").out


def test_the_ids_of_a_view_go_back_into_triage(folder: Folder) -> None:
    ids = ["0123456789", "0123456799", "2222222222"]
    folder.enter(*(record(pid, f"Candidate {pid}") for pid in ids))
    # As short as can be, but for two that begin alike.
    shown = folder.listed("frontier")
    assert sorted(shown) == ["0123456789", "0123456799", "22222222"]
    _ = folder.judge(*(f"{pid} 3 maybe" for pid in shown))
    assert set(decisions(folder).values()) == {"maybe"}


def test_a_view_says_what_it_lists_and_what_comes_next(linked: Folder) -> None:
    out = linked.run("show", "frontier", "--top", 1).out
    assert (
        out
        == f"""# frontier (3, 1 shown): papers nobody has judged yet, by weight
# id|conn|weight|year|cites|title   (conn: how many keeps it cites or is cited by; \
weight: conn, with a tie worth less the more its cited paper is cited)
c1|2|0.87|2025|10|Niche
next: survey.py triage {linked.dir}  # takes 'ID RELEVANCE DECISION [THREAD]' lines
"""
    )
    out = linked.run("show", "core", "--top", 1).out
    assert "k2|1|0.26|2025|50|keep 5 p1|Keep two\n" in out
    assert "state: decision, relevance, reading pass, thread" in out
    assert f"next: survey.py note {linked.dir} ID " in out
    out = linked.run("show", "maybes").out
    assert out.startswith("# maybes (0, 0 shown): papers judged maybe")
    assert "next:" not in out


# -- what the views list -------------------------------------------------------------
@pytest.fixture
def linked(folder: Folder) -> Folder:
    """Three keeps, one of them deep-read. All cite a famous paper, two a niche one."""
    folder.enter(record("k1", "Keep one", cites=50), decision="keep", relevance=3)
    folder.enter(record("k2", "Keep two", cites=50), decision="keep", relevance=5)
    read = {"decision": "keep", "relevance": 4, "pass": 2}
    folder.enter(record("k3", "Keep read", cites=50), **read)
    folder.enter(
        record("c0", "Unconnected"),
        record("c1", "Niche", arxiv="2401.00001"),
        record("c2", "Famous", cites=100_000),
    )
    folder.cite(("k1", "c1"), ("k2", "c1"), ("k1", "k2"))
    folder.cite(("k1", "c2"), ("k2", "c2"), ("k3", "c2"))
    # These tie nothing to a keep: one is between candidates, two lead out.
    folder.cite(("c0", "c1"), ("k1", "gone"), ("gone", "k1"))
    return folder


def test_the_frontier_ranks_rare_ties_to_keeps_above_many(linked: Folder) -> None:
    assert linked.listed("frontier") == ["c1", "c2", "c0"]
    out = linked.run("show", "frontier").out
    assert "c1|2|0.87|2025|10|Niche\nc2|3|0.26|2025|100000|Famous\n" in out


def test_every_view_can_be_narrowed(linked: Folder) -> None:
    assert linked.listed("frontier", "--top", 1) == ["c1"]
    assert linked.listed("frontier", "--min-conn", 3) == ["c2"]
    assert linked.listed("frontier", "--title", "NICHE, famous") == ["c1", "c2"]
    assert linked.listed("frontier", "--not-title", "niche") == ["c2", "c0"]
    assert linked.listed("frontier", "--not-title", "niche, famous") == ["c0"]
    for view in VIEWS:
        whole = linked.listed(view)
        one, *others = whole or [""]
        assert linked.listed(view, "--top", 1) == whole[:1]
        assert linked.listed(view, "--min-conn", 9) == []
        title = linked.papers()[one]["title"] if one else "-"
        assert linked.listed(view, "--title", title) == whole[:1]
        assert linked.listed(view, "--not-title", title) == others


def test_papers_as_near_to_the_keeps_come_by_their_citations(folder: Folder) -> None:
    folder.enter(record("c1", "Few", cites=1), record("c2", "Many", cites=99))
    assert folder.listed("frontier") == ["c2", "c1"]


def test_the_discards_are_ranked_and_searched_like_the_frontier(folder: Folder) -> None:
    folder.enter(record("k1", "Speculative keep"), decision="keep")
    folder.enter(
        record("d1", "Vision paper", cites=99),
        record("d2", "Speculative decoding"),
        record("d3", "Speculative sampling"),
        decision="discard",
    )
    folder.cite(("k1", "d3"))
    assert folder.listed("discarded") == ["d3", "d1", "d2"]
    assert folder.listed("discarded", "--top", 1) == ["d3"]
    flags = ("--title", "speculative", "--not-title", "sampling")
    assert folder.listed("discarded", *flags) == ["d2"]


def test_discards_as_near_to_the_keeps_come_by_their_citations(folder: Folder) -> None:
    folder.enter(record("d1", "Few", cites=1), decision="discard", relevance=2)
    folder.enter(record("d2", "Many", cites=99), decision="discard", relevance=1)
    assert folder.listed("discarded") == ["d2", "d1"]


def test_a_row_is_short_and_a_full_one_is_whole(folder: Folder) -> None:
    folder.enter(record("0123456789abcdef", "x" * 200))
    row = f"\n01234567|0|0.00|2025|10|{'x' * 110}\n"
    assert row in folder.run("show", "frontier").out
    assert f"### 1. {'x' * 200}\n" in folder.run("show", "frontier", "--full").out


@pytest.mark.parametrize(
    ("facts", "shown"),
    [
        ({"abstract": "word\n" * 400 + "end"}, f"\n- {'word ' * 400}end\n"),
        ({"tldr": {"text": "In short."}}, "\n- Abstract of A paper.\n"),
        ({"abstract": None, "tldr": {"text": "In short."}}, "\n- In short.\n"),
        ({"abstract": None, "tldr": None}, "- (no abstract)\n"),
        ({"externalIds": {"DOI": "10.1/x"}}, " · https://doi.org/10.1/x\n"),
        ({"url": "https://s2/p"}, " · https://s2/p\n"),
        ({"influentialCitationCount": 4}, " · 10 cites (4 influential) · "),
        ({"venue": "ICML"}, "Lovelace et al., 2025 · ICML · 10 cites"),
        ({"authors": [{"name": "Ada Lovelace"}]}, "- Lovelace, 2025"),
    ],
)
def test_a_full_row_shows_the_best_there_is(
    folder: Folder, facts: Record, shown: str
) -> None:
    folder.enter({**record("c1", "A paper"), **facts})
    assert shown in folder.run("show", "frontier", "--full").out


def test_a_full_row_says_what_triage_needs(linked: Folder) -> None:
    out = linked.run("show", "frontier", "--full").out
    row = """### 1. Niche
- Lovelace et al., 2025 · preprint · 10 cites (? influential) · conn 2, weight 0.87
- id c1 · new - p0 · via search:q · https://arxiv.org/abs/2401.00001
- Abstract of Niche.
"""
    assert row in out


def test_the_hubs_are_what_the_keeps_build_on(linked: Folder) -> None:
    # A paper that cites every keep builds on them, not they on it.
    linked.enter(record("n1", "New and uncited", cites=0))
    linked.cite(("n1", "k1"), ("n1", "k2"), ("n1", "k3"), ("k2", "c0"))
    _ = linked.judge("c1 - maybe")
    out = linked.run("show", "hubs").out
    assert (
        out
        == """# hubs (4, 4 shown): what the keeps build on: the papers they cite, by \
conn
# id|conn|year|cites|state|title   (conn: how many keeps cite it; state: decision, \
relevance, reading pass, thread)
c2|3|2025|100000|new - p0|Famous
c1|2|2025|10|maybe - p1|Niche
k2|1|2025|50|keep 5 p1|Keep two
c0|1|2025|10|new - p0|Unconnected
"""
    )
    assert linked.listed("hubs", "--min-conn", 2) == ["c2", "c1"]


def test_maybes_are_ranked_like_the_frontier(linked: Folder) -> None:
    _ = linked.judge("c0 5 maybe A", "c1 1 maybe", "c2 1 maybe")
    assert linked.listed("maybes") == ["c1", "c2", "c0"]
    assert (
        "c0|0|0.00|2025|10|maybe 5 p1 A|Unconnected" in linked.run("show", "maybes").out
    )


def test_keeps_come_by_relevance(linked: Folder) -> None:
    assert linked.listed("keeps") == ["k2", "k3", "k1"]


def test_of_keeps_as_relevant_the_least_read_comes_first(folder: Folder) -> None:
    folder.enter(record("k1", "Read"), decision="keep", relevance=4, **{"pass": 2})
    folder.enter(record("k2", "Unread", cites=1), decision="keep", relevance=4)
    assert folder.listed("keeps") == ["k2", "k1"]


def test_the_core_is_the_keeps_to_read_next(linked: Folder) -> None:
    assert linked.listed("core") == ["k2", "k1"]


def test_a_keep_nobody_rated_is_of_middling_relevance(folder: Folder) -> None:
    for pid, relevance in (("k2", 2), ("k3", None), ("k4", 4)):
        paper = record(pid, "Alone")
        folder.enter(paper, decision="keep", relevance=relevance)
    assert folder.listed("core") == ["k4", "k3", "k2"]


def test_the_core_weighs_relevance_and_ties_to_other_keeps(folder: Folder) -> None:
    folder.enter(record("k1", "Tied, of middling relevance"), decision="keep")
    folder.enter(record("k2", "Alone, relevant"), decision="keep", relevance=5)
    folder.enter(record("k3", "Alone, irrelevant"), decision="keep", relevance=1)
    folder.enter(record("k4", "Tied, irrelevant"), decision="keep", relevance=1)
    folder.cite(("k4", "k1"))
    assert folder.listed("core") == ["k1", "k2", "k4", "k3"]
    assert "weight 0.43" in folder.run("show", "core", "--full", "--top", 1).out


# -- recording decisions -------------------------------------------------------------
def test_triage_changes_what_it_is_given(frontier: Folder) -> None:
    _ = frontier.judge("aaaa1111 5 keep A")
    _ = frontier.judge("aaaa1111 - maybe")
    _ = frontier.judge("aaaa1111 4 - -")
    paper = frontier.papers()["aaaa1111"]
    state = (paper["relevance"], paper["decision"], paper["thread"], paper["pass"])
    assert state == (4, "maybe", "A", 1)
    _ = frontier.judge("aaaa2222 3 -")  # rated, and still to be decided
    assert "aaaa2222" in frontier.listed("frontier")


# What a paper and meta.json may hold beside what triage sets, "extra" being a key
# that the program does not know.
KEPT = {
    "traced_back": True,
    "traced_fwd": True,
    "hub_skipped": 9000,
    "extra": ["kept"],
}


@pytest.mark.parametrize(
    ("command", "stdin", "changed"),
    [
        (("triage",), "aaaa1111 5 -\n", {"relevance": 5}),
        (
            ("triage",),
            "aaaa1 5 keep A\n",
            {"relevance": 5, "decision": "keep", "thread": "A", "pass": 1},
        ),
        (
            ("discard-rest", "--reviewed", "--not-title", "candidate 2"),
            "",
            {
                "relevance": 1,
                "decision": "discard",
                "pass": 1,
                "triage_rule": "discard-rest all (title-reviewed)",
            },
        ),
        (("merge", "aaaa1111", "cccc"), "", {"aliases": ["cccc4444"]}),
    ],
)
def test_a_save_changes_nothing_else(
    folder: Folder, command: tuple[object, ...], stdin: str, changed: dict[str, object]
) -> None:
    accented = {"authors": [{"name": "Zoë Ångström"}]}
    paper = {**record("aaaa1111", "The candidaté 1", arxiv="2401.1"), **accented}
    folder.enter(paper, **KEPT)
    folder.enter(record("bbbb2222", "The candidate 2", arxiv="2401.2"), **KEPT)
    folder.enter(record("cccc4444", "The candidate 2 again"), **KEPT)
    folder.set_meta(target="Qwen", traces=[{"round": 1, "sources": 1}], extra="kept")
    papers, meta = folder.papers(), folder.meta()
    _ = folder.run(*command, stdin=stdin)
    _ = folder.judge("aaaa1111 - -")  # reads what the first one wrote
    assert "Zoë Ångström" in folder.files()["papers.jsonl"]  # not as an escape
    assert folder.papers()["aaaa1111"] == {**papers["aaaa1111"], **changed}
    assert folder.papers()["bbbb2222"] == papers["bbbb2222"]
    after = {k: v for k, v in folder.meta().items() if k != "auto_rules"}
    assert after == meta


def test_triage_takes_short_ids_and_comments(frontier: Folder) -> None:
    lines = "# a comment\n\naaaa1 5 keep A\nbbbb 2 discard  # another\n"
    done = frontier.run("triage", stdin=lines)
    assert (
        done.out
        == f"""recorded 2 paper(s): 1 discard, 1 keep
search: not known yet: 1 paper(s) wait to be judged
next: survey.py show {frontier.dir} frontier  # lists them
"""
    )
    paper = frontier.papers()["aaaa1111"]
    assert (paper["decision"], paper["thread"]) == ("keep", "A")
    assert frontier.papers()["bbbb3333"]["decision"] == "discard"
    assert passes(frontier) == {"aaaa1111": 1, "aaaa2222": 0, "bbbb3333": 1}


def test_triage_of_a_read_paper_leaves_its_pass_and_thread(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep", thread="A", **{"pass": 3})
    _ = folder.judge("k1 5 maybe")
    paper = folder.papers()["k1"]
    assert (paper["decision"], paper["thread"], paper["pass"]) == ("maybe", "A", 3)


def test_lines_about_one_paper_count_one_after_the_other(frontier: Folder) -> None:
    done = frontier.run("triage", stdin="aaaa1 5 keep A\naaaa1 3 maybe\n")
    assert "recorded 2 paper(s): 1 keep, 1 maybe" in done.out
    paper = frontier.papers()["aaaa1111"]
    assert (paper["relevance"], paper["decision"]) == (3, "maybe")
    assert paper["thread"] == "A"


def test_papers_are_kept_by_relevance_then_citations(folder: Folder) -> None:
    folder.enter(record("a", "Untriaged"), record("b", "Famous", cites=99))
    folder.enter(record("c", "Of little use"), relevance=2)
    _ = folder.judge("a - - A")
    assert list(folder.papers()) == ["c", "b", "a"]


def test_a_full_id_is_no_prefix(folder: Folder) -> None:
    folder.enter(record("aa", "One paper"), record("aaa", "Another paper"))
    _ = folder.run("triage", stdin="aa 5 keep\n")
    assert decisions(folder) == {"aa": "keep", "aaa": None}


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("aaaa 3 keep", "line 2: 2 papers have an id that starts with 'aaaa': give"),
        ("zzzz 3 keep", "line 2: no paper of the survey has the id 'zzzz'"),
        ("bbbb 5 keeep", "line 2: decision must be keep, maybe, discard or -, got"),
        ("bbbb 9 keep", "line 2: relevance must be 1-5"),
        ("zzzz 9 keep", "has the id 'zzzz'; relevance must be 1-5"),
        ("bbbb 12 keep", "line 2: relevance must be 1-5"),
        ("bbbb keep", "line 2: want 'ID RELEVANCE DECISION [THREAD]'"),
        ("bbbb 5 keep A B", "line 2: want 'ID RELEVANCE DECISION [THREAD]'"),
        ("bbbb 5 keep Z", "line 2: no thread 'Z': the survey has A, B, so"),
    ],
)
def test_triage_records_nothing_when_a_line_is_wrong(
    frontier: Folder, line: str, problem: str
) -> None:
    before = frontier.files()
    done = frontier.run("triage", stdin=f"aaaa1 5 keep\n{line}\n", code=1)
    assert problem in done.err
    assert "nothing recorded" in done.err
    assert frontier.files() == before


def test_a_thread_that_is_missing_can_be_defined(frontier: Folder) -> None:
    lines = ("aaaa1 5 keep Z", "aaaa2 9 keep Z", "bbbb 3 maybe Y")
    done = frontier.judge(*lines, code=1)
    assert (
        "got '9'; no thread 'Z': the survey has A, B, so define it first\n" in done.err
    )
    place = str(frontier.dir)
    steps = [["init", place, "--thread", f"{tid}:NAME"] for tid in "ZY"]
    assert commands_in(done.err) == steps
    for command, _, *flags in steps:
        _ = frontier.run(command, *flags)
    _ = frontier.judge("aaaa1 5 keep Z", "bbbb 3 maybe Y")


def test_every_wrong_line_is_named_and_so_is_an_empty_input(frontier: Folder) -> None:
    done = frontier.judge("aaaa 9 keeep", "zzzz 1 keep", code=1)
    assert (
        done.err
        == """\
line 1: 2 papers have an id that starts with 'aaaa': give more; relevance must be 1-5 \
(5 = core) or -, got '9'; decision must be keep, maybe, discard or -, got 'keeep'
line 2: no paper of the survey has the id 'zzzz'
nothing recorded
"""
    )
    done = frontier.judge("", "# only a comment", code=1)
    assert "write a 'ID RELEVANCE DECISION [THREAD]' line per paper" in done.err


def test_a_rule_discards_papers_with_few_connections_to_keeps(frontier: Folder) -> None:
    frontier.enter(KEEP, record("k2", "Keep paper number two"), decision="keep")
    frontier.cite(("k1", "aaaa1111"), ("aaaa1111", "k2"), ("k1", "aaaa2222"))
    spared = ("--not-title", "SPECULAT, two")
    done = frontier.run("discard-rest", "--max-conn", 1, *spared)
    assert "discarded 1 paper(s)\nsearch: not known yet: 2 paper(s) wait" in done.out
    kept = {"k1": "keep", "k2": "keep", "aaaa1111": None, "bbbb3333": None}
    assert decisions(frontier) == {**kept, "aaaa2222": "discard"}
    why = frontier.papers()["aaaa2222"]["triage_rule"]
    assert why == "discard-rest max_conn=1"
    (rule,) = frontier.meta()["auto_rules"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", str(rule.pop("date")))
    settings = {"max_conn": 1, "all": False, "unless_title": "SPECULAT|two"}
    assert rule == {**settings, "count": 1, "reviewed": False}
    unread = "1 frontier papers with ≤1 keep connections and titles not matching"
    assert unread in frontier.run("status", "--provenance").out


def test_a_rule_spares_the_papers_the_user_named(frontier: Folder) -> None:
    frontier.set_meta(must_include={"2606.13705": "bbbb3333"})
    done = frontier.run("discard-rest", "--reviewed")
    assert "discarded 2 paper(s)\nsearch: not known yet: 1 paper(s) wait" in done.out
    assert frontier.listed("frontier") == ["bbbb3333"]


def test_the_words_of_a_rule_are_taken_as_they_are(folder: Folder) -> None:
    folder.enter(record("c1", "C++ (fast) for a.b"), record("c2", "C for aXb"))
    spared = ("--not-title", "c++ (,a.b")
    _ = folder.run("discard-rest", "--reviewed", *spared)
    assert decisions(folder) == {"c1": None, "c2": "discard"}
    (rule,) = folder.meta()["auto_rules"]
    # On record is a regex, as in the folders people already have.
    assert rule["unless_title"] == r"c\+\+\ \(|a\.b"


def test_a_rule_on_read_titles_is_recorded_as_reviewed(frontier: Folder) -> None:
    _ = frontier.run("discard-rest", "--max-conn", 9, "--reviewed")
    why = frontier.papers()["aaaa1111"]["triage_rule"]
    assert why == "discard-rest max_conn=9 (title-reviewed)"
    (rule,) = frontier.meta()["auto_rules"]
    assert (rule["all"], rule["max_conn"], rule["reviewed"]) == (False, 9, True)
    stats = frontier.run("status", "--provenance").out
    assert "Title-reviewed bulk discards:** 3 papers" in stats
    assert "without a per-paper read" not in stats


def test_every_rule_stays_on_record(frontier: Folder) -> None:
    earlier = {"date": "2026-01-02", "max_conn": 1, "count": 7}
    frontier.set_meta(auto_rules=[earlier])
    _ = frontier.run("discard-rest", "--max-conn", 0)
    first, second = frontier.meta()["auto_rules"]
    assert (first, second["count"]) == (earlier, 3)


def test_a_rule_leaves_what_someone_has_judged_or_read(folder: Folder) -> None:
    folder.enter(record("j1", "Judged, unread"), decision="keep", **{"pass": 0})
    folder.enter(record("r1", "Read, not judged"), **{"pass": 1})
    folder.enter(record("n1", "New"))
    assert "to judge: 1" in folder.run("status").out
    assert folder.listed("frontier") == ["n1"]
    _ = folder.run("discard-rest", "--max-conn", 1)
    assert decisions(folder) == {"j1": "keep", "r1": None, "n1": "discard"}


def test_a_hint_can_be_typed_as_it_is(tmp_path: Path, runner: Runner) -> None:
    there = Folder(tmp_path / "it's my survey", runner)
    _ = there.run("init")
    there.enter(KEEP)
    ((command, place, view),) = commands_in(there.run("status").out)
    assert (command, place, view) == ("show", str(there.dir), "frontier")


def test_a_dry_run_writes_nothing(frontier: Folder) -> None:
    before = frontier.files()
    done = frontier.run("discard-rest", "--max-conn", 0, "--dry-run")
    assert done.out == "would discard 3 paper(s), and leave 0 to judge\n"
    assert frontier.files() == before


def test_the_whole_frontier_goes_only_after_a_review(frontier: Folder) -> None:
    done = frontier.run("discard-rest", "--not-title", "speculat", code=2)
    assert "give --max-conn for the unread tail, or --reviewed" in done.err
    assert set(decisions(frontier).values()) == {None}

    _ = frontier.run("discard-rest", "--reviewed", "--not-title", "speculat")
    found = decisions(frontier)
    assert [pid for pid, decision in found.items() if not decision] == ["bbbb3333"]
    why = frontier.papers()["aaaa1111"]["triage_rule"]
    assert why == "discard-rest all (title-reviewed)"
    (rule,) = frontier.meta()["auto_rules"]
    assert (rule["all"], rule["reviewed"], rule["count"]) == (True, True, 2)
    stats = frontier.run("status", "--provenance").out
    assert "Title-reviewed bulk discards:** 2 papers" in stats
    assert "without a per-paper read" not in stats


# -- duplicates ----------------------------------------------------------------------
@pytest.fixture
def doubled(folder: Folder) -> Folder:
    """A paper entered twice, as folders from before S2 records were matched have."""
    title = "Same Paper Under Two Ids For Testing"
    folder.enter(
        record("keep1", title, arxiv="2401.1"), decision="discard", relevance=1
    )
    again = record("dup22", title.lower(), arxiv="2401.1")
    folder.enter(again, decision="keep", relevance=5, thread="A", **{"pass": 2})
    folder.enter(record("other", "An unrelated third paper title"), decision="maybe")
    folder.cite(("other", "keep1"), ("other", "dup22"), ("dup22", "keep1"))
    return folder


def test_duplicates_are_reported(doubled: Folder) -> None:
    before = doubled.files()
    done = doubled.run("dupes")
    assert (
        done.out
        == f"""# 1 group(s) with one arXiv id, DOI, or title and year
arxiv:2401.1:
  dup22|0|2025|10|keep 5 p2 A|same paper under two ids for testing
  keep1|1|2025|10|discard 1 p1|Same Paper Under Two Ids For Testing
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
    assert set(papers) == {"dup22", "other"}
    assert (papers["dup22"]["pass"], papers["dup22"]["relevance"]) == (2, 5)
    assert papers["dup22"]["aliases"] == ["keep1"]
    edges = (doubled.dir / "edges.jsonl").read_text(encoding="utf-8")
    assert edges == '{"src": "other", "dst": "dup22", "rel": "cites"}\n'
    stats = doubled.run("status", "--provenance").out
    assert "Duplicates folded:** 1 S2 record(s)" in stats


@pytest.mark.parametrize(
    ("mine", "other", "kept"),
    [
        ("maybe", "discard", "maybe"),
        ("discard", "maybe", "maybe"),
        (None, "discard", "discard"),
        ("maybe", "keep", "keep"),
    ],
)
def test_a_merge_keeps_the_kinder_decision(
    folder: Folder, mine: str | None, other: str, kept: str
) -> None:
    folder.enter(record("a1", "One"), decision=mine)
    folder.enter(record("b2", "Two"), decision=other)
    _ = folder.run("merge", "a1", "b2")
    assert decisions(folder) == {"a1": kept}


@pytest.mark.parametrize(("into", "gone"), [("weak1", "best2"), ("best2", "weak1")])
def test_a_merge_keeps_the_best_of_both_whichever_way_it_goes(
    folder: Folder, into: str, gone: str
) -> None:
    weak = {"decision": "maybe", "relevance": 2, "pass": 1, "traced_back": True}
    best = {"decision": "keep", "relevance": 4, "pass": 2, "traced_fwd": True}
    folder.enter(record("weak1", "One"), **weak, aliases=["old1"])
    folder.enter(record("best2", "Two"), **best, aliases=["old2", "weak1"], thread="B")
    _ = folder.run("merge", into, into, gone)
    ((pid, paper),) = folder.papers().items()
    assert (pid, folder.papers()[pid]["pass"]) == (into, 2)
    assert (paper["decision"], paper["relevance"], paper["thread"]) == ("keep", 4, "B")
    assert (paper["traced_back"], paper["traced_fwd"]) == (True, True)
    assert sorted(paper["aliases"]) == sorted(["old1", "old2", gone])


def test_a_merge_keeps_the_thread_a_paper_has(folder: Folder) -> None:
    folder.enter(record("one", "One"), thread="A")
    folder.enter(record("two", "Two"), thread="B")
    _ = folder.run("merge", "one", "two")
    ((pid, paper),) = folder.papers().items()
    assert (pid, paper["thread"]) == ("one", "A")


@pytest.mark.parametrize(
    "better",
    [{"decision": "keep"}, {"decision": "maybe", "pass": 2}, {"citationCount": 11}],
)
def test_duplicates_fold_into_the_one_that_was_read_or_cited_most(
    folder: Folder, better: Record
) -> None:
    title = "Same Paper Under Two Ids For Testing"
    triage: dict[str, object] = {"decision": "maybe"}
    folder.enter(record("one", title), **triage)
    folder.enter(record("two", title), **{**triage, **better})
    folder.enter(record("six", title), **triage)
    _ = folder.run("merge")
    assert set(folder.papers()) == {"two"}


@pytest.mark.parametrize(
    ("better", "worse"),
    [
        ({"decision": "keep", "pass": 1}, {"decision": "maybe", "pass": 2}),
        ({"pass": 2, "citationCount": 1}, {"pass": 1, "citationCount": 99}),
    ],
)
def test_of_duplicates_a_decision_counts_before_a_pass_and_that_before_citations(
    folder: Folder, better: Record, worse: Record
) -> None:
    title = "Same Paper Under Two Ids For Testing"
    folder.enter(record("one", title), **worse)
    folder.enter(record("two", title), **better)
    _ = folder.run("merge")
    assert set(folder.papers()) == {"two"}


def test_a_doi_or_a_long_title_and_its_year_mark_duplicates(folder: Folder) -> None:
    folder.enter({**record("d1", "One name"), "externalIds": {"DOI": "10.1/X"}})
    folder.enter({**record("d2", "Another"), "externalIds": {"DOI": "10.1/x"}})
    folder.enter(record("t1", "Sorting: a Survey of Everything"))
    folder.enter(record("t2", "Sorting, A Survey Of Everything"))
    folder.enter(record("t3", "Sorting, A Survey Of Everything", year=2020))
    folder.enter(record("s1", "Mixture-of-Experts"), record("s2", "Mixture of Experts"))
    done = folder.run("dupes")
    certain, similar = done.out.split("next: ", 1)
    assert "# 2 group(s)" in certain
    found = set(re.findall(r"^  (\w\d)\|", certain, re.MULTILINE))
    assert found == {"d1", "d2", "t1", "t2"}
    # What is certain is not asked about again; a year far off is no near miss.
    assert "# 0 group(s)" in similar


def test_groups_of_duplicates_that_overlap_become_one_paper(folder: Folder) -> None:
    both = {"ArXiv": "2401.1", "DOI": "10.1/x"}
    folder.enter(record("one", "One", arxiv="2401.1"), decision="keep")
    folder.enter({**record("two", "Two"), "externalIds": both})
    folder.enter({**record("six", "Six"), "externalIds": {"DOI": "10.1/x"}})
    # Folding `one` and `two` first takes away the DOI that ties `six` to `two`.
    done = folder.run("merge")
    assert set(folder.papers()) == {"one"}
    assert done.out.count("into one (One)") == 2
    assert commands_in(done.out) == []  # there is no note to look after


def test_papers_can_be_merged_by_hand(doubled: Folder) -> None:
    _ = doubled.run("merge", "keep1", "dup2")
    paper = doubled.papers()["keep1"]
    assert (paper["decision"], paper["thread"]) == ("keep", "A")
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


def test_near_titles_in_adjacent_years_are_reported_and_never_merged(
    folder: Folder,
) -> None:
    title = (
        "Speculative Verification, Exploiting Information Gain {} Speculative Decoding"
    )
    folder.enter(
        record("aa", title.format("for"), 2026, cites=20),
        record("bb", title.format("to Refine"), 2025),
        record("cc", title.format("to Refine") + "!", 2021),
        record("dd", "A completely different paper about expert offloading", 2025),
    )
    out = folder.run("dupes").out
    assert "# 1 group(s) that may be one work" in out
    assert re.search(r"^titles 0\.\d{3} alike:\n  aa\|", out, re.MULTILINE)
    assert f"next: survey.py merge {folder.dir} aa bb  # if they are one work" in out
    _ = folder.judge("bb - keep")
    assert f"merge {folder.dir} bb aa " in folder.run("dupes").out
    assert "nothing to fold" in folder.run("merge").out
    assert len(folder.papers()) == 4
    undated = {**record("ee", title.format("for") + "?"), "year": None}
    folder.enter(undated)
    # Any year may be the year of ee. The most alike come first.
    commands = commands_in(folder.run("dupes").out)
    pairs = [set(argv[2:]) for argv in commands if argv[2:]]
    assert pairs[0] == {"aa", "ee"}
    assert sum("ee" in pair for pair in pairs) == 3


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
    assert commands_in(out) == [["merge", str(folder.dir), "a1", "a2", "a3"]]
    _ = folder.run("merge", "a1", "a2", "a3")
    assert "# 0 group(s) that may be" in folder.run("dupes").out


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
        (("frontier", "--full"), {"b1", "n1"}),
        (("frontier",), {"b1", "n1"}),
        (("discarded",), {"b3"}),
        (("keeps",), {"b2", "n2"}),
        (("core",), {"b2", "n2"}),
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
    assert "keep=2" in folder.run("status").out
    assert "# 0 group(s)" in folder.run("dupes").out
    _ = folder.run("discard-rest", "--max-conn", 1)
    assert decisions(folder) == {
        "b1": "discard",
        "b2": "keep",
        "b3": "discard",
        "n1": "discard",
        "n2": "keep",
    }


def test_blank_lines_in_the_files_are_passed_over(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep")
    folder.cite(("k1", "k2"))
    for name in ("papers.jsonl", "edges.jsonl"):
        path = folder.dir / name
        _ = path.write_text(f"\n{path.read_text(encoding='utf-8')}\n")
    assert "papers: 1   citations: 1" in folder.run("status").out


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_line_separator_in_a_text_is_no_end_of_a_record(
    folder: Folder, separator: str
) -> None:
    folder.enter({**KEEP, "abstract": f"One.{separator}Two."}, decision="keep")
    _ = folder.judge("k1 5 keep")
    assert "papers: 1" in folder.run("status").out
    assert folder.papers()["k1"]["relevance"] == 5


def test_a_paper_without_a_citation_count_counts_as_uncited(folder: Folder) -> None:
    folder.enter({**record("k1", "One"), "citationCount": None}, decision="keep")
    folder.enter({**record("k2", "Two"), "citationCount": None}, decision="keep")
    folder.cite(("k1", "k2"))
    keeps = folder.run("show", "keeps", "--full").out
    assert keeps.count("0 cites (? influential) · conn 1, weight 0.91") == 2
