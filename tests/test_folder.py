"""What holds for a survey folder whichever script works on it: the folders people
already have open and keep all that is in them, a change is made whole or not at all,
and none undoes another."""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from typing import TYPE_CHECKING, cast

import pytest
from folder import Survey, Triage
from world import World

from tests.support import SCRIPTS, Folder, record

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import Outside, Record, Runner

# What the scripts write today, with "ours" for a key that none of them knows. The
# second paper and the first round are as the first versions left them.
PAPERS = """\
{"paperId": "aaaa1111", "title": "Zoë\u2019s Experts: Routing at Scale, a Study", \
"year": 2025, "authors": ["Zoë Ångström", "Alan Turing"], "venue": "ICML", \
"citationCount": 12, "referenceCount": 30, "influentialCitationCount": 2, \
"externalIds": {"ArXiv": "2501.00001", "DOI": "10.1/x"}, "url": "https://s2/a", \
"abstract": "Long.", "tldr": {"text": "Short."}, "relevance": 5, "decision": "keep", \
"pass": 2, "role": "seed", "thread": "A", "discovered_via": "search:q", "round": 0, \
"added": "2026-01-02", "traced_back": true, "traced_fwd": true, \
"aliases": ["eeee5555"], "ours": ["kept"]}
{"paperId": "bbbb2222", "title": "An Older Paper", "decision": "keep", \
"authors": [{"authorId": "7", "name": "Grace Hopper"}], "relevance": 3, "pass": 1}
{"paperId": "cccc3333", "title": "Read by title", "year": 2024, "authors": [], \
"citationCount": 3, "relevance": 1, "decision": "discard", "pass": 1, "round": 1, \
"triage_rule": "discard-rest max_conn=1"}
{"paperId": "dddd4444", "title": "On the edge", "year": 2026, "authors": ["A B"], \
"citationCount": 0, "externalIds": null, "tldr": null, "relevance": null, \
"decision": null, "pass": 0, "thread": null, "round": 1}
"""
EDGES = """\
{"src": "aaaa1111", "dst": "bbbb2222", "rel": "cites", "ours": "kept"}
{"src": "dddd4444", "dst": "aaaa1111", "rel": "cites"}
{"src": "dddd4444", "dst": "bbbb2222", "rel": "cites"}
"""
META = """\
{
  "created": "2026-01-02",
  "question": "Où ?",
  "target": "Qwen",
  "seed_queries": ["q"],
  "must_include": {"2501.00001": "eeee5555", "2601.22484": null},
  "fields": [{"name": "Setting", "help": "models", "ours": "kept"}],
  "facets": {"guarantee": ["lossless", "lossy"]},
  "facet_rules": {"guarantee": "Lossless is exact.", "gone": "Of no facet."},
  "threads": {"A": {"name": "Alpha", "sub": "", "keywords": ["moe"], "ours": "kept"},
              "B": {"name": "Beta"}},
  "auto_rules": [{"date": "2026-01-03", "max_conn": 1, "all": false,
                  "unless_title": null, "count": 1, "reviewed": false}],
  "traces": [{"direction": "both", "sources": 1, "discovered": 4, "new": 1,
              "saturation": 0.75}],
  "trace_partial": {
    "finished": {"bbbb2222:backward": {"found": 2, "new": 1, "no_refs": true,
                                       "recovered": true}},
    "edges": 2
  },
  "ours": {"kept": true}
}
"""


@pytest.fixture
def old(tmp_path: Path, runner: Runner) -> Folder:
    folder = Folder(tmp_path / "old", runner)
    folder.dir.mkdir()
    for name, text in (("papers", PAPERS), ("edges", EDGES)):
        _ = (folder.dir / f"{name}.jsonl").write_text(text, encoding="utf-8")
    _ = (folder.dir / "meta.json").write_text(META, encoding="utf-8")
    return folder


def rows(folder: Folder, name: str) -> list[Record]:
    text = (folder.dir / name).read_text(encoding="utf-8")
    return [cast("Record", json.loads(line)) for line in text.splitlines()]


def test_a_folder_people_already_have_opens(old: Folder) -> None:
    out = old.store("stats", "--provenance").out
    assert "papers: 4   edges: 3   frontier (untriaged): 1" in out
    assert "new keeps by round: r0=1, r?=1" in out
    assert "last trace: both from 1 src → 4 found, 1 new" in out
    assert "2 paper(s) named by id; not in S2: 2601.22484." in out
    assert "Rule-based discard (2026-01-03):** 1 frontier papers" in out
    out = old.run("worksheet", "--frontier").out
    assert out.startswith("# target: Qwen")
    assert "↔2 keeps" in out
    assert "2 note(s) created" in old.run("notes").out
    note = old.note("bbbb2222").read_text(encoding="utf-8")
    assert "authors: Grace Hopper\n" in note
    assert "guarantee:   # one of: lossless | lossy. Lossless is exact.\n" in note


def test_a_change_keeps_what_an_old_folder_holds(old: Folder) -> None:
    papers = {row["paperId"]: row for row in rows(old, "papers.jsonl")}
    edges = rows(old, "edges.jsonl")
    meta = cast("Record", json.loads(META))
    _ = old.store("set", "dddd4444", "--thread", "B")
    _ = old.store("init", "--thread", "C:Gamma", "--field", "Cost")
    papers["dddd4444"]["thread"] = "B"
    assert {row["paperId"]: row for row in rows(old, "papers.jsonl")} == papers
    assert rows(old, "edges.jsonl") == edges
    threads = cast("Record", meta["threads"])
    threads["C"] = {"name": "Gamma", "sub": ""}
    cast("list[Record]", meta["fields"]).append({"name": "Cost", "help": ""})
    assert cast("Record", cast("object", old.meta())) == meta


def test_a_new_name_for_a_thread_keeps_the_rest_of_it(old: Folder) -> None:
    _ = old.store("init", "--thread", "A:Aleph")
    thread = {"name": "Aleph", "sub": "", "keywords": ["moe"], "ours": "kept"}
    assert old.meta()["threads"]["A"] == thread


def test_the_rule_of_a_facet_can_be_taken_back(old: Folder) -> None:
    _ = old.store("init", "--facet-rule", "guarantee=")
    _ = old.run("notes", "--id", "aaaa1111")
    note = old.note("aaaa1111").read_text(encoding="utf-8")
    assert "guarantee:   # one of: lossless | lossy\n" in note


def test_a_round_that_an_older_run_left_open_is_finished(
    old: Folder, outside: Outside
) -> None:
    outside.citations["bbbb2222"] = [record("ffff6666", "Cites the older paper")]
    done = old.run("trace")
    assert "trace done (round 2): 1 source(s) traced, 1 already-traced" in done.out
    assert "1 source(s) had no S2 references: 1 recovered" in done.out
    last = old.meta()["traces"][-1]
    assert (last["discovered"], last["new"], last["edges_added"]) == (3, 2, 3)
    assert not any("bbbb2222/references" in address for address in outside.asked)


def test_a_paper_goes_by_the_ids_folded_into_it(old: Folder) -> None:
    _ = old.store("set-many", stdin="eeee5 4 maybe\n")
    paper = old.papers()["aaaa1111"]
    assert (paper["relevance"], paper["decision"]) == (4, "maybe")
    _ = old.store("set", "eeee5555", "--pass", 3)
    assert old.papers()["aaaa1111"]["pass"] == 3


def test_a_citation_under_a_folded_id_is_one_of_the_paper(old: Folder) -> None:
    old.cite(("cccc3333", "eeee5555"), ("aaaa1111", "eeee5555"))
    assert "edges: 4 " in old.store("stats").out
    _ = old.store("set", "cccc3333", "--pass", 2)
    assert ("cccc3333", "aaaa1111") in old.edges()
    assert len(old.edges()) == 4


# -- which folders are surveys -------------------------------------------------------
@pytest.mark.parametrize(
    "command",
    [
        ("store", "stats"),
        ("worksheet",),
        ("notes",),
        ("notes", "find"),
        ("atlas",),
        ("trace",),
        ("authors",),
        ("repos", "--from-notes"),
    ],
)
def test_a_folder_that_is_no_survey_is_refused(
    tmp_path: Path, runner: Runner, command: tuple[str, ...]
) -> None:
    text = ["some text"] if "find" in command else []
    done = runner.run(*command, tmp_path, *text, code=1)
    assert f"{tmp_path} is not initialised" in done.err
    assert not (tmp_path / ".cache").exists()


def test_a_survey_that_is_refused_leaves_no_folder(
    tmp_path: Path, runner: Runner
) -> None:
    new = Folder(tmp_path / "new", runner)
    done = new.store("init", "--facet-rule", "kind=why", code=1)
    assert "nothing written" in done.err
    assert not new.dir.exists()


def test_a_folder_nobody_may_write_to_can_be_read(old: Folder) -> None:
    old.dir.chmod(0o555)
    try:
        assert "papers: 4" in old.store("stats").out
    finally:
        old.dir.chmod(0o755)


# -- a change is made whole or not at all --------------------------------------------
# Runs a script, and breaks it off: at the step on the files of a folder with the given
# number, or when a file grows past a number of bytes.
BREAK_OFF = """\
import os, resource, runpy, sys
how, limit, folder, *sys.argv = sys.argv[1:]
steps = []

def count(event, args):
    if event == "open":
        changes = args[2] & (os.O_WRONLY | os.O_RDWR)
    else:
        changes = event in ("os.rename", "os.mkdir", "os.rmdir", "os.remove")
    if changes and str(args[0]).startswith(folder):
        steps.append(event)
        if len(steps) > int(limit):
            os._exit(9)

if how == "steps":
    sys.addaudithook(count)
else:
    resource.setrlimit(resource.RLIMIT_FSIZE, (int(limit), int(limit)))
sys.path.insert(0, os.path.dirname(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""
STORE = SCRIPTS / "store.py"


def test_a_change_that_dies_at_any_step_is_made_whole_or_not_at_all(
    old: Folder, tmp_path: Path, runner: Runner
) -> None:
    def copied(name: str) -> Folder:
        return Folder(shutil.copytree(old.dir, tmp_path / name), runner)

    def state(folder: Folder) -> tuple[str, dict[str, str]]:
        """What a reader sees now, and the files after one more change."""
        seen = folder.store("stats", "--provenance").out.replace(folder.dir.name, "")
        _ = folder.store("set", "aaaa1111", "--thread", "B")
        assert not list(folder.dir.glob(".commit*"))
        return seen, folder.files()

    rule = ("--max-conn", 9)
    made = copied("made")
    _ = made.store("discard-rest", *rule)
    before, after = state(copied("before")), state(made)
    found: list[tuple[str, dict[str, str]]] = []
    ended = 9  # as BREAK_OFF does
    while ended == 9:
        broken = copied(f"broken{len(found)}")
        steps = ("-c", BREAK_OFF, "steps", len(found), broken.dir)
        command = (STORE, "discard-rest", broken.dir, *rule)
        ended = runner.exit_code(*steps, *command)
        found.append(state(broken))
    made_at = found.index(after)
    assert 0 < made_at < len(found) - 1
    assert found == [before] * made_at + [after] * (len(found) - made_at)


def test_a_change_that_finds_no_room_changes_nothing(
    old: Folder, runner: Runner
) -> None:
    old.enter(*(record(f"p{n}", f"Paper {n}") for n in range(100)))
    before = old.files()
    room = ("-c", BREAK_OFF, "bytes", 20_000, old.dir)
    command = (STORE, "discard-rest", old.dir, "--max-conn", 9)
    assert "File too large" in runner.run_apart(*room, *command, code=1).err
    assert old.files() == before
    _ = old.store("discard-rest", "--max-conn", 9)
    assert old.papers()["dddd4444"]["decision"] == "discard"


def test_a_change_that_cannot_be_saved_is_not_shown_either(old: Folder) -> None:
    survey = Survey.open(old.dir, World())
    old.dir.chmod(0o555)
    try:
        with pytest.raises(PermissionError):
            _ = survey.add_search("another query", [])
    finally:
        old.dir.chmod(0o755)
    assert survey.config.queries == ("q",)


# -- none undoes another -------------------------------------------------------------
PER_WORKER = 20


def judge(job: tuple[Path, int]) -> None:
    """Judge some papers of its own, one change at a time."""
    path, worker = job
    for n in range(PER_WORKER):
        survey = Survey.open(path, World())
        _ = survey.triage([(f"p{worker}-{n}", Triage(decision="keep"))])


def test_changes_from_several_processes_at_once_are_all_kept(folder: Folder) -> None:
    workers = range(4)
    folder.enter(
        *(record(f"p{w}-{n}", f"P {w} {n}") for w in workers for n in range(PER_WORKER))
    )
    with ProcessPoolExecutor(len(workers), get_context("spawn")) as pool:
        _ = list(pool.map(judge, [(folder.dir, w) for w in workers]))
    assert {paper["decision"] for paper in folder.papers().values()} == {"keep"}
