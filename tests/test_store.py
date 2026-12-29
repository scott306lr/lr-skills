from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, cast

import pytest

from tests.support import Folder, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Record, Runner

KEEP = record("k1", "Keep paper number one with title")


# -- init ----------------------------------------------------------------------------
def test_init_records_the_survey(folder: Folder) -> None:
    meta = folder.meta()
    assert meta["fields"] == [
        {"name": "Setting", "help": "models"},
        {"name": "Main result", "help": ""},
    ]
    assert meta["facets"] == {"guarantee": ["lossless", "lossy"]}
    assert meta["threads"]["A"] == {"name": "Alpha", "sub": "first"}
    assert meta["seed_queries"] == ["q1"]


def test_a_new_survey_has_every_file_and_no_papers(
    tmp_path: Path, runner: Runner
) -> None:
    new = Folder(tmp_path / "deep" / "survey", runner)
    done = new.store("init", "--thread", "C", "--facet", "kind=a, ,b")
    assert "question: (unset)" in done.out
    assert (new.papers(), new.edges()) == ({}, [])
    assert (new.dir / "notes").is_dir()
    assert (new.dir / ".cache").is_dir()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", new.meta()["created"])
    assert new.meta()["threads"] == {"C": {"name": "C", "sub": ""}}
    assert new.meta()["facets"] == {"kind": ["a", "b"]}


def test_init_says_what_the_survey_holds(folder: Folder) -> None:
    flags = ("--target", "Qwen", "--thread-keywords", "B=hybrid,deltanet")
    out = folder.store("init", *flags).out
    assert "target: Qwen" in out
    assert "seed queries: ['q1']" in out
    assert "survey fields: ['Setting', 'Main result']" in out
    assert "facets: {'guarantee': ['lossless', 'lossy']}" in out
    assert "threads: A=Alpha, B=Beta [hybrid,deltanet]" in out


def test_init_again_adds_and_replaces_by_name(folder: Folder) -> None:
    _ = folder.store("init", "--target", "Qwen")
    flags = ("--query", "q1", "--query", "q2")
    done = folder.store("init", "--field", "Setting:hardware", *flags)
    assert "question: Q?" in done.out
    meta = folder.meta()
    assert [(f["name"], f["help"]) for f in meta["fields"]] == [
        ("Main result", ""),
        ("Setting", "hardware"),
    ]
    assert meta["seed_queries"] == ["q1", "q2"]
    assert meta["target"] == "Qwen"


def test_init_again_keeps_all_it_is_not_given(folder: Folder) -> None:
    folder.set_meta(
        created="2020-01-02",
        must_include={"2601.22484": None},
        auto_rules=[{"count": 1}],
        traces=[{"round": 1}],
        facet_rules={"guarantee": "Lossless is exact."},
        extra="a key no script knows",
    )
    before = folder.meta()
    more = ("--facet", "kind=draft, tree", "--facet-rule", "kind=As it says.")
    _ = folder.store("init", "--question", "Où ?", "--query", "q2", *more)
    facets = {"guarantee": ["lossless", "lossy"], "kind": ["draft", "tree"]}
    rules = {"guarantee": "Lossless is exact.", "kind": "As it says."}
    given = {"question": "Où ?", "seed_queries": ["q1", "q2"]}
    after = {**before, **given, "facets": facets, "facet_rules": rules}
    assert folder.meta() == after
    _ = folder.store("init", "--facet", "kind=other")
    assert folder.meta() == {**after, "facets": {**facets, "kind": ["other"]}}


def test_init_again_leaves_the_papers_alone(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep")
    folder.cite(("k1", "k1b"))
    _ = folder.store("init", "--target", "Qwen")
    assert folder.meta()["target"] == "Qwen"
    assert (list(folder.papers()), folder.edges()) == (["k1"], [("k1", "k1b")])


def test_thread_keywords_need_their_thread_and_outlive_its_renaming(
    folder: Folder,
) -> None:
    before = folder.files()
    done = folder.store("init", "--thread-keywords", "Z=foo", "--target", "T", code=1)
    assert "no thread 'Z'" in done.err
    assert folder.files() == before
    _ = folder.store("init", "--thread-keywords", "B=hybrid, deltanet")
    _ = folder.store("init", "--thread", "B:Beta:renamed")
    keywords = ["hybrid", "deltanet"]
    thread = {"name": "Beta", "sub": "renamed", "keywords": keywords}
    assert folder.meta()["threads"]["B"] == thread


# -- triage --------------------------------------------------------------------------
@pytest.fixture
def frontier(folder: Folder) -> Folder:
    """Three papers nobody has looked at."""
    folder.enter(
        record("aaaa1111", "First candidate paper title here"),
        record("aaaa2222", "Second candidate paper title here"),
        record("bbbb3333", "Third candidate on speculative decoding"),
    )
    return folder


def passes(folder: Folder) -> dict[str, int]:
    return {pid: p["pass"] for pid, p in folder.papers().items()}


def decisions(folder: Folder) -> dict[str, str | None]:
    return {pid: p["decision"] for pid, p in folder.papers().items()}


def test_set_changes_what_it_is_given(frontier: Folder) -> None:
    flags = ("--relevance", 5, "--decision", "keep", "--thread", "A")
    done = frontier.store("set", "aaaa1111", *flags)
    assert "relevance=5 decision=keep pass=0 thread=A" in done.out
    _ = frontier.store("set", "aaaa1111", "--pass", 2)
    assert frontier.papers()["aaaa1111"]["thread"] == "A"
    _ = frontier.store("set", "aaaa1111", "--thread", "")
    paper = frontier.papers()["aaaa1111"]
    assert (paper["relevance"], paper["decision"], paper["thread"]) == (5, "keep", None)
    assert frontier.papers()["aaaa1111"]["pass"] == 2


# What a paper and meta.json may hold beside what triage sets, "extra" being a key
# that no script knows.
KEPT = {
    "traced_back": True,
    "traced_fwd": True,
    "hub_skipped": 9000,
    "extra": ["kept"],
}


@pytest.mark.parametrize(
    ("command", "stdin", "changed"),
    [
        (("set", "aaaa1111", "--relevance", 5), "", {"relevance": 5}),
        (
            ("set-many",),
            "aaaa1 5 keep A\n",
            {"relevance": 5, "decision": "keep", "thread": "A", "pass": 1},
        ),
        (
            ("discard-rest", "--all", "--reviewed", "--unless-title", "candidate 2"),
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
    _ = folder.store(command[0], *command[1:], stdin=stdin)
    _ = folder.store("set", "aaaa1111")  # reads what the first one wrote
    assert "Zoë Ångström" in folder.files()["papers.jsonl"]  # not as an escape
    assert folder.papers()["aaaa1111"] == {**papers["aaaa1111"], **changed}
    assert folder.papers()["bbbb2222"] == papers["bbbb2222"]
    after = {k: v for k, v in folder.meta().items() if k != "auto_rules"}
    assert after == meta


@pytest.mark.parametrize(
    ("command", "flags"),
    [
        ("set", ("aaaa1111", "--decision", "kepe")),
        ("set", ("aaaa1111", "--relevance", 6)),
        ("set", ("aaaa1111", "--pass", 4)),
        ("set-many", ("--pass", 4)),
    ],
)
def test_a_value_triage_does_not_know_is_refused(
    frontier: Folder, command: str, flags: tuple[object, ...]
) -> None:
    before = frontier.files()
    done = frontier.store(command, *flags, stdin="aaaa1111 5 keep\n", code=2)
    assert "invalid choice" in done.err
    assert frontier.files() == before


def test_set_needs_a_paper_of_the_survey(frontier: Folder) -> None:
    done = frontier.store("set", "zzzz", "--decision", "keep", code=1)
    assert done.err == "no such paper: zzzz"


def test_set_many_takes_short_ids_and_threads(frontier: Folder) -> None:
    lines = "# a comment\n\naaaa1 5 keep A\nbbbb 2 discard  # another\n"
    done = frontier.store("set-many", stdin=lines)
    assert "set 2 paper(s): discard=1, keep=1; frontier now 1" in done.out
    paper = frontier.papers()["aaaa1111"]
    assert (paper["decision"], paper["thread"]) == ("keep", "A")
    assert frontier.papers()["bbbb3333"]["decision"] == "discard"
    assert passes(frontier) == {"aaaa1111": 1, "aaaa2222": 0, "bbbb3333": 1}


def test_set_many_never_lowers_a_pass_or_clears_a_thread(frontier: Folder) -> None:
    _ = frontier.store("set", "aaaa1111", "--pass", 3, "--thread", "A")
    _ = frontier.store("set-many", stdin="aaaa1 5 keep\n")
    _ = frontier.store("set-many", "--pass", 2, stdin="aaaa1 5 keep\nbbbb 5 keep\n")
    assert passes(frontier) == {"aaaa1111": 3, "aaaa2222": 0, "bbbb3333": 2}
    assert frontier.papers()["aaaa1111"]["thread"] == "A"


def test_set_can_take_a_pass_back(frontier: Folder) -> None:
    _ = frontier.store("set", "aaaa1111", "--pass", 2)
    _ = frontier.store("set", "aaaa1111", "--pass", 1)
    assert passes(frontier)["aaaa1111"] == 1


def test_lines_about_one_paper_count_one_after_the_other(frontier: Folder) -> None:
    done = frontier.store("set-many", stdin="aaaa1 5 keep A\naaaa1 3 maybe\n")
    assert "set 2 paper(s): keep=1, maybe=1" in done.out
    paper = frontier.papers()["aaaa1111"]
    assert (paper["relevance"], paper["decision"]) == (3, "maybe")
    assert paper["thread"] == "A"


def test_papers_are_kept_by_relevance_then_citations(folder: Folder) -> None:
    folder.enter(record("a", "Untriaged"), record("b", "Famous", cites=99))
    folder.enter(record("c", "Of little use"), relevance=2)
    _ = folder.store("set", "a", "--thread", "A")
    assert list(folder.papers()) == ["c", "b", "a"]


def test_a_full_id_is_no_prefix(folder: Folder) -> None:
    folder.enter(record("aa", "One paper"), record("aaa", "Another paper"))
    _ = folder.store("set-many", stdin="aa 5 keep\n")
    assert decisions(folder) == {"aa": "keep", "aaa": None}


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("aaaa 3 keep", "line 2: ambiguous prefix 'aaaa'"),
        ("zzzz 3 keep", "line 2: not in graph: zzzz"),
        ("bbbb 5 keeep", "line 2: decision must be keep|maybe|discard"),
        ("bbbb 9 keep", "line 2: relevance must be 1-5"),
        ("bbbb 12 keep", "line 2: relevance must be 1-5"),
        ("bbbb keep", "line 2: want 'ID REL DECISION [THREAD]'"),
    ],
)
def test_set_many_writes_nothing_when_a_line_is_wrong(
    frontier: Folder, line: str, problem: str
) -> None:
    before = frontier.files()
    done = frontier.store("set-many", stdin=f"aaaa1 5 keep\n{line}\n", code=1)
    assert problem in done.err
    assert "nothing written" in done.err
    assert frontier.files() == before


def test_a_rule_discards_papers_with_few_connections_to_keeps(frontier: Folder) -> None:
    frontier.enter(KEEP, record("k2", "Keep paper number two"), decision="keep")
    frontier.cite(("k1", "aaaa1111"), ("aaaa1111", "k2"), ("k1", "aaaa2222"))
    done = frontier.store("discard-rest", "--max-conn", 1, "--unless-title", "SPECULAT")
    assert "discarded 1 by rule; 2 stay on the frontier" in done.out
    kept = {"k1": "keep", "k2": "keep", "aaaa1111": None, "bbbb3333": None}
    assert decisions(frontier) == {**kept, "aaaa2222": "discard"}
    why = frontier.papers()["aaaa2222"]["triage_rule"]
    assert why == "discard-rest max_conn=1"
    (rule,) = frontier.meta()["auto_rules"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", str(rule.pop("date")))
    settings = {"max_conn": 1, "all": False, "unless_title": "SPECULAT"}
    assert rule == {**settings, "count": 1, "reviewed": False}
    unread = "1 frontier papers with ≤1 keep connections and titles not matching"
    assert unread in frontier.store("stats", "--provenance").out


def test_a_rule_on_read_titles_is_recorded_as_reviewed(frontier: Folder) -> None:
    _ = frontier.store("discard-rest", "--max-conn", 9, "--reviewed")
    why = frontier.papers()["aaaa1111"]["triage_rule"]
    assert why == "discard-rest max_conn=9 (title-reviewed)"
    (rule,) = frontier.meta()["auto_rules"]
    assert (rule["all"], rule["max_conn"], rule["reviewed"]) == (False, 9, True)
    stats = frontier.store("stats", "--provenance").out
    assert "Title-reviewed bulk discards:** 3 papers" in stats
    assert "without a per-paper read" not in stats


def test_every_rule_stays_on_record(frontier: Folder) -> None:
    earlier = {"date": "2026-01-02", "max_conn": 1, "count": 7}
    frontier.set_meta(auto_rules=[earlier])
    _ = frontier.store("discard-rest", "--max-conn", 0)
    first, second = frontier.meta()["auto_rules"]
    assert (first, second["count"]) == (earlier, 3)


def test_a_rule_leaves_what_someone_has_judged_or_read(frontier: Folder) -> None:
    _ = frontier.store("set", "aaaa1111", "--decision", "keep")  # its pass is still 0
    _ = frontier.store("set", "aaaa2222", "--pass", 1)
    assert "frontier (untriaged): 1" in frontier.store("stats").out
    listed = frontier.run("worksheet", "--frontier", "--compact").out
    assert "bbbb3333|" in listed
    assert "aaaa" not in listed
    _ = frontier.store("discard-rest", "--max-conn", 1)
    assert decisions(frontier) == {
        "aaaa1111": "keep",
        "aaaa2222": None,
        "bbbb3333": "discard",
    }


def test_a_dry_run_writes_nothing(frontier: Folder) -> None:
    before = frontier.files()
    done = frontier.store("discard-rest", "--max-conn", 0, "--dry-run")
    assert "would discard 3" in done.out
    assert frontier.files() == before


def test_the_whole_frontier_goes_only_after_a_review(frontier: Folder) -> None:
    done = frontier.store("discard-rest", "--all", code=1)
    assert "needs --reviewed" in done.err
    done = frontier.store(
        "discard-rest", "--all", "--reviewed", "--max-conn", 1, code=1
    )
    assert "exactly one of" in done.err
    assert "exactly one of" in frontier.store("discard-rest", code=1).err
    assert set(decisions(frontier).values()) == {None}

    flags = ("--all", "--reviewed", "--unless-title", "speculat")
    _ = frontier.store("discard-rest", *flags)
    found = decisions(frontier)
    assert [pid for pid, decision in found.items() if not decision] == ["bbbb3333"]
    why = frontier.papers()["aaaa1111"]["triage_rule"]
    assert why == "discard-rest all (title-reviewed)"
    (rule,) = frontier.meta()["auto_rules"]
    assert (rule["all"], rule["reviewed"], rule["count"]) == (True, True, 2)
    stats = frontier.store("stats", "--provenance").out
    assert "Title-reviewed bulk discards:** 2 papers" in stats
    assert "without a per-paper read" not in stats


# -- papers the user named -----------------------------------------------------------
def test_a_rule_spares_the_papers_the_user_named(frontier: Folder) -> None:
    frontier.set_meta(must_include={"2606.13705": "bbbb3333"})
    done = frontier.store("discard-rest", "--all", "--reviewed")
    assert "discarded 2 by rule; 1 stay on the frontier" in done.out
    assert decisions(frontier)["bbbb3333"] is None


def test_stats_name_a_paper_s2_does_not_have(frontier: Folder) -> None:
    named = {"2606.13705": "aaaa1111", "arXiv:2606.13705": "aaaa1111"}
    frontier.set_meta(must_include={**named, "2601.22484": None})
    out = frontier.store("stats", "--provenance").out
    assert "must-include not in S2: 2601.22484. Read each outside" in out
    # Two spellings of one paper count once.
    assert "2 paper(s) named by id; not in S2: 2601.22484." in out


def test_a_named_paper_is_followed_through_a_merge(frontier: Folder) -> None:
    frontier.enter(record("cccc4444", "Not this one", cites=99), aliases=["other"])
    frontier.set_meta(must_include={"2606.13705": "aaaa1111"})
    _ = frontier.store("merge", "aaaa2222", "aaaa1111")
    assert "must-include" not in frontier.store("stats").out
    _ = frontier.store("set", "aaaa2222", "--decision", "discard")
    out = frontier.store("stats", "--provenance").out
    assert "► must-include discarded: 2606.13705. Re-triage" in out
    assert "1 paper(s) named by id; discarded: 2606.13705." in out


def test_list_filters_and_ranks(frontier: Folder) -> None:
    frontier.enter(record("dddd5555", "Fifth candidate", cites=50))
    frontier.enter(record("cccc4444", "Fourth candidate", cites=99))
    _ = frontier.store("set-many", stdin="aaaa1 3 keep\nbbbb 5 keep\naaaa2 4 maybe\n")

    def listed(*flags: object) -> list[str]:
        done = frontier.store("list", *flags)
        found = re.findall(r"  (\w{8})  \w+ candidate", done.out)
        assert f"{len(found)} paper(s)" in done.err
        return cast("list[str]", found)

    ranked = ["bbbb3333", "aaaa2222", "aaaa1111", "cccc4444", "dddd5555"]
    assert listed() == ranked
    assert listed("--decision", "keep") == ["bbbb3333", "aaaa1111"]
    assert listed("--min-relevance", 4) == ["bbbb3333", "aaaa2222"]
    assert listed("--pass", 0) == ["cccc4444", "dddd5555"]
    row = "[maybe  ] rel=4 p1     10c  2025  aaaa2222  Second candidate paper"
    assert row in frontier.store("list").out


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
    done = doubled.store("dupes")
    assert ("keep1" in done.out, "dup22" in done.out) == (True, True)
    assert "1 duplicate group" in done.err
    assert doubled.files() == before


def test_merging_duplicates_keeps_the_best_triage_and_the_edges(
    doubled: Folder,
) -> None:
    _ = doubled.store("dupes", "--merge")
    papers = doubled.papers()
    assert set(papers) == {"dup22", "other"}
    assert (papers["dup22"]["pass"], papers["dup22"]["relevance"]) == (2, 5)
    assert papers["dup22"]["aliases"] == ["keep1"]
    edges = (doubled.dir / "edges.jsonl").read_text(encoding="utf-8")
    assert edges == '{"src": "other", "dst": "dup22", "rel": "cites"}\n'
    stats = doubled.store("stats", "--provenance").out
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
    _ = folder.store("merge", "a1", "b2")
    assert decisions(folder) == {"a1": kept}


@pytest.mark.parametrize(("into", "gone"), [("weak1", "best2"), ("best2", "weak1")])
def test_a_merge_keeps_the_best_of_both_whichever_way_it_goes(
    folder: Folder, into: str, gone: str
) -> None:
    weak = {"decision": "maybe", "relevance": 2, "pass": 1, "traced_back": True}
    best = {"decision": "keep", "relevance": 4, "pass": 2, "traced_fwd": True}
    folder.enter(record("weak1", "One"), **weak, aliases=["old1"])
    folder.enter(record("best2", "Two"), **best, aliases=["old2", "weak1"], thread="B")
    _ = folder.store("merge", into, into, gone)
    ((pid, paper),) = folder.papers().items()
    assert (pid, folder.papers()[pid]["pass"]) == (into, 2)
    assert (paper["decision"], paper["relevance"], paper["thread"]) == ("keep", 4, "B")
    assert (paper["traced_back"], paper["traced_fwd"]) == (True, True)
    assert sorted(paper["aliases"]) == sorted(["old1", "old2", gone])


def test_a_merge_keeps_the_thread_a_paper_has(folder: Folder) -> None:
    folder.enter(record("one", "One"), thread="A")
    folder.enter(record("two", "Two"), thread="B")
    _ = folder.store("merge", "one", "two")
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
    _ = folder.store("dupes", "--merge")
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
    _ = folder.store("dupes", "--merge")
    assert set(folder.papers()) == {"two"}


def test_a_doi_or_a_long_title_and_its_year_mark_duplicates(folder: Folder) -> None:
    folder.enter({**record("d1", "One name"), "externalIds": {"DOI": "10.1/X"}})
    folder.enter({**record("d2", "Another"), "externalIds": {"DOI": "10.1/x"}})
    folder.enter(record("t1", "Sorting: a Survey of Everything"))
    folder.enter(record("t2", "Sorting, A Survey Of Everything"))
    folder.enter(record("t3", "Sorting, A Survey Of Everything", year=2020))
    folder.enter(record("s1", "Mixture-of-Experts"), record("s2", "Mixture of Experts"))
    done = folder.store("dupes")
    assert "2 duplicate group(s)" in done.err
    found = {m[1] for m in re.finditer(r"p0 (\w\d)  ", done.out)}
    assert found == {"d1", "d2", "t1", "t2"}


def test_groups_of_duplicates_that_overlap_become_one_paper(folder: Folder) -> None:
    both = {"ArXiv": "2401.1", "DOI": "10.1/x"}
    folder.enter(record("one", "One", arxiv="2401.1"), decision="keep")
    folder.enter({**record("two", "Two"), "externalIds": both})
    folder.enter({**record("six", "Six"), "externalIds": {"DOI": "10.1/x"}})
    # Folding `one` and `two` first takes away the DOI that ties `six` to `two`.
    done = folder.store("dupes", "--merge")
    assert set(folder.papers()) == {"one"}
    assert done.out.count("kept one (One)") == 2


def test_papers_can_be_merged_by_hand(doubled: Folder) -> None:
    _ = doubled.store("merge", "keep1", "dup2")
    paper = doubled.papers()["keep1"]
    assert (paper["decision"], paper["thread"]) == ("keep", "A")
    assert doubled.edges() == [("other", "keep1")]


def test_a_merge_of_several_papers_moves_the_edges_of_each(folder: Folder) -> None:
    one, two, three, other = (record(p, f"Paper {p}") for p in ("p1", "p2", "p3", "o"))
    folder.enter(one, two, three, other)
    folder.cite(("o", "p2"), ("p3", "o"))
    _ = folder.store("merge", "p1", "p2", "p3")
    assert set(folder.papers()) == {"p1", "o"}
    assert folder.edges() == [("o", "p1"), ("p1", "o")]


def test_a_merge_of_an_unknown_paper_changes_nothing(doubled: Folder) -> None:
    before = doubled.files()
    done = doubled.store("merge", "keep1", "zzzz", code=1)
    assert "not in graph: zzzz" in done.err
    assert doubled.files() == before


def test_near_titles_in_adjacent_years_are_reported_and_never_merged(
    folder: Folder,
) -> None:
    title = (
        "Speculative Verification: Exploiting Information Gain {} Speculative Decoding"
    )
    folder.enter(
        record("aa", title.format("for"), 2026, cites=20),
        record("bb", title.format("to Refine"), 2025),
        record("cc", title.format("to Refine") + "!", 2021),
        record("dd", "A completely different paper about expert offloading", 2025),
    )
    done = folder.store("dupes", "--fuzzy")
    assert "merge aa bb?" in done.out
    assert "1 fuzzy pair(s)" in done.err  # cc is four years off
    _ = folder.store("set", "bb", "--decision", "keep")
    assert "merge bb aa?" in folder.store("dupes", "--fuzzy").out
    done = folder.store("dupes", "--fuzzy", "--merge", code=1)
    assert "--fuzzy only reports" in done.err
    assert len(folder.papers()) == 4
    done = folder.store("dupes", "--fuzzy", "--threshold", "0.99")
    assert "0 fuzzy pair(s)" in done.err
    undated = {**record("ee", title.format("for") + "?"), "year": None}
    folder.enter(undated)
    done = folder.store("dupes", "--fuzzy")
    # Any year may be the year of ee. The most alike come first.
    pairs = [{m[1], m[2]} for m in re.finditer(r"merge (\w+) (\w+)\?", done.out)]
    assert pairs[0] == {"aa", "ee"}
    assert sum("ee" in pair for pair in pairs) == 3


# -- stats ---------------------------------------------------------------------------
def stats_after(folder: Folder, *sources: int) -> str:
    """What stats say when these many sources were traced round by round."""
    rounds = [{"round": n, "sources": traced} for n, traced in enumerate(sources, 1)]
    folder.set_meta(traces=rounds)
    return folder.store("stats").out


def test_stats_count_the_papers(frontier: Folder) -> None:
    frontier.enter(KEEP, decision="keep")
    out = frontier.store("stats").out
    assert "papers: 4   edges: 0   frontier (untriaged): 3" in out
    assert "keep=1, —=3" in out
    assert "new keeps by round: r0=1" in out


def test_two_rounds_without_a_new_keep_saturate(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep", traced_back=True, traced_fwd=True)
    assert "stalled: 1/2" in stats_after(folder, 5)
    assert "SATURATED: 2 consecutive traced round(s)" in stats_after(folder, 5, 3)
    assert "stalled: 2/3" in folder.store("stats", "--k", 3).out


def test_a_keep_from_after_the_last_round_is_still_to_be_traced(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep", traced_back=True, traced_fwd=True)
    folder.enter(record("k2", "A hub"), decision="keep", hub_skipped=9000)
    assert "SATURATED: " in stats_after(folder, 5, 3)
    folder.enter(record("k3", "Seeded when the question changed"), decision="keep")
    out = folder.store("stats").out
    assert "SATURATED but for 1 keep(s) not traced both ways: 2 consecutive" in out
    assert "Trace them, unless you left them out on purpose" in out


def test_a_round_that_traced_nothing_is_no_evidence(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep")
    assert "converging: 1/2" in stats_after(folder, 5, 0)


def test_nothing_is_saturated_while_a_paper_waits_to_be_judged(
    frontier: Folder,
) -> None:
    frontier.enter(KEEP, decision="keep")
    assert "not known yet: 3 paper(s) wait" in stats_after(frontier, 5, 3)
    _ = frontier.store("discard-rest", "--all", "--reviewed")
    assert "SATURATED" in frontier.store("stats").out


def test_a_round_with_a_new_keep_means_go_on(folder: Folder) -> None:
    folder.enter(KEEP, decision="keep", round=2)
    assert "keep looping" in stats_after(folder, 5, 3)


@pytest.mark.parametrize(
    ("traced", "verdict"),
    [
        ({"traced_back": True, "traced_fwd": True}, "converging, stalled: 1/2"),
        ({"hub_skipped": 9000}, "converging, stalled: 1/2"),
        ({"traced_back": True}, "converging: 1/2"),
        ({"traced_fwd": True}, "converging: 1/2"),
    ],
)
def test_convergence_with_no_keep_left_to_trace_is_stalled(
    folder: Folder, traced: Record, verdict: str
) -> None:
    folder.enter(KEEP, decision="keep", **traced)
    folder.enter(record("m1", "Nobody traces a maybe"), decision="maybe")
    assert verdict in stats_after(folder, 5)


def test_stats_describe_the_last_trace(folder: Folder) -> None:
    last = {"round": 1, "direction": "both", "sources": 3, "discovered": 40, "new": 10}
    folder.set_meta(traces=[{"round": 0}, {**last, "saturation": 0.75}])
    out = folder.store("stats").out
    assert "last trace: both from 3 src → 40 found, 10 new raw papers" in out
    assert "(raw-paper saturation 0.75" in out
    folder.set_meta(traces=[{"sources": 3}])  # from before rounds had numbers
    assert "convergence signal unavailable" in folder.store("stats").out


def test_discards_that_match_a_thread_are_pointed_out(folder: Folder) -> None:
    folder.enter(
        record("d1", "SpecLA: speculative decoding for hybrid linear attention"),
        record("d2", "Unrelated vision transformer pretraining study"),
        decision="discard",
    )
    folder.enter(record("k1", "A hybrid that was kept"), decision="keep")
    assert "keywords match" not in folder.store("stats").out
    _ = folder.store("init", "--thread-keywords", "B=hybrid,deltanet")
    out = folder.store("stats").out
    assert "thread B keywords match 1 discarded paper(s)" in out
    _ = folder.store("init", "--thread-keywords", "B=Hybrid,VISION")
    assert "thread B keywords match 2 discarded" in folder.store("stats").out
    assert "--discarded --keyword hybrid,deltanet" in out


def test_the_provenance_for_a_summary_comes_from_the_folder(folder: Folder) -> None:
    folder.enter(KEEP, record("k2", "Keep two"), decision="keep", round=1)
    folder.enter(record("k3", "Keep three"), decision="keep", **{"pass": 2})
    folder.enter(record("k4", "Of no known round"), decision="keep", round=None)
    folder.enter(record("d1", "Out"), decision="discard", aliases=["d2", "d3"])
    folder.enter(record("n1", "Unread"))
    folder.cite(("k1", "k2"), ("k2", "k3"))
    by_rule = {"date": "2026-01-02", "max_conn": 1, "count": 7, "reviewed": False}
    by_eye = {"all": True, "count": 5, "reviewed": True}
    folder.set_meta(
        traces=[{"round": 1, "sources": 3}, {"round": 2, "sources": 0}],
        auto_rules=[by_rule, {**by_rule, "unless_title": "moe"}, by_eye, by_eye],
    )
    out = folder.store("stats", "--provenance").out
    footer = f"""

- **Store:** `{folder.dir}`: 6 papers, 2 citation edges.
- **Seeding:** 1 queries.
- **Tracing:** 1 counted round(s); new keeps by round: r0=1, r1=2 (stop rule k=2).
- **Triage:** 1 discard, 4 keep, 1 —.
- **Keep-pile depth:** pass 1: 3, pass 2: 1.
- **Rule-based discard (2026-01-02):** 7 frontier papers with ≤1 keep connections \
were discarded without a per-paper read.
- **Rule-based discard (2026-01-02):** 7 frontier papers with ≤1 keep connections \
and titles not matching `moe` were discarded without a per-paper read.
- **Title-reviewed bulk discards:** 10 papers in 2 batch(es), read in the compact \
worksheet and judged off-topic.
- **Duplicates folded:** 2 S2 record(s) merged into existing nodes as aliases.
"""
    assert out.rstrip().endswith(footer.rstrip())
    assert "**Store:**" not in folder.store("stats").out
    assert "new keeps by round: r0=1, r1=2, r?=1" in out
    assert "pass:     0=1, 1=4, 2=1" in out


# -- folders from before a field existed ---------------------------------------------
@pytest.mark.parametrize(
    ("view", "shown"),
    [
        (("--frontier",), {"b1", "n1"}),
        (("--frontier", "--compact"), {"b1", "n1"}),
        (("--discarded",), {"b3"}),
        (("--keeps",), {"b2", "n2"}),
        (("--core",), {"b2", "n2"}),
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
    listed = re.finditer(r"\b[bn]\d\b", folder.run("worksheet", *view).out)
    assert {found.group() for found in listed} == shown
    assert "2 note(s) created" in folder.run("notes").out
    assert "keep=2" in folder.store("stats").out
    assert "0 duplicate group(s)" in folder.store("dupes").err
    _ = folder.store("discard-rest", "--max-conn", 1)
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
    assert "papers: 1   edges: 1" in folder.store("stats").out


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_line_separator_in_a_text_is_no_end_of_a_record(
    folder: Folder, separator: str
) -> None:
    folder.enter({**KEEP, "abstract": f"One.{separator}Two."}, decision="keep")
    _ = folder.store("set", "k1", "--pass", 2)
    assert "papers: 1" in folder.store("stats").out
    assert folder.papers()["k1"]["pass"] == 2


def test_a_paper_without_a_citation_count_counts_as_uncited(folder: Folder) -> None:
    folder.enter({**record("k1", "One"), "citationCount": None}, decision="keep")
    folder.enter({**record("k2", "Two"), "citationCount": None}, decision="keep")
    folder.cite(("k1", "k2"))
    assert folder.store("list").out.count(" 0c  2025") == 2
    hubs = folder.run("worksheet", "--graph").out
    assert hubs.count("w=0.91 ↔ 1 ·") == hubs.count(" 0c ·") == 2
