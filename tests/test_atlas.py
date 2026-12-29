from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast

import pytest

from tests.support import SCRIPTS, Folder, record

if TYPE_CHECKING:
    from tests.support import Result, Runner


class Work(TypedDict):
    key: str
    thread: str
    title: str
    authors: str
    venue: str
    year: int
    month: int
    approx: bool
    people: list[str]
    short: str
    role: str
    background: bool
    fields: dict[str, str]
    facets: dict[str, str]


class Data(TypedDict):
    """What a built page holds, of what the tests look at."""

    id: str
    today: float
    papers: list[Work]
    edges: list[list[str]]
    threads: list[dict[str, str]]
    title: str
    eyebrow: str
    lede: str
    footer: str
    initial: str
    detail: list[str]
    shape: dict[str, object]
    ring: dict[str, object]
    filters: list[dict[str, list[str]]]
    badge: dict[str, object]
    cards: dict[str, list[dict[str, object]]]
    groups: list[dict[str, object]]
    people: dict[str, dict[str, object]]


def data_block(page: str) -> str:
    return page.split("const DATA = ", 1)[1].split(";\n</script>", 1)[0]


def data_of(folder: Folder, name: str = "atlas.html") -> Data:
    """What the page of a folder shows."""
    data = data_block((folder.dir / name).read_text(encoding="utf-8"))
    return cast("Data", json.loads(data.replace("<\\/", "</")))


class Map:
    """A survey of two mapped papers, k2 citing k1, and the atlas made from it."""

    def __init__(self, folder: Folder) -> None:
        self.folder: Folder = folder
        folder.enter(
            record("k1", "Keep paper about speculative experts", arxiv="2402.00002"),
            record("k2", "Second paper about routing</script>", arxiv="2405.00003"),
            decision="keep",
        )
        folder.cite(("k2", "k1"))
        _ = folder.run("notes")
        self.k1: str = folder.note("k1").stem.removeprefix("@")
        self.k2: str = folder.note("k2").stem.removeprefix("@")
        lines = (
            f"{self.k1} pass=2 thread=A guarantee=lossy\n"
            f"{self.k2} pass=2 thread=B guarantee=lossless\n"
        )
        _ = folder.notes("set", stdin=lines)

    def build(self, *flags: object, code: int = 0, **config: object) -> Result:
        """Run atlas.py with this atlas.json."""
        text = json.dumps(config, ensure_ascii=False)
        _ = (self.folder.dir / "atlas.json").write_text(text, encoding="utf-8")
        return self.folder.run("atlas", *flags, code=code)

    def page(self) -> str:
        return (self.folder.dir / "atlas.html").read_text(encoding="utf-8")

    def data(self) -> Data:
        return data_of(self.folder)

    def works(self) -> dict[str, Work]:
        return {work["key"]: work for work in self.data()["papers"]}

    def find_groups(self) -> None:
        """Run authors.py on papers that share Ada."""
        ada = {"authorId": "1", "name": "Ada Lovelace"}
        alan = {"authorId": "2", "name": "Alan Turing"}
        grace = {"authorId": "3", "name": "Grace Hopper"}
        rows = [
            {"paperId": "k1", "authors": [ada, alan]},
            {"paperId": "k2", "authors": [ada, grace]},
        ]
        path = self.folder.dir / ".cache" / "x.json"
        _ = path.write_text(json.dumps({"data": rows}))
        done = self.folder.run("authors", "--offline")
        assert "2 works, 3 authors, 1 groups" in done.out


@pytest.fixture
def two(folder: Folder) -> Map:
    return Map(folder)


# -- what the page holds -------------------------------------------------------------
def test_works_are_placed_by_thread_and_month(two: Map) -> None:
    done = two.build(shape={"facet": "guarantee", "map": {"lossy": "diamond"}})
    assert "2 works in 2 lanes, 1 citation links" in done.out
    data = two.data()
    assert {p["key"]: p["thread"] for p in data["papers"]} == {two.k1: "A", two.k2: "B"}
    assert {p["key"]: p["month"] for p in data["papers"]} == {two.k1: 2, two.k2: 5}
    assert data["edges"] == [[two.k2, two.k1]]
    values = ["lossless", "lossy"]
    map_ = {"lossy": "diamond"}
    assert data["shape"] == {"facet": "guarantee", "map": map_, "values": values}
    first, second = data["threads"]
    assert first == {"id": "A", "name": "Alpha", "sub": "first"}
    assert second["id"] == "B"


def test_a_page_knows_its_survey_and_the_day(two: Map) -> None:
    before = time.gmtime().tm_year
    _ = two.build()
    data = two.data()
    assert data["id"] == "survey"  # what a browser keeps the reader's place under
    assert before - 1 < data["today"] < before + 2


def test_the_answers_in_a_note_are_on_the_page(two: Map) -> None:
    note = two.folder.note("k1")
    text = note.read_text(encoding="utf-8")
    for prompt, answer in (
        ("- **Problem** — what problem, why it matters:", "Verifying costs too much"),
        ("- **Setting** (models):", "Qwen3-30B on A100"),
    ):
        assert prompt in text
        text = text.replace(prompt, f"{prompt} {answer}")
    prompt = " — what must hold, strongest objection:"
    assert prompt in text
    text = text.replace(prompt, " — it needs a draft model")
    # A field of the survey counts before a bullet of that name elsewhere.
    text = text.replace("- **Claim**", "- **Setting**: elsewhere\n- **Claim**")
    _ = note.write_text(text, encoding="utf-8")
    _ = two.build()
    (work,) = [p for p in two.data()["papers"] if p["key"] == two.k1]
    assert work["fields"] == {
        "Problem": "Verifying costs too much",
        "Setting": "Qwen3-30B on A100",
        "Limitations": "it needs a draft model",
    }


@pytest.mark.parametrize(
    "answer",
    [
        "1.3x (batch 32: 1.1x)",
        "1.3x over auto-regressive: 2x",
        "1.3x — with a draft: 2x",
        "-12% latency",
        "-12% latency: 2x throughput",
        "(1.3x, no draft)",
    ],
)
@pytest.mark.parametrize(
    ("label", "prompt"),
    [
        ("Main result", ": "),
        ("Setting", " (models): "),
        ("Problem", " — what problem, why it matters: "),
        ("Problem", ": "),
        ("Problem", ":"),
        ("Problem", " — "),
        ("Problem", " "),
    ],
)
def test_an_answer_is_shown_whole(
    two: Map, label: str, prompt: str, answer: str
) -> None:
    note = two.folder.note("k1")
    text = note.read_text(encoding="utf-8")
    was = next(ln for ln in text.splitlines() if ln.startswith(f"- **{label}**"))
    text = text.replace(was, f"- **{label}**{prompt}{answer}")
    _ = note.write_text(text, encoding="utf-8")
    _ = two.build()
    assert two.works()[two.k1]["fields"] == {label: answer}


def built(folder: Folder) -> list[Work]:
    _ = folder.run("atlas")
    return data_of(folder)["papers"]


def labels(folder: Folder) -> set[str]:
    return {work["short"] for work in built(folder)}


def test_a_page_has_the_name_of_its_folder_however_that_is_given(
    runner: Runner,
) -> None:
    Path("My_Survey/notes").mkdir(parents=True)
    here = Folder(Path("My_Survey/notes/.."), runner)
    _ = here.store("init", "--thread", "A:Alpha")
    here.enter(record("k1", "Some paper"), decision="keep")
    _ = here.run("notes")
    _ = here.notes("set", here.note("k1").stem, "thread=A")
    _ = here.run("atlas")
    assert data_of(here)["id"] == "my-survey"


def test_a_label_is_the_name_in_a_title_or_its_first_words(folder: Folder) -> None:
    titles = {
        "k1": "EAGLE-3: Scaling up inference",
        "k2": "Mixtral of Experts",
        "k3": "Fast Inference from Transformers via Speculation",
        "k4": "Learning to Route with Extraordinary Mixtures",
        "k5": "A name of more than twenty-four letters: Scaling",
    }
    papers = [record(pid, title) for pid, title in titles.items()]
    folder.enter(*papers, decision="keep", thread="A")
    _ = folder.run("notes")
    assert built(folder)[0]["facets"] == {"guarantee": ""}
    assert labels(folder) == {
        "EAGLE-3",
        "Mixtral of Experts",
        "Fast Inference from",
        "Learning to Route",
        "A name of more than",
    }


def test_filters_and_badges_come_from_the_facets(two: Map) -> None:
    badge = {"facet": "guarantee", "map": {"lossy": "~"}}
    _ = two.build(filters=[{"facet": "guarantee", "label": "Output"}], badge=badge)
    data = two.data()
    values = ["lossless", "lossy"]
    shown = {"facet": "guarantee", "label": "Output", "values": values}
    assert data["filters"] == [shown]
    assert data["badge"] == badge


def test_a_ring_says_which_values_are_solid_and_which_dashed(two: Map) -> None:
    _ = two.build(ring={"facet": "guarantee", "solid": ["lossy"]})
    ring = {"facet": "guarantee", "solid": ["lossy"], "dashed": []}
    assert two.data()["ring"] == ring


def test_a_work_shows_what_the_survey_knows_of_it(two: Map) -> None:
    more = {"venue": "ICML", "url": "https://s2/k3", "externalIds": None}
    folder = two.folder
    paper = {**record("k3", "A third paper", cites=7), **more}
    folder.enter(paper, decision="keep", thread="A")
    _ = folder.run("notes")
    key = folder.note("k3").stem
    _ = folder.notes("set", key, "counter=true", "short=Third", "guarantee=lossy")
    assert key not in two.build().err
    work = {k: v for k, v in two.works()[key[1:]].items() if k != "fields"}
    assert work == {
        "key": key[1:],
        "thread": "A",
        "title": "A third paper",
        "short": "Third",
        "year": 2025,
        "month": 6,  # the middle of the year, for want of an arXiv id
        "approx": True,
        "authors": "Ada Lovelace et al.",
        "venue": "ICML",
        "cites": 7,
        "arxiv": "",
        "url": "https://s2/k3",
        "pass": 1,
        "counter": True,
        "background": False,
        "role": "Abstract of A third paper.",  # in place of the notes of a deep read
        "facets": {"guarantee": "lossy"},
        "people": [],
    }
    assert two.works()[two.k1]["role"] == ""


def test_a_note_keeps_its_place_when_its_paper_is_merged_away(two: Map) -> None:
    two.folder.enter(record("k3", "Same work", arxiv="2402.00002"), decision="keep")
    _ = two.folder.store("merge", "k3", "k1")
    done = two.build()
    assert "2 works in 2 lanes, 1 citation links" in done.out
    work = two.works()[two.k1]
    assert (work["title"], work["month"], work["approx"]) == ("Same work", 2, False)
    assert two.data()["edges"] == [[two.k2, two.k1]]


def test_a_note_without_a_paper_is_shown_as_it_is(two: Map) -> None:
    papers = two.folder.dir / "papers.jsonl"
    lines = papers.read_text(encoding="utf-8").splitlines(keepends=True)
    left = "".join(line for line in lines if '"k1"' not in line)
    _ = papers.write_text(left, encoding="utf-8")
    done = two.build()
    assert f"@{two.k1}: s2id not in papers.jsonl" in done.err
    work = two.works()[two.k1]
    assert work["title"] == "Keep paper about speculative experts"
    assert (work["year"], work["month"], work["approx"]) == (2025, 6, True)
    assert work["venue"] == "Preprint"
    assert work["authors"] == "Ada Lovelace et al."
    assert two.data()["edges"] == []


def test_only_links_between_two_works_are_drawn(two: Map) -> None:
    two.folder.enter(record("k3", "Without a note"), decision="keep")
    two.folder.cite(("k3", "k1"), ("k2", "k3"), ("k1", "k1"), ("k2", "gone"))
    _ = two.build()
    assert two.data()["edges"] == [[two.k2, two.k1]]


def test_a_note_on_no_thread_and_a_thread_without_notes_are_left_out(two: Map) -> None:
    _ = two.folder.store("init", "--thread", "C:Gamma")
    two.folder.enter(record("k3", "On no thread"), decision="keep")
    _ = two.folder.run("notes")
    # The thread in the note decides. That of the paper alone is not enough.
    _ = two.folder.store("set", "k3", "--thread", "A")
    _ = two.build()
    data = two.data()
    assert {work["key"] for work in data["papers"]} == {two.k1, two.k2}
    assert [thread["id"] for thread in data["threads"]] == ["A", "B"]


def test_a_paper_without_a_year_needs_a_date_from_the_config(two: Map) -> None:
    undated = {**record("k3", "Undated"), "year": None}
    two.folder.enter(undated, decision="keep", thread="A")
    _ = two.folder.run("notes")
    key = two.folder.note("k3").stem.removeprefix("@")
    done = two.build(code=1)
    assert f"@{key}: no year" in done.err
    _ = two.build(dates={key: "2023-11", two.k1: "2020"})
    works = two.works()
    assert (works[key]["year"], works[key]["month"]) == (2023, 11)
    assert (works[two.k1]["year"], works[two.k1]["month"]) == (2020, 6)


def test_the_config_has_the_last_word(two: Map) -> None:
    texts = ["Où <1>", "Eyebrow", "Lede", "Footer"]
    done = two.build(
        title=texts[0],
        eyebrow=texts[1],
        lede=texts[2],
        footer=texts[3],
        initial=two.k2,
        shorts={two.k1: "Mine"},
        roles={two.k1: "The first"},
        background_threads=["B"],
        detail=["Setting"],
    )
    data = two.data()
    assert [data["title"], data["eyebrow"], data["lede"], data["footer"]] == texts
    assert "<title>Où &lt;1&gt;</title>" in two.page()
    assert (data["initial"], data["detail"]) == (two.k2, ["Setting"])
    first, second = two.works()[two.k1], two.works()[two.k2]
    assert (first["short"], first["role"]) == ("Mine", "The first")
    assert (first["background"], second["background"]) == (False, True)
    # Nobody answered the one field to show, but the first has a role to show instead.
    assert f"1 mapped work(s) have no detail fields: @{two.k2}" in done.err


def test_a_page_needs_no_config(two: Map) -> None:
    _ = two.folder.run("atlas")
    data = two.data()
    assert (data["title"], data["eyebrow"]) == ("Survey atlas", "Q?")
    assert data["initial"] == min(two.k1, two.k2)
    asked = ["Problem", "Setting", "Main result", "Claim", "Limitations"]
    assert data["detail"] == asked


def test_the_files_and_the_first_work_can_be_named(two: Map, tmp_path: Path) -> None:
    config, page = tmp_path / "other.json", tmp_path / "other.html"
    _ = config.write_text(json.dumps({"title": "Other", "initial": two.k1}))
    flags = ("--config", config, "--out", page, "--initial", two.k2)
    _ = two.build(*flags, title="Not this")
    data = data_of(two.folder, "../other.html")
    assert (data["title"], data["initial"]) == ("Other", two.k2)
    assert not (two.folder.dir / "atlas.html").exists()


def test_cards_become_tabs(two: Map) -> None:
    card = {"title": "Try X", "body": "Use `tool`", "refs": [two.k1]}
    _ = two.build(cards={"possibilities": [card]})
    assert two.data()["cards"]["possibilities"] == [card]
    assert 'addTab("poss", "Possibilities"' in two.page()


def test_groups_are_on_the_page_once_found(two: Map) -> None:
    two.find_groups()
    done = two.build()
    assert "1 research groups" in done.out
    assert "Research groups:" not in done.out
    data = two.data()
    assert data["groups"][0]["works"] == sorted([two.k1, two.k2])
    assert {p["key"]: p["people"] for p in data["papers"]}[two.k1] == ["1", "2"]
    assert set(data["people"]["2"]) == {"name", "works", "group"}  # wrote one paper
    assert data["people"]["1"]["core"]


def test_a_person_of_a_group_is_described_and_a_coauthor_only_named(two: Map) -> None:
    ada: dict[str, object] = {
        "name": "Ada Lovelace",
        "works": [two.k1, two.k2],
        "papers": 40,
        "group": 0,
        "core": True,
        "affiliations": ["Analytical Engines"],
        "hIndex": 12,
        "paperCount": 50,
        "url": "https://s2/ada",
        "merge": "works fall into 2 unrelated sets",
        "split": "same name as S2 id 9",
    }
    alan = {**ada, "name": "Alan Turing", "works": [two.k1], "core": False}
    group = {"label": "Lovelace", "works": [two.k1, two.k2], "members": ["1"]}
    found = {
        "team": {two.k1: ["1", "2"], two.k2: ["1"]},
        "people": {"1": {**ada, "note": "ours"}, "2": alan},
        "groups": [group],
    }
    path = two.folder.dir / "authors.json"
    _ = path.write_text(json.dumps(found), encoding="utf-8")
    _ = two.build()
    data = two.data()
    assert data["groups"] == [group]
    named = {"name": "Alan Turing", "works": [two.k1], "group": 0}
    assert data["people"] == {"1": ada, "2": named}


def test_groups_lose_the_works_that_left_the_map(two: Map) -> None:
    two.find_groups()
    note = two.folder.note("k2")
    moved = note.read_text(encoding="utf-8").replace("thread: B", "thread: ")
    _ = note.write_text(moved, encoding="utf-8")
    _ = two.build()
    data = two.data()
    assert data["groups"][0]["works"] == [two.k1]
    assert set(data["people"]) == {"1", "2"}


@pytest.mark.parametrize(
    ("config", "error"),
    [
        (
            {"cards": {"insights": [{"title": "t", "body": "b", "refs": ["no2026"]}]}},
            "cards.insights[0]: unknown note key 'no2026'",
        ),
        (
            {"shape": {"facet": "guarantee", "map": {"exact": "circle"}}},
            "shape: value 'exact' is not in facet guarantee",
        ),
        ({"filters": [{"facet": "nope"}]}, "filters[0].facet 'nope' is not a"),
        (
            {"badge": {"facet": "guarantee", "map": {"exactish": "x"}}},
            "badge: value 'exactish' is not in facet guarantee",
        ),
        ({"initial": "no2026"}, "initial: unknown note key 'no2026'"),
        (
            {"cards": {"progression": {"Z": ""}}},
            "cards.progression: unknown thread 'Z'",
        ),
        (
            {"cards": {"progression": {"A": [["no2026", "text"]]}}},
            "cards.progression.A: unknown note key 'no2026'",
        ),
        (
            {"cards": {"insights": [{"title": "t", "body": "b", "thread": "Z"}]}},
            "cards.insights[0]: unknown thread 'Z'",
        ),
        (
            {"cards": {"open": [{"title": "t", "body": "b", "refs": ["no2026"]}]}},
            "cards.open[0]: unknown note key 'no2026'",
        ),
        (
            {"cards": {"possibilities": [{"title": "t", "body": "b", "thread": "Z"}]}},
            "cards.possibilities[0]: unknown thread 'Z'",
        ),
        (
            {"cards": {"table": {"rows": [{}, {"refs": ["no2026"]}]}}},
            "cards.table.rows[1]: unknown note key 'no2026'",
        ),
        ({"shape": {"facet": "nope"}}, "shape.facet 'nope' is not a"),
        (
            {"shape": {"facet": "guarantee", "map": {"lossy": "star"}}},
            "shape.map: unknown shape 'star'",
        ),
        (
            {"ring": {"facet": "guarantee", "dashed": ["exact"]}},
            "ring: value 'exact' is not in facet guarantee",
        ),
        ({"badge": {"facet": "nope"}}, "badge.facet 'nope' is not a"),
    ],
)
def test_a_config_that_names_something_unknown_builds_nothing(
    two: Map, config: dict[str, object], error: str
) -> None:
    done = two.build(**config, code=1)
    assert f"error: {error}" in done.err
    assert "atlas not written (1 error(s))" in done.err
    assert not (two.folder.dir / "atlas.html").exists()


def test_a_folder_that_is_no_survey_has_no_atlas(
    tmp_path: Path, runner: Runner
) -> None:
    done = Folder(tmp_path / "nothing", runner).run("atlas", code=1)
    assert "is not initialised" in done.err


def test_a_survey_without_threads_has_no_atlas(folder: Folder) -> None:
    folder.set_meta(threads={})
    done = folder.run("atlas", code=1)
    assert "no threads" in done.err


def test_more_lanes_than_colours_are_warned_about(folder: Folder) -> None:
    threads = {f"T{i}": {"name": f"Thread {i}", "sub": ""} for i in range(11)}
    folder.set_meta(threads=threads)
    for i, thread in enumerate(threads):
        folder.enter(record(f"p{i}", f"Paper{'x' * i}"), decision="keep", thread=thread)
    _ = folder.run("notes")
    done = folder.run("atlas")
    assert "11 threads but 10 thread colours" in done.err


def test_an_atlas_can_have_every_view(two: Map) -> None:
    two.find_groups()
    card = {"title": "t", "body": "b", "thread": "A", "refs": [two.k1]}
    done = two.build(
        cards={
            "progression": {"A": [[two.k1, "came first"]]},
            "insights": [card],
            "open": [card],
            "possibilities": [card],
            "methods": [{"title": "t", "body": "b"}],
            "table": {"title": "t", "rows": [{"cells": ["x"], "refs": [two.k2]}]},
        }
    )
    assert "standard views: all present" in done.out


def test_missing_views_are_named(two: Map) -> None:
    out = two.build(cards={"insights": [{"title": "t", "body": "b"}]}).out
    assert "Insights:" not in out
    assert "Insights:" in two.build().out
    for title in (
        "How the state of the art moved",
        "Your ideas vs. evidence (any table)",
        "Open questions",
        "Possibilities",
        "Methods & benchmarks",
        "Research groups: run `authors.py DIR`",
    ):
        assert title in out


# -- the page itself -----------------------------------------------------------------
def test_a_title_cannot_end_the_script_of_the_page(two: Map) -> None:
    _ = two.build()
    page = two.page()
    assert "</script" not in data_block(page)  # though the title of k2 holds one
    assert "routing<\\/script>" in data_block(page)
    assert "/*ATLAS_" not in page  # every placeholder is filled


def test_a_page_holds_every_style_and_module(two: Map) -> None:
    _ = two.build()
    page = two.page()
    assets = SCRIPTS.parent / "assets" / "atlas"
    places = {
        path.name: page.index(path.read_text(encoding="utf-8"))
        for path in assets.iterdir()
        if path.suffix in {".css", ".js"}
    }
    styles = [name for name in places if name.endswith(".css")]
    modules = [name for name in places if name.endswith(".js")]
    # The other styles add to the base; the core defines what boot starts.
    assert min(styles, key=places.__getitem__) == "base.css"
    assert min(modules, key=places.__getitem__) == "core.js"
    assert max(modules, key=places.__getitem__) == "boot.js"


def test_the_script_of_the_page_parses(two: Map, pytester: pytest.Pytester) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node, to parse JavaScript")
    two.find_groups()
    _ = two.build()
    scripts = re.findall(r"<script>(.*?)</script>", two.page(), re.DOTALL)
    script = pytester.path / "atlas.js"
    _ = script.write_text("\n".join(cast("list[str]", scripts)), encoding="utf-8")
    assert pytester.run(node, "--check", script).ret == 0


def test_two_builds_can_be_compared(two: Map, tmp_path: Path, runner: Runner) -> None:
    _ = two.build()
    old, new = tmp_path / "old.html", tmp_path / "new.html"
    _ = shutil.copy(two.folder.dir / "atlas.html", old)
    card = {"title": "t", "body": "b"}
    _ = two.build(cards={"possibilities": [card]}, title="Renamed", filters=[])
    _ = shutil.copy(two.folder.dir / "atlas.html", new)
    out = runner.run("atlas", "--diff", old, new).out
    assert "cards.possibilities: 0 → 1 item(s)" in out
    assert "title: 'Survey atlas' → 'Renamed'" in out
    assert "papers:" not in out
    _ = two.build(roles={two.k1: "First"}, cards={"possibilities": [card]})
    out = runner.run("atlas", "--diff", new, two.folder.dir / "atlas.html").out
    assert f"~1 (e.g. {two.k1})" in out
    assert "cards" not in out
    assert runner.run("atlas", "--diff", old, old).out.strip() == "no data changes"
    done = runner.run("atlas", "--diff", old, code=2)
    assert "usage:" in done.err


# -- cards from the summary ----------------------------------------------------------
SUMMARY = """# Survey

## Possibilities the survey opens

None tested.

1. **Try the cheap baseline.** Gain correction `@smith2025foo` first.
2. **A slim verifier.** Fewer experts
   per token, escalate the rest.

## Open questions (what is still moving)

1. Divergence on one harness. Nobody has done it.
2. Batch regime: untested above 16.
A remark right after the list.

   An indented one after a gap.

## More open questions

1. Not these.

## Map
"""
Cards = dict[str, list[dict[str, object]]]


def imported(folder: Folder, *flags: str, **cards: object) -> Cards:
    """The cards of an atlas.json that held `cards`, after importing the summary."""
    _ = (folder.dir / "SUMMARY.md").write_text(SUMMARY, encoding="utf-8")
    config = folder.dir / "atlas.json"
    given = json.dumps({"title": "Où", "cards": cards}, ensure_ascii=False)
    _ = config.write_text(given, encoding="utf-8")
    _ = folder.run("atlas", "--import-summary", *flags)
    written = cast("dict[str, object]", json.loads(config.read_text(encoding="utf-8")))
    assert written["title"] == "Où"
    return cast("Cards", written["cards"])


def test_the_lists_of_the_summary_become_cards(folder: Folder) -> None:
    cards = imported(folder)
    baseline, verifier = cards["possibilities"]
    assert baseline == {
        "title": "Try the cheap baseline",
        "body": "Gain correction `@smith2025foo` first.",
        "refs": ["smith2025foo"],
    }
    assert verifier["body"] == "Fewer experts per token, escalate the rest."
    assert cards["open"][1]["body"] == "untested above 16."
    titles = [card["title"] for card in cards["open"]]
    assert titles == ["Divergence on one harness", "Batch regime"]


def test_an_import_leaves_the_other_cards_alone(folder: Folder) -> None:
    mine = {"title": "Déjà vu", "body": "By hand."}
    assert imported(folder, insights=[mine])["insights"] == [mine]


def test_the_first_import_makes_the_config(folder: Folder) -> None:
    _ = (folder.dir / "SUMMARY.md").write_text(SUMMARY, encoding="utf-8")
    _ = folder.run("atlas", "--import-summary")
    text = (folder.dir / "atlas.json").read_text(encoding="utf-8")
    written = cast("dict[str, Cards]", json.loads(text))
    assert set(written["cards"]) == {"open", "possibilities"}


def test_an_import_needs_a_summary(folder: Folder) -> None:
    done = folder.run("atlas", "--import-summary", code=1)
    assert done.err == f"no {folder.dir / 'SUMMARY.md'}"
    assert not (folder.dir / "atlas.json").exists()


def test_an_import_keeps_what_was_written_by_hand(folder: Folder) -> None:
    mine: list[dict[str, object]] = [{"title": "mine", "body": "kept"}]
    assert imported(folder, open=mine)["open"] == mine
    verifier = {"title": "A slim verifier", "body": "", "refs": ["handref"]}
    cards = imported(folder, "--force", open=mine, possibilities=[verifier])
    assert len(cards["open"]) == 2
    assert cards["possibilities"][1]["refs"] == ["handref"]
