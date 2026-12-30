"""What holds for a survey folder whichever command works on it: the folders people
already have open and keep all that is in them, a change is made whole or not at all,
and none undoes another."""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from typing import TYPE_CHECKING, cast

import pytest
from paper_survey.folder import Survey, SurveyError
from paper_survey.frame import Years
from paper_survey.reading import Triage, judge
from paper_survey.rounds import Answer, add_traces
from paper_survey.searches import add_search, queries
from paper_survey.world import World

from tests.support import SURVEY_PY, Folder, record

if TYPE_CHECKING:
    from pathlib import Path

    from paper_survey.s2 import S2Paper

    from tests.support import Outside, Record, Runner

# What the program writes today, with "ours" for a key that it does not know. The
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
"authors": [{"authorId": "7", "name": "Grace Hopper"}], "relevance": 4, "pass": 1}
{"paperId": "cccc3333", "title": "Read by nobody", "year": 2024, "authors": [], \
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
    out = old.run("status", "--provenance").out
    assert "papers: 4   citations: 3   to judge: 1" in out
    assert "    1 search(es): 2\n    round 1, from 1 paper(s): 0\n" in out
    assert "2 paper(s) named by id; not in S2: 2601.22484." in out
    assert "Set aside unread (2026-01-03):** 1 papers at the time, with ≤1 ties" in out
    assert "Question: Où ?\nTarget: Qwen\n" in old.run("brief", "--web").out
    assert (
        "\ndddd4444|2026|0|[no abstract] On the edge\n"
        in old.run("show", "frontier").out
    )
    assert "2 note(s) created" in old.run("note").out
    note = old.note("bbbb2222").read_text(encoding="utf-8")
    assert "authors: Grace Hopper\n" in note
    assert "guarantee:   # one of: lossless | lossy. Lossless is exact.\n" in note


def test_a_cited_note_leads_somewhere_in_the_plain_text_too(folder: Folder) -> None:
    folder.enter(
        record("p1", "One", arxiv="2601.00001"), record("p2", "Two", doi="10.1/x")
    )
    _ = folder.judge("p1 5 A", "p2 5 A")
    _ = folder.run("note", "p1", "p2")
    assert "\nhttps://doi.org/10.1/x\n" in folder.run("show", "p2").out
    out = folder.run("status", "--provenance").out
    assert "\n[@lovelace2025one]: https://arxiv.org/abs/2601.00001\n[@" in out
    assert "\n[@lovelace2025two]: https://doi.org/10.1/x\n" in out
    assert "]: " not in folder.run("status").out


def test_a_change_keeps_what_an_old_folder_holds(old: Folder) -> None:
    papers = {row["paperId"]: row for row in rows(old, "papers.jsonl")}
    edges = rows(old, "edges.jsonl")
    meta = cast("Record", json.loads(META))
    _ = old.judge("dddd4444 - B")
    _ = old.run("init", "--thread", "C:Gamma", "--field", "Cost")
    papers["dddd4444"]["thread"] = "B"
    # What it says of the judgement is in another form, and all else as it was.
    for pid, grade in (
        ("aaaa1111", 5),
        ("bbbb2222", 4),
        ("cccc3333", 1),
        ("dddd4444", None),
    ):
        del papers[pid]["relevance"], papers[pid]["decision"]
        papers[pid]["grade"] = grade
        # And S2 is still to be asked for the dates of its records.
        papers[pid]["undated"] = [
            pid,
            *cast("list[str]", papers[pid].get("aliases", [])),
        ]
    papers["cccc3333"]["pass"] = 0  # a rule set it aside, and nobody read it
    del papers["cccc3333"]["triage_rule"]
    assert {row["paperId"]: row for row in rows(old, "papers.jsonl")} == papers
    assert rows(old, "edges.jsonl") == edges
    threads = cast("Record", meta["threads"])
    threads["C"] = {"name": "Gamma", "sub": ""}
    cast("list[Record]", meta["fields"]).append({"name": "Cost", "help": ""})
    # Its open round counted a paper that S2 has no reference list for.
    meta["unlisted"] = 1
    assert cast("Record", cast("object", old.meta())) == meta


def test_a_new_name_for_a_thread_keeps_the_rest_of_it(old: Folder) -> None:
    _ = old.run("init", "--thread", "A:Alpha:first")
    _ = old.run("init", "--thread", "A:Aleph")
    thread = {"name": "Aleph", "sub": "first", "keywords": ["moe"], "ours": "kept"}
    assert old.meta()["threads"]["A"] == thread


def test_the_rule_of_a_facet_can_be_taken_back(old: Folder) -> None:
    _ = old.run("init", "--facet", "guarantee=lossless,lossy:")
    _ = old.run("note", "aaaa1111")
    note = old.note("aaaa1111").read_text(encoding="utf-8")
    assert "guarantee:   # one of: lossless | lossy\n" in note


def test_a_round_that_an_older_run_left_open_is_finished(
    old: Folder, outside: Outside
) -> None:
    outside.citations["bbbb2222"] = [record("ffff6666", "Cites the older paper")]
    done = old.run("trace")
    assert "round 2: 1 paper(s) traced, 1 already traced" in done.out
    last = old.meta()["traces"][-1]
    assert (last["discovered"], last["new"], last["edges_added"]) == (3, 2, 3)
    assert not any("bbbb2222/references" in address for address in outside.asked)


def test_a_paper_goes_by_the_ids_folded_into_it(old: Folder) -> None:
    _ = old.run("triage", stdin="eeee5 4\n")
    paper = old.papers()["aaaa1111"]
    assert paper["grade"] == 4


def test_a_citation_under_a_folded_id_is_one_of_the_paper(old: Folder) -> None:
    old.cite(("cccc3333", "eeee5555"), ("aaaa1111", "eeee5555"))
    assert "citations: 4 " in old.run("status").out
    _ = old.judge("cccc3333 2 -")
    assert ("cccc3333", "aaaa1111") in old.edges()
    assert len(old.edges()) == 4


def test_a_folder_nobody_may_write_to_can_be_read(old: Folder) -> None:
    old.dir.chmod(0o555)
    try:
        assert "papers: 4" in old.run("status").out
        out = old.run("show", "frontier").out
        assert "# frontier (1, 1 shown)" in out
        assert "rest-" not in out
    finally:
        old.dir.chmod(0o755)


# -- the verdicts of older folders ----------------------------------------------------
BY_TITLE = "discard-rest all (title-reviewed)"
UNREAD = "discard-rest max_conn=1000"
# What a folder may say of a paper: its decision, its relevance, and the rule that made
# the decision, which a later one by a reader left in place.
VERDICTS: dict[str, tuple[str | None, int | None, str]] = {
    "keep5": ("keep", 5, ""),
    "keep4": ("keep", 4, UNREAD),
    "keep3": ("keep", 3, BY_TITLE),
    "keep2": ("keep", 2, ""),
    "keep1": ("keep", 1, ""),
    "keep0": ("keep", None, ""),
    "maybe5": ("maybe", 5, ""),
    "maybe1": ("maybe", 1, ""),
    "maybe0": ("maybe", None, ""),
    "discard4": ("discard", 4, ""),
    "discard2": ("discard", 2, ""),
    "discard1": ("discard", 1, ""),
    "discard0": ("discard", None, ""),
    "title1": ("discard", 1, BY_TITLE),
    "unread1": ("discard", 1, UNREAD),
    "new4": (None, 4, ""),
    "new0": (None, None, ""),
}


@pytest.fixture
def verdicts(folder: Folder) -> Folder:
    """An older folder with a paper for each verdict there may be."""
    lines: list[str] = []
    for pid, (decision, relevance, rule) in VERDICTS.items():
        paper = {
            **record(pid, f"Paper {pid}"),
            "relevance": relevance,
            "decision": decision,
            "pass": 1 if decision else 0,
            "thread": None,
            **({"triage_rule": rule} if rule else {}),
        }
        lines.append(json.dumps(paper) + "\n")
    text = "".join(lines)
    _ = (folder.dir / "papers.jsonl").write_text(text, encoding="utf-8")
    return folder


GRADED = {
    5: {"keep5"},
    4: {"keep4"},
    3: {"keep3", "keep2", "keep1", "keep0", "maybe5", "maybe1", "maybe0"},
    2: {"discard4", "discard2"},
    1: {"discard1", "discard0", "title1", "unread1"},
    None: {"new4", "new0"},
}


def test_every_paper_of_an_older_folder_has_the_grade_its_verdict_says(
    verdicts: Folder,
) -> None:
    before = verdicts.files()
    assert set(verdicts.listed("survey")) == GRADED[5] | GRADED[4] | GRADED[3]
    assert set(verdicts.listed("left-out")) == GRADED[2] | GRADED[1]
    assert set(verdicts.listed("frontier")) == GRADED[None]
    out = verdicts.run("status").out
    many = "1 of grade 5, 1 of grade 4, 7 of grade 3, 2 of grade 2, 4 of grade 1"
    assert f"grades: {many}, 2 without a grade\n" in out
    # The rule once left its name on papers that someone judged after it.
    assert "never read, even by title: 1 of 17 papers" in out
    assert "|1 p0|Paper unread1\n" in verdicts.run("show", "left-out").out
    assert verdicts.files() == before  # to look is not to change


def test_a_change_writes_grades_in_place_of_the_verdicts(verdicts: Folder) -> None:
    _ = verdicts.run("init", "--target", "Qwen")
    papers = rows(verdicts, "papers.jsonl")
    old = {"decision", "relevance", "triage_rule"}
    assert not any(old & row.keys() for row in papers)
    grades = {str(row["paperId"]): row["grade"] for row in papers}
    assert grades == {pid: grade for grade, ids in GRADED.items() for pid in ids}
    unread = {row["paperId"] for row in papers if row["pass"] == 0}
    assert unread == {"new4", "new0", "unread1"}


def test_a_paper_read_after_a_rule_set_it_aside_is_not_unread(folder: Folder) -> None:
    old = {"relevance": 1, "decision": "discard", "pass": 2, "triage_rule": UNREAD}
    line = json.dumps({**record("k1", "Read all the same"), **old})
    _ = (folder.dir / "papers.jsonl").write_text(line, encoding="utf-8")
    assert "never read, even by title: 0 of 1" in folder.run("status").out


# -- a change is made whole or not at all --------------------------------------------
# Runs a program, and breaks it off: at the step on the files of a folder with the given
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


def test_a_change_that_dies_at_any_step_is_made_whole_or_not_at_all(
    old: Folder, tmp_path: Path, runner: Runner
) -> None:
    def copied(name: str) -> Folder:
        return Folder(shutil.copytree(old.dir, tmp_path / name), runner)

    def state(folder: Folder) -> tuple[str, dict[str, str]]:
        """What a reader sees now, and the files after one more change."""
        seen = folder.run("status", "--provenance").out.replace(folder.dir.name, "")
        _ = folder.judge("aaaa1111 - B")
        assert not list(folder.dir.glob(".commit*"))
        return seen, folder.files()

    made = copied("whole")
    # Dated today too.
    _ = runner.run_apart(SURVEY_PY, "set-aside", made.dir, "--early")
    before, after = state(copied("before")), state(made)
    found: list[tuple[str, dict[str, str]]] = []
    ended = 9  # as BREAK_OFF does
    while ended == 9:
        broken = copied(f"broken{len(found)}")
        steps = ("-c", BREAK_OFF, "steps", len(found), broken.dir)
        command = (SURVEY_PY, "set-aside", broken.dir, "--early")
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
    command = (SURVEY_PY, "set-aside", old.dir, "--early")
    assert "File too large" in runner.run_apart(*room, *command, code=1).err
    assert old.files() == before
    _ = old.run("set-aside", "--early")
    assert old.papers()["dddd4444"]["grade"] == 1


def test_a_change_that_cannot_be_saved_is_not_shown_either(old: Folder) -> None:
    survey = Survey.open(old.dir, World())
    old.dir.chmod(0o555)
    try:
        with pytest.raises(PermissionError):
            _ = add_search(survey, "another query", [], limit=40, years=Years())
    finally:
        old.dir.chmod(0o755)
    assert queries(survey) == ["q"]


def test_what_many_traces_gave_is_entered_whole_or_not_at_all(old: Folder) -> None:
    survey = Survey.open(old.dir, World())
    before = old.files()
    good = Answer("aaaa1111", "backward", [])
    with pytest.raises(SurveyError):
        add_traces(survey, [good, Answer("no such paper", "backward", [])])
    assert old.files() == before
    add_traces(survey, [good, Answer("cccc3333", "backward", [])])
    assert old.papers()["aaaa1111"]["traced_back"]
    assert old.papers()["cccc3333"]["traced_back"]


def test_a_work_that_two_answers_bring_under_two_ids_is_one_paper(old: Folder) -> None:
    title = "One work that S2 has two records of"
    found = [cast("S2Paper", cast("object", record(p, title))) for p in ("x1", "x2")]
    survey = Survey.open(old.dir, World())
    answers = [
        Answer(source, "backward", [paper])
        for source, paper in zip(("aaaa1111", "bbbb2222"), found, strict=True)
    ]
    add_traces(survey, answers)
    assert old.papers()["x1"]["aliases"] == ["x2"]
    assert ("bbbb2222", "x1") in old.edges()


# -- none undoes another -------------------------------------------------------------
PER_WORKER = 20


def judge_some(job: tuple[Path, int]) -> None:
    """Judge some papers of its own, one change at a time."""
    path, worker = job
    for n in range(PER_WORKER):
        survey = Survey.open(path, World())
        _ = judge(survey, [(f"p{worker}-{n}", Triage(grade=4))])


def test_changes_from_several_processes_at_once_are_all_kept(folder: Folder) -> None:
    workers = range(4)
    folder.enter(
        *(record(f"p{w}-{n}", f"P {w} {n}") for w in workers for n in range(PER_WORKER))
    )
    with ProcessPoolExecutor(len(workers), get_context("spawn")) as pool:
        _ = list(pool.map(judge_some, [(folder.dir, w) for w in workers]))
    assert {paper["grade"] for paper in folder.papers().values()} == {4}
