from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Record, Runner


@pytest.mark.parametrize(
    "view", ["--frontier", "--compact", "--discarded", "--graph", "--keeps", "--core"]
)
def test_every_view_is_headed_by_the_target(folder: Folder, view: str) -> None:
    _ = folder.store("init", "--target", "Qwen3.5-35B-A3B (hybrid attention)")
    folder.enter(record("k1", "Keep paper on speculative experts"), decision="keep")
    done = folder.run("worksheet", view)
    assert done.out.startswith("# target: Qwen3.5-35B-A3B (hybrid attention)")


@pytest.mark.parametrize("view", ["--frontier", "--keeps"])
def test_a_folder_that_is_no_survey_has_no_views(
    tmp_path: Path, runner: Runner, view: str
) -> None:
    done = Folder(tmp_path / "nothing", runner).run("worksheet", view, code=1)
    assert "is not initialised" in done.err


def test_compact_lines_go_back_into_set_many(folder: Folder) -> None:
    folder.enter(*(record(f"{i}" * 8, f"Candidate {i}") for i in range(3)))
    out = folder.run("worksheet", "--frontier", "--compact").out
    ids = [m.group(1) for m in re.finditer(r"^([0-9a-f]{8})\|", out, re.MULTILINE)]
    assert sorted(ids) == ["00000000", "11111111", "22222222"]
    lines = "".join(f"{i} 3 maybe\n" for i in ids)
    _ = folder.store("set-many", stdin=lines)
    assert {paper["pass"] for paper in folder.papers().values()} == {1}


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


def listed(folder: Folder, *flags: object) -> list[str]:
    """The papers a view lists, in its order."""
    out = folder.run("worksheet", *flags).out
    return [
        m.group(1) or m.group(2)
        for m in re.finditer(r"`(\w\d)`|^(\w\d)\|", out, re.MULTILINE)
    ]


def test_the_frontier_ranks_rare_ties_to_keeps_above_many(linked: Folder) -> None:
    assert listed(linked, "--frontier") == ["c1", "c2", "c0"]
    assert listed(linked, "--frontier", "--compact") == ["c1", "c2", "c0"]
    out = linked.run("worksheet", "--frontier", "--compact").out
    assert "c1|2|2025|10|Niche\nc2|3|2025|100000|Famous\n" in out


def test_the_frontier_can_be_narrowed(linked: Folder) -> None:
    assert listed(linked, "--frontier", "--top", 1) == ["c1"]
    assert listed(linked, "--frontier", "--min-conn", 3) == ["c2"]
    assert listed(linked, "--frontier", "--keyword", "NICHE, famous") == ["c1", "c2"]
    assert listed(linked, "--frontier", "--exclude", "niche") == ["c2", "c0"]
    assert listed(linked, "--frontier", "--exclude", "niche, famous") == ["c0"]


def test_papers_as_near_to_the_keeps_come_by_their_citations(folder: Folder) -> None:
    folder.enter(record("c1", "Few", cites=1), record("c2", "Many", cites=99))
    assert listed(folder, "--frontier") == ["c2", "c1"]


def test_the_discards_are_ranked_and_searched_like_the_frontier(folder: Folder) -> None:
    folder.enter(record("k1", "Speculative keep"), decision="keep")
    folder.enter(
        record("d1", "Vision paper", cites=99),
        record("d2", "Speculative decoding"),
        record("d3", "Speculative sampling"),
        decision="discard",
    )
    folder.cite(("k1", "d3"))
    assert listed(folder, "--discarded") == ["d3", "d1", "d2"]
    assert listed(folder, "--discarded", "--top", 1) == ["d3"]
    flags = ("--keyword", "speculative", "--exclude", "sampling")
    assert listed(folder, "--discarded", *flags) == ["d2"]


def test_discards_as_near_to_the_keeps_come_by_their_citations(folder: Folder) -> None:
    folder.enter(record("d1", "Few", cites=1), decision="discard", relevance=2)
    folder.enter(record("d2", "Many", cites=99), decision="discard", relevance=1)
    assert listed(folder, "--discarded") == ["d2", "d1"]


def test_a_compact_row_is_short(folder: Folder) -> None:
    folder.enter(record("0123456789abcdef", "x" * 200))
    out = folder.run("worksheet", "--frontier", "--compact").out
    assert out.splitlines()[-1] == f"01234567|0|2025|10|{'x' * 110}"


@pytest.mark.parametrize(
    ("facts", "shown"),
    [
        ({"abstract": "word " * 100}, f"- {('word ' * 48)}…"),
        ({"abstract": "x" * 240}, f"- {'x' * 240}\n"),
        ({"tldr": {"text": "In short."}}, "- In short.\n"),
        ({"abstract": None, "tldr": None}, "- (no abstract/tldr)\n"),
        ({"externalIds": {"DOI": "10.1/x"}}, " · https://doi.org/10.1/x\n"),
        ({"url": "https://s2/p"}, " · https://s2/p\n"),
        ({"influentialCitationCount": 4}, " · 10 cites (infl 4)\n"),
        ({"venue": "ICML"}, "Lovelace et al., 2025 · ICML · 10 cites"),
        ({"authors": [{"name": "Ada Lovelace"}]}, "- Lovelace, 2025"),
    ],
)
def test_a_frontier_row_shows_the_best_there_is(
    folder: Folder, facts: Record, shown: str
) -> None:
    folder.enter({**record("c1", "A paper"), **facts})
    assert shown in folder.run("worksheet", "--frontier").out


def test_a_frontier_row_says_what_triage_needs(linked: Folder) -> None:
    out = linked.run("worksheet", "--frontier").out
    row = """### 1. Niche
- Lovelace et al., 2025 · preprint · w=0.87 · ↔2 keeps · 10 cites (infl ?)
- id `c1` · via search:q · https://arxiv.org/abs/2401.00001
- Abstract of Niche.
"""
    assert row in out


def test_the_graph_ranks_every_paper_tied_to_a_keep(linked: Folder) -> None:
    first, second, *equals = listed(linked, "--graph")
    assert (first, second, set(equals)) == ("c1", "c2", {"k1", "k2"})
    assert listed(linked, "--graph", "--top", 1) == ["c1"]
    _ = linked.store("set", "c1", "--decision", "maybe")
    out = linked.run("worksheet", "--graph").out
    assert "- w=0.87 ↔ 2 · [maybe    ] 2025 ·     10c · Niche  `c1`" in out
    assert "- w=0.26 ↔ 3 · [untriaged] 2025 · 100000c · Famous  `c2`" in out
    assert "- w=0.26 ↔ 1 · [keep     ] 2025 ·     50c · Keep one  `k1`" in out


def test_keeps_come_by_relevance_then_the_ones_still_to_read(linked: Folder) -> None:
    assert listed(linked, "--keeps") == ["k2", "k3", "k1", "k2", "k1"]
    out = linked.run("worksheet", "--keeps").out
    queue = "Action queue — 2 keep(s) not yet deep-read (pass < 2)\n- Keep two  `k2`\n"
    assert queue in out
    assert "- rel=4 pass 2 · 2025 · Keep read  `k3`" in out
    _ = linked.store("set-many", "--pass", 2, stdin="k1 3 keep\nk2 5 keep\n")
    assert "Action queue" not in linked.run("worksheet", "--keeps").out


def test_of_keeps_as_relevant_the_least_read_comes_first(folder: Folder) -> None:
    folder.enter(record("k1", "Read"), decision="keep", relevance=4)
    _ = folder.store("set", "k1", "--pass", 2)
    folder.enter(record("k2", "Unread", cites=1), decision="keep", relevance=4)
    first, second, _ = listed(folder, "--keeps")
    assert (first, second) == ("k2", "k1")


def test_the_core_is_the_keeps_to_read_next(linked: Folder) -> None:
    assert listed(linked, "--core") == ["k2", "k1"]
    assert listed(linked, "--core", "--budget", 1) == ["k2"]


def test_a_keep_nobody_rated_is_of_middling_relevance(folder: Folder) -> None:
    for pid, relevance in (("k2", 2), ("k3", None), ("k4", 4)):
        paper = record(pid, "Alone")
        folder.enter(paper, decision="keep", relevance=relevance)
    assert listed(folder, "--core") == ["k4", "k3", "k2"]


def test_the_core_weighs_relevance_and_ties_to_other_keeps(folder: Folder) -> None:
    folder.enter(record("k1", "Tied, of middling relevance"), decision="keep")
    folder.enter(record("k2", "Alone, relevant"), decision="keep", relevance=5)
    folder.enter(record("k3", "Alone, irrelevant"), decision="keep", relevance=1)
    folder.enter(record("k4", "Tied, irrelevant"), decision="keep", relevance=1)
    folder.cite(("k4", "k1"))
    assert listed(folder, "--core") == ["k1", "k2", "k4", "k3"]
    out = folder.run("worksheet", "--core").out
    assert " 1. rel=- · w=0.43 · 2025 · Tied, of middling relevance  `k1`" in out
