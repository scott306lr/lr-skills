from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from tests.support import SCRIPTS, Folder, commands_in, data_block, record

if TYPE_CHECKING:
    from tests.support import Page, Record, Result, Runner, Work


class Map:
    """A survey of two mapped papers, k2 citing k1, and the atlas made from it."""

    def __init__(self, folder: Folder) -> None:
        self.folder: Folder = folder
        folder.enter(
            record("k1", "Keep paper about speculative experts", date="2024-02-05"),
            record("k2", "Second paper about routing</script>", date="2024-05-06"),
            grade=4,
        )
        folder.cite(("k2", "k1"))
        _ = folder.run("note")
        self.k1: str = folder.note("k1").stem.removeprefix("@")
        self.k2: str = folder.note("k2").stem.removeprefix("@")
        lines = (
            f"{self.k1} pass=2 thread=A guarantee=lossy\n"
            f"{self.k2} pass=2 thread=B guarantee=lossless\n"
        )
        _ = folder.run("note-set", stdin=lines)

    def build(self, code: int = 0, **config: object) -> Result:
        """Build the page with this atlas.json."""
        text = json.dumps(config, ensure_ascii=False)
        _ = (self.folder.dir / "atlas.json").write_text(text, encoding="utf-8")
        return self.folder.run("atlas", code=code)

    def page(self) -> str:
        return (self.folder.dir / "atlas.html").read_text(encoding="utf-8")

    def data(self) -> Page:
        return self.folder.page()

    def works(self) -> dict[str, Work]:
        return {work["key"]: work for work in self.data()["papers"]}

    def know_authors(self) -> None:
        """Let S2 have said who wrote the two papers: Ada both, each with another."""
        ada = {"authorId": "1", "name": "Ada Lovelace"}
        alan = {"authorId": "2", "name": "Alan Turing"}
        grace = {"authorId": "3", "name": "Grace Hopper"}
        rows = [
            {"paperId": "k1", "authors": [ada, alan]},
            {"paperId": "k2", "authors": [ada, grace]},
        ]
        self.folder.cache("authors.json", {"data": rows})


@pytest.fixture
def two(folder: Folder) -> Map:
    return Map(folder)


# -- what the page holds -------------------------------------------------------------
def test_works_are_placed_by_thread_and_date(two: Map) -> None:
    done = two.build(shape={"facet": "guarantee", "map": {"lossy": "diamond"}})
    assert "2 works in 2 lanes, 1 citation links" in done.out
    data = two.data()
    assert {p["key"]: p["thread"] for p in data["papers"]} == {two.k1: "A", two.k2: "B"}
    assert {p["key"]: p["date"] for p in data["papers"]} == {
        two.k1: "2024-02-05",
        two.k2: "2024-05-06",
    }
    assert data["edges"] == [[two.k2, two.k1]]
    assert data["shape"] == {"facet": "guarantee", "map": {"lossy": "diamond"}}
    first, second = data["threads"]
    assert first == {"id": "A", "name": "Alpha", "sub": "first"}
    assert second["id"] == "B"


def test_a_page_knows_its_survey_and_the_day(two: Map) -> None:
    _ = two.build()
    data = two.data()
    assert data["id"] == "survey"  # what a browser keeps the reader's place under
    assert data["today"] == pytest.approx(2027 + 14.5 / 31 / 12)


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
    return folder.page()["papers"]


def labels(folder: Folder) -> set[str]:
    return {work["short"] for work in built(folder)}


def test_a_page_has_the_name_of_its_folder_however_that_is_given(
    runner: Runner,
) -> None:
    Path("My_Survey/notes").mkdir(parents=True)
    here = Folder(Path("My_Survey/notes/.."), runner)
    _ = here.run("init", "--thread", "A:Alpha")
    here.enter(record("k1", "Some paper"), grade=4)
    _ = here.run("note")
    _ = here.edit(here.note("k1").stem, "thread=A")
    _ = here.run("atlas")
    assert here.page()["id"] == "my-survey"


def by(paper: Record, *names: str) -> Record:
    return {**paper, "authors": [{"name": name} for name in names]}


def test_a_label_is_the_name_in_a_title_or_the_authors(folder: Folder) -> None:
    titles = {
        "k1": "EAGLE-3: Scaling up inference",
        "k2": "Mixtral of Experts",
        "k3": "BERT & GPT & T5",
    }
    folder.enter(*(record(pid, title) for pid, title in titles.items()), grade=4)
    long = "Accelerating Large Language Models: Faster"
    folder.enter(
        by(record("k4", long), "Al van Smith", "Di Jones", "Bo Wu"),
        by(record("k5", long, 2024), "Al van Smith", "Di Jones"),
        by(record("k6", long, 2023), "Bo Wu"),
        grade=4,
    )
    assert labels(folder) == {
        *("EAGLE-3", "Mixtral of Experts", "BERT & GPT & T5"),
        *("Smith et al.", "Smith & Jones", "Wu"),
    }


def test_without_authors_a_label_is_the_first_words_of_a_title(folder: Folder) -> None:
    titles = {
        "k3": "Fast Inference from Transformers via Speculation",
        "k4": "Learning to Route with Extraordinary Mixtures",
        "k5": "A name of more than twenty-four letters: Scaling",
        "k6": "Towards Characterizations of Experts",
    }
    papers = [by(record(pid, title)) for pid, title in titles.items()]
    folder.enter(*papers, grade=4, thread="A")
    _ = folder.run("note")
    assert built(folder)[0]["facets"] == {"guarantee": ""}
    assert labels(folder) == {
        "Fast Inference from",
        "Learning to Route",
        "A name of more than",
        "Towards Characterizatio…",
    }


def test_filters_and_badges_come_from_the_facets(two: Map) -> None:
    badge = {"facet": "guarantee", "map": {"lossy": "~"}}
    _ = two.build(filters=[{"facet": "guarantee", "label": "Output"}], badge=badge)
    data = two.data()
    values = ["lossless", "lossy"]
    shown = {"facet": "guarantee", "label": "Output", "values": values}
    assert data["filters"] == [shown]
    assert data["badge"] == badge


def test_every_facet_that_the_map_shows_has_one_filter(two: Map) -> None:
    _ = two.folder.run("init", "--facet", "a=1", "--facet", "b=2", "--facet", "c=3")
    _ = two.build(
        shape={"facet": "a", "label": "Shape"},
        ring={"facet": "b"},
        badge={"facet": "b", "label": "Badge"},
        filters=[{"facet": "c"}, {"facet": "a", "label": "Again"}],
    )
    assert two.data()["filters"] == [
        {"facet": "a", "label": "Shape", "values": ["1"]},
        {"facet": "b", "label": "Badge", "values": ["2"]},
        {"facet": "c", "values": ["3"]},
    ]


def test_a_ring_says_which_values_are_solid_and_which_dashed(two: Map) -> None:
    _ = two.build(ring={"facet": "guarantee", "solid": ["lossy"]})
    ring = {"facet": "guarantee", "solid": ["lossy"], "dashed": []}
    assert two.data()["ring"] == ring


def test_a_work_shows_what_the_survey_knows_of_it(two: Map) -> None:
    more = {"venue": "ICML", "url": "https://s2/k3", "externalIds": None}
    folder = two.folder
    paper = {**record("k3", "A third paper", cites=7), **more}
    folder.enter(paper, grade=4, thread="A")
    _ = folder.run("note")
    key = folder.note("k3").stem
    _ = folder.edit(key, "counter=true", "short=Third", "guarantee=lossy")
    assert key not in two.build().err
    work = {k: v for k, v in two.works()[key[1:]].items() if k != "fields"}
    assert work == {
        "key": key[1:],
        "thread": "A",
        "title": "A third paper",
        "short": "Third",
        "date": "2025",
        "t": 2025.5,
        "authors": ["Ada Lovelace", "Alan Turing"],
        "venue": "ICML",
        "cites": 7,
        "arxiv": "",
        "url": "https://s2/k3",
        "grade": 4,
        "rank": {"links": 3, "foundations": 3, "recent": 1},
        "noted": True,
        "read": False,
        "counter": True,
        "background": False,
        "role": "",
        "abstract": "Abstract of A third paper.",
        "tldr": "",
        "facets": {"guarantee": "lossy"},
        "people": [],
    }


def test_a_note_keeps_its_place_when_its_paper_is_merged_away(two: Map) -> None:
    two.folder.enter(record("k3", "Same work", date="2025-02-05"), grade=4)
    _ = two.folder.run("merge", "k3", "k1")
    done = two.build()
    assert "2 works in 2 lanes, 1 citation links" in done.out
    work = two.works()[two.k1]
    assert (work["title"], work["date"]) == ("Same work", "2024-02-05")
    assert two.data()["edges"] == [[two.k2, two.k1]]


def test_a_note_without_a_paper_is_shown_as_it_is(two: Map) -> None:
    papers = two.folder.dir / "papers.jsonl"
    lines = papers.read_text(encoding="utf-8").splitlines(keepends=True)
    left = "".join(line for line in lines if '"k1"' not in line)
    _ = papers.write_text(left, encoding="utf-8")
    done = two.build()
    assert f"@{two.k1}: no paper of the survey has its s2id" in done.err
    work = two.works()[two.k1]
    assert work["title"] == "Keep paper about speculative experts"
    assert work["date"] == "2024-02-05"  # as the note says
    assert work["venue"] == "Preprint"
    assert work["authors"] == ["Ada Lovelace", "Alan Turing"]
    assert (work["grade"], work["read"]) == (0, True)
    assert two.data()["papers"][-1] == work  # behind all that the program can rank
    assert two.data()["edges"] == []


@pytest.mark.parametrize(
    ("authors", "label"),
    [
        ("Ada Lovelace et al.", "Lovelace et al."),
        ("Ada Lovelace, et al.", "Lovelace et al."),
        ("Ada Lovelace, Alan Turing et al", "Lovelace et al."),
        ("Ada Lovelace, Alan Turing", "Lovelace & Turing"),
    ],
)
def test_the_authors_of_a_note_may_end_in_et_al(
    folder: Folder, authors: str, label: str
) -> None:
    folder.enter(by(record("k1", "A title that is much too long for a label")), grade=4)
    _ = folder.run("note")
    note = folder.note("k1")
    text = note.read_text(encoding="utf-8")
    text = text.replace("authors: ?", f"authors: {authors}")
    _ = note.write_text(text, encoding="utf-8")
    (paper,) = built(folder)
    assert paper["short"] == label
    assert paper["authors"] == authors.split(", ")


def test_a_note_keeps_its_place_when_its_paper_is_left_out(two: Map) -> None:
    _ = two.folder.judge("k1 2")
    _ = two.build(initial=two.k1, cards={"open": [{**CARD, "refs": [two.k1]}]})
    assert set(two.works()) == {two.k1, two.k2}


def test_only_links_between_two_works_are_drawn(two: Map) -> None:
    two.folder.enter(record("k3", "Left out"), grade=2)
    two.folder.cite(("k3", "k1"), ("k2", "k3"), ("k1", "k1"), ("k2", "gone"))
    _ = two.build()
    assert two.data()["edges"] == [[two.k2, two.k1]]


def test_a_paper_that_nobody_read_is_on_the_map_with_what_is_known(two: Map) -> None:
    s2_says = {
        "venue": "ICML",
        "tldr": {"text": "A model's words."},
        "url": "https://s",
    }
    two.folder.enter({**record("k3", "No note"), **s2_says}, grade=3, thread="B")
    two.folder.enter(
        {**record("k4", "No abstract"), **s2_says, "abstract": None}, grade=5
    )
    two.folder.enter(record("k5", "Out"), grade=2, thread="B")
    two.folder.enter(record("k6", "Not judged"))
    two.folder.cite(("k3", "k1"))
    done = two.build()
    assert "4 works in 3 lanes, 2 citation links" in done.out
    assert "2 works were read in depth" in done.out
    works = two.works()
    assert set(works) == {two.k1, two.k2, "k3", "k4"}
    work = works["k3"]
    assert (work["thread"], work["grade"], work["read"]) == ("B", 3, False)
    assert (work["venue"], work["date"]) == ("ICML", "2025")
    assert work["authors"] == ["Ada Lovelace", "Alan Turing"]
    assert (work["abstract"], work["tldr"]) == ("Abstract of No note.", "")
    assert (works["k4"]["abstract"], works["k4"]["tldr"]) == ("", "A model's words.")
    assert work["fields"] == work["facets"] == {}
    assert ["k3", two.k1] in two.data()["edges"]
    # Nothing is amiss with a paper for having no note.
    assert "no detail fields: @lovelace2024keep, @lovelace2024second\n" in done.err


def test_a_paper_read_in_depth_without_a_note_counts_as_read(two: Map) -> None:
    two.folder.enter(record("k3", "Read"), grade=3, thread="A", **{"pass": 2})
    _ = two.build()
    assert two.works()["k3"]["read"]


def test_a_work_on_no_thread_has_a_lane_and_a_thread_without_works_has_none(
    two: Map,
) -> None:
    _ = two.folder.run("init", "--thread", "C:Gamma")
    two.folder.enter(record("k3", "On no thread"), record("k4", "Unread"), grade=4)
    _ = two.folder.run("note", "k3")
    done = two.build()
    key = two.folder.note("k3").stem.removeprefix("@")
    assert "2 work(s) are on no thread, so in a lane of their own" in done.out
    assert ["triage", str(two.folder.dir)] in commands_in(done.out)
    works = two.works()
    assert works[key]["thread"] == works["k4"]["thread"] == ""
    lanes = [(thread["id"], thread["name"]) for thread in two.data()["threads"]]
    assert lanes == [("A", "Alpha"), ("B", "Beta"), ("", "No thread")]
    # A note that names none leaves it to the paper.
    _ = two.folder.judge("k3 - A")
    _ = two.build()
    assert two.works()[key]["thread"] == "A"


# -- importance ----------------------------------------------------------------------
def test_every_work_has_its_place_in_each_order_of_the_program(two: Map) -> None:
    old, new = record("k3", "Old", 2020), record("k4", "New", 2026)
    two.folder.enter(old, new, grade=4, thread="A")
    two.folder.enter(record("k5", "Core", 1999), grade=5, thread="A")
    two.folder.cite(("k4", "k3"), ("k1", "k3"))
    _ = two.build()
    page = two.data()
    assert [order["id"] for order in page["orders"]] == [
        "links",
        "foundations",
        "recent",
    ]
    key_of = {"k1": two.k1, "k2": two.k2}
    for order in page["orders"]:
        listed = two.folder.listed("survey", "--by", order["id"])
        heading = two.folder.run("show", "survey", "--by", order["id"]).out
        assert f", by {order['name'].lower()}\n" in heading
        works = sorted(page["papers"], key=lambda work: work["rank"][order["id"]])
        assert [w["key"] for w in works] == [key_of.get(pid, pid) for pid in listed]
        assert [w["rank"][order["id"]] for w in works] == [1, 2, 3, 4, 5]
    # What matters most comes first, and is open at first.
    assert page["papers"][0]["key"] == page["initial"] == "k5"


@pytest.mark.parametrize(
    ("grades", "begins_at", "everything"),
    [
        ([3, 4, 5], 4, "All (3+)"),
        ([5], 4, "All (3+)"),
        ([3, 3], 0, "All (3+)"),
        ([], 0, "All (3+)"),
        ([2, 3], 0, "All"),  # there is a note on the 2
    ],
)
def test_the_map_opens_at_the_papers_that_matter_most(
    folder: Folder, grades: list[int], begins_at: int, everything: str
) -> None:
    for i, grade in enumerate(grades):
        folder.enter(record(f"p{i}", f"Paper {'x' * i}"), grade=grade, thread="A")
        if grade < 3:
            _ = folder.run("note", f"p{i}")
    _ = folder.run("atlas")
    page = folder.page()
    assert len(page["papers"]) == len(grades)
    assert page["cut"] == begins_at
    assert page["cuts"] == [
        {"name": "Core (5)", "from": 5},
        {"name": "Key (4+)", "from": 4},
        {"name": everything, "from": 0},
    ]


def test_a_paper_without_a_date_is_told_of_and_may_get_one(two: Map) -> None:
    undated = {**record("k3", "Undated"), "year": None}
    two.folder.enter(undated, {**undated, "paperId": "k4"}, grade=4, thread="A")
    _ = two.folder.run("note", "k3")
    key = two.folder.note("k3").stem.removeprefix("@")
    done = two.build()
    assert "warning: 2 work(s) have no date, so in the ranked list only" in done.err
    assert f": @{key}, k4 'Undated'; dates in atlas.json gives them one" in done.err
    assert two.works()[key]["date"] == two.works()["k4"]["date"] == ""
    assert two.works()[key]["t"] is None
    _ = two.build(dates={key: "2023-11", two.k1: "2020"})
    works = two.works()
    assert (works[key]["date"], works[two.k1]["date"]) == ("2023-11", "2020")


def test_a_work_is_drawn_at_its_day_and_shows_as_much_of_it_as_is_known(
    two: Map,
) -> None:
    preprint = record("k3", "In print by now", date="2026-01-16", arxiv="2602.1")
    vague = record("k4", "Of some day in the year", year=2026)
    two.folder.enter(preprint, vague, grade=4, thread="A")
    _ = two.build()
    works = two.works()
    assert (works["k3"]["date"], works["k4"]["date"]) == ("2026-01-16", "2026")
    assert works["k3"]["t"] == pytest.approx(2026 + 15.5 / 31 / 12)
    assert works["k4"]["t"] == 2026.5
    _ = two.build(dates={"k3": "2020-02"})
    assert two.works()["k3"]["date"] == "2020-02"
    _ = two.build(dates={"k3": "2020-2", "k4": "2020-2-1"})
    works = two.works()
    assert (works["k3"]["date"], works["k4"]["date"]) == ("2020-02", "2020-02-01")


def test_a_note_dates_a_work_that_s2_does_not(two: Map) -> None:
    two.folder.enter({**record("k3", "Undated"), "year": None}, grade=4, thread="A")
    _ = two.folder.run("note", "k3")
    note = two.folder.note("k3").stem
    for written, date in (("2024-05-03", "2024-05-03"), ("2024, May", "2024")):
        _ = two.folder.edit(note, f"date={written}")
        _ = two.build()
        assert two.works()[note.removeprefix("@")]["date"] == date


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
    assert data["initial"] == two.k2  # the newer of two that are equal
    asked = ["Problem", "Setting", "Main result", "Claim", "Limitations"]
    assert data["detail"] == asked


@pytest.mark.parametrize("text", [b'{"title": "Mine",}', b'{"title": "\xff"}'])
def test_a_config_that_is_no_json_is_not_overwritten_or_passed_over(
    two: Map, text: bytes
) -> None:
    config = two.folder.dir / "atlas.json"
    _ = config.write_bytes(text)
    done = two.folder.run("atlas", code=1)
    assert "atlas.json is no valid JSON: " in done.err
    assert "position " in done.err or "line 1 column" in done.err
    assert config.read_bytes() == text


def test_cards_are_on_the_page_as_they_are_written(two: Map) -> None:
    card = {"title": "Try X", "body": "Use `tool`", "refs": [two.k1]}
    _ = two.build(cards={"possibilities": [card]})
    assert two.data()["cards"]["possibilities"] == [card]


GUARANTEE = {"facet": "guarantee"}
CARD = {"title": "t", "body": "b"}
NO_WORK = "'no2026' is no note on the map (there are: "
NO_THREAD = "'Z' is no thread of the survey (there are: A, B)"
NO_VALUE = "'exact' is no value of the facet (there are: lossless, lossy)"
NO_FACET = "'nope' is no facet of the survey (there are: guarantee)"
STYLE_KEYS = "allowed: facet, label"


@pytest.mark.parametrize(
    ("config", "mistakes"),
    [
        # What the survey does not have.
        ({"initial": "no2026"}, [f"initial: {NO_WORK}"]),
        ({"shorts": {"no2026": "x"}}, ["shorts: 'no2026' is no note of the survey"]),
        ({"roles": {"no2026": "x"}}, ["roles: 'no2026' is no note of the survey"]),
        ({"dates": {"no2026": "2026"}}, ["dates: 'no2026' is no note of the survey"]),
        ({"background_threads": ["A", "Z"]}, [f"background_threads[1]: {NO_THREAD}"]),
        ({"detail": ["Seting"]}, ["detail[0]: 'Seting' is no field of the notes"]),
        (
            {"cards": {"progression": {"Z": [["no2026", "text"]]}}},
            [
                f"cards.progression: {NO_THREAD}",
                f"cards.progression.Z[0][0]: {NO_WORK}",
            ],
        ),
        *(
            (
                {"cards": {section: [{**CARD, "refs": ["no2026"], "thread": "Z"}]}},
                [
                    f"cards.{section}[0].refs[0]: {NO_WORK}",
                    f"cards.{section}[0].thread: {NO_THREAD}",
                ],
            )
            for section in (
                "sota",
                "directions",
                "insights",
                "open",
                "possibilities",
                "methods",
            )
        ),
        (
            {"cards": {"table": {"rows": [{}, {"refs": ["no2026"]}]}}},
            [f"cards.table.rows[1].refs[0]: {NO_WORK}"],
        ),
        ({"filters": [{"facet": "nope"}]}, [f"filters[0].facet: {NO_FACET}"]),
        (
            {"shape": {"facet": "nope", "map": {"exact": "circle"}}},
            [f"shape.facet: {NO_FACET}"],
        ),
        (
            {"shape": {"map": {"exact": "circle"}, **GUARANTEE}},
            [f"shape.map: {NO_VALUE}"],
        ),
        ({"badge": {**GUARANTEE, "map": {"exact": "x"}}}, [f"badge.map: {NO_VALUE}"]),
        (
            {"ring": {**GUARANTEE, "solid": ["exact"], "dashed": ["exact"]}},
            [f"ring.solid[0]: {NO_VALUE}", f"ring.dashed[0]: {NO_VALUE}"],
        ),
        # A key that the format does not have, or lacks.
        ({"titel": "x"}, ["atlas.json: no key 'titel' here (allowed: title, eyebrow,"]),
        (
            {"cards": {"insight": []}},
            ["cards: no key 'insight' here (allowed: sota, directions, "],
        ),
        (
            {"cards": {"open": [CARD, {"titel": "x"}]}},
            ["cards.open[1]: no key 'titel' here (allowed: title, body, thread, refs)"],
        ),
        (
            {"shape": {**GUARANTEE, "solid": []}},
            [f"shape: no key 'solid' here ({STYLE_KEYS}, map)"],
        ),
        (
            {"filters": [{"label": "x"}]},
            ["filters[0]: needs 'facet'"],
        ),
        # A value of another kind.
        (
            {"title": ["x"], "cards": {"insights": "text"}},
            [
                'title: want TEXT, got ["x"]',
                'cards.insights: want [CARD, ...], got "text"',
            ],
        ),
        (
            {"cards": {"table": {"columns": "x"}}},
            ['cards.table.columns: want [TEXT, ...], got "x"'],
        ),
        ({"title": 2026}, ["title: want TEXT, got 2026"]),
        (
            {"cards": {"progression": [["A", "text"]]}},
            ["cards.progression: want {THREAD: [[KEY, TEXT], ...], ...}, got [["],
        ),
        (
            {"cards": {"progression": {"A": "first this, then that, and then more"}}},
            ['cards.progression.A: want [[KEY, TEXT], ...], got "first this,'],
        ),
        (
            {"cards": {"progression": {"A": [["one"], "ab", ["a", "b", "c"]]}}},
            [
                'cards.progression.A[0]: want [KEY, TEXT], got ["one"]',
                'cards.progression.A[1]: want [KEY, TEXT], got "ab"',
                'cards.progression.A[2]: want [KEY, TEXT], got ["a", "b", "c"]',
            ],
        ),
        (
            {"cards": {"table": {"rows": [["x"]]}, "open": [{"body": None}, "x"]}},
            [
                'cards.table.rows[0]: want {cells, refs}, got ["x"]',
                'cards.open[1]: want {title, body, thread, refs}, got "x"',
            ],
        ),
        (
            {"cards": {"table": {"rows": [{"cells": [True, None, 1, 1.5]}]}}},
            [
                "cards.table.rows[0].cells[0]: want TEXT or NUMBER, got true",
                "cards.table.rows[0].cells[1]: want TEXT or NUMBER, got null",
            ],
        ),
        (
            {"shape": {**GUARANTEE, "map": {"lossy": "star"}}},
            ['shape.map.lossy: want circle|diamond|half|square|dot, got "star"'],
        ),
    ],
)
def test_every_mistake_in_a_config_is_named_and_nothing_is_built(
    two: Map, config: dict[str, object], mistakes: list[str]
) -> None:
    done = two.build(**config, code=1)
    *named, count, hint = done.err.splitlines()
    assert len(named) == len(mistakes), named
    for line, mistake in zip(named, mistakes, strict=True):
        assert line.startswith(mistake)
    assert count.startswith(f"atlas not written: {len(mistakes)} mistake(s) in ")
    assert hint == "`survey.py atlas --help` shows how to write atlas.json"
    assert not (two.folder.dir / "atlas.html").exists()
    assert two.folder.outside.asked == []


def test_what_is_written_of_a_paper_without_a_note_goes_by_its_id(two: Map) -> None:
    folder = two.folder
    whole = "c" * 40
    folder.enter({**record(whole, "Read by nobody"), "year": None}, grade=3, thread="A")
    folder.enter(record("d1", "Out of the survey"), grade=2)
    short = {whole[:8]: "Mine", "d1": "Kept for when it is back"}
    _ = two.build(shorts=short, roles={whole: "The third"}, dates={whole: "2023-11"})
    work = two.works()[whole]
    assert (work["short"], work["role"], work["date"]) == (
        "Mine",
        "The third",
        "2023-11",
    )
    # It holds when somebody reads the paper after all.
    _ = folder.run("note", whole)
    _ = two.build(shorts=short)
    assert two.works()[folder.note(whole).stem.removeprefix("@")]["short"] == "Mine"


def test_two_names_for_one_work_are_a_mistake(two: Map) -> None:
    done = two.build(roles={two.k1: "First", "k2": "Second", "k1": "Other"}, code=1)
    twice = f"roles: {two.k1!r} and 'k1' are one work, so keep one\n"
    assert done.err.startswith(f"{twice}atlas not written: 1 mistake(s) in ")


def test_an_id_that_fits_several_papers_is_a_mistake(two: Map) -> None:
    done = two.build(shorts={"k": "Which?"}, code=1)
    assert done.err.startswith("shorts: 'k' is no note of the survey (there are: ")
    assert "), and 2 papers have an id that starts with 'k': give more\n" in done.err


@pytest.mark.parametrize(
    "date", ["2026-13", "2026-01-32", "2026/01", "26-01", "soon", ""]
)
def test_a_date_that_is_none_is_a_mistake(two: Map, date: str) -> None:
    done = two.build(dates={two.k1: date}, code=1)
    assert f"dates.{two.k1}: {date!r} is no date like 2026-01-31" in done.err


def test_a_name_that_is_nearly_right_is_told_what_is_close(folder: Folder) -> None:
    names = [f"Paper{'x' * i}" for i in range(13)]
    papers = [record(f"p{i}", name) for i, name in enumerate(names)]
    folder.enter(*papers, grade=4, thread="A")
    _ = folder.run("note")
    config = folder.dir / "atlas.json"
    _ = config.write_text('{"initial": "lovelace2025papr"}', encoding="utf-8")
    offer = folder.run("atlas", code=1).err.partition("(close: ")[2]
    assert offer.startswith("lovelace2025paper")
    assert offer.partition(")")[0].count(",") < len(names) - 1


def test_a_card_cannot_name_a_work_that_is_not_on_the_map(two: Map) -> None:
    two.folder.enter(record("k3", "Left out, on no thread"), grade=2)
    _ = two.folder.run("note", "k3")
    key = two.folder.note("k3").stem.removeprefix("@")
    done = two.build(initial=key, roles={key: "Fine, once it is there"}, code=1)
    why = "(it is on no thread, and its paper is not in the survey)"
    assert done.err.startswith(f"initial: '{key}' is no note on the map {why}\n")
    assert "roles" not in done.err


def test_a_card_can_name_only_a_work_that_has_a_note(two: Map) -> None:
    two.folder.enter(record("k3", "On the map, and nobody wrote on it"), grade=5)
    done = two.build(cards={"open": [{**CARD, "refs": ["k3"]}]}, code=1)
    assert "cards.open[0].refs[0]: 'k3' is no note on the map" in done.err


@pytest.mark.parametrize(
    "config",
    [
        {"shape": None, "filters": None, "cards": {"insights": None}},
        {"cards": {"open": [{**CARD, "refs": None}], "table": None}},
        {"cards": {"table": {"columns": ["n"], "rows": [{"cells": [12]}, {}]}}},
        {"detail": ["setting", "Limit"]},  # found as an answer is, by how it starts
    ],
)
def test_a_config_may_leave_things_out(two: Map, config: dict[str, object]) -> None:
    assert "atlas.html: 2 works" in two.build(code=0, **config).out


def test_the_help_shows_a_config_that_builds(folder: Folder) -> None:
    text = folder.run("atlas", "--help").out
    example = text.partition("\nExample:\n\n")[2]
    facets = (
        "--facet",
        "control=fixed,adaptive",
        "--facet",
        "evidence=measured,modelled",
    )
    _ = folder.run("init", *facets)
    smith = {**record("k1", "Fast decoding"), "authors": [{"name": "Al Smith"}]}
    jones = {**record("k2", "Tuned decoding", 2026), "authors": [{"name": "Di Jones"}]}
    folder.enter(smith, jones, grade=4, thread="A")
    _ = folder.run("note")
    _ = (folder.dir / "atlas.json").write_text(example, encoding="utf-8")
    _ = folder.run("atlas")
    stated = cast("dict[str, object]", json.loads(example))
    page = folder.page()
    assert (page["title"], page["cards"]) == (stated["title"], stated["cards"])


def test_a_survey_without_threads_has_one_lane(folder: Folder) -> None:
    folder.set_meta(threads={})
    folder.enter(record("k1", "Some paper"), grade=4)
    out = folder.run("atlas").out
    assert ["init", str(folder.dir), "--thread", "ID:NAME"] in commands_in(out)
    assert [thread["name"] for thread in folder.page()["threads"]] == ["No thread"]


def test_more_lanes_than_colours_are_warned_about(folder: Folder) -> None:
    threads = {f"T{i}": {"name": f"Thread {i}", "sub": ""} for i in range(11)}
    folder.set_meta(threads=threads)
    for i, thread in enumerate(threads):
        folder.enter(record(f"p{i}", f"Paper{'x' * i}"), grade=4, thread=thread)
    _ = folder.run("note")
    done = folder.run("atlas")
    assert "11 threads but 10 thread colours" in done.err


def test_an_atlas_can_have_every_view(two: Map) -> None:
    two.know_authors()
    card = {"title": "t", "body": "b", "thread": "A", "refs": [two.k1]}
    done = two.build(
        cards={
            "progression": {"A": [[two.k1, "came first"]]},
            "sota": [card],
            "directions": [card],
            "insights": [card],
            "open": [card],
            "methods": [{"title": "t", "body": "b"}],
            "table": {"title": "t", "rows": [{"cells": ["x"], "refs": [two.k2]}]},
        }
    )
    assert "standard views: all present" in done.out


def test_a_section_without_cards_is_no_tab(two: Map) -> None:
    done = two.build(cards={"insights": [], "progression": {}})
    assert two.data()["cards"] == {}
    assert "- Insights: " in done.out


def test_steps_on_a_thread_without_works_are_not_lost_in_silence(two: Map) -> None:
    _ = two.folder.run("init", "--thread", "C:Gamma")
    done = two.build(cards={"progression": {"C": [[two.k1, "came first"]]}})
    assert "cards.progression.C is not shown: no work on the map is of that" in done.err
    assert "- How the state of the art moved: " in done.out
    steps = [[two.k1, "came first"]]
    _ = two.build(cards={"progression": {"C": steps, "A": steps, "B": []}})
    assert two.data()["cards"] == {"progression": {"A": steps}}


def test_missing_views_are_named(two: Map) -> None:
    out = two.build(cards={"insights": [{"title": "t", "body": "b"}]}).out
    assert "Insights:" not in out
    assert "Insights:" in two.build().out
    for title in (
        "How the state of the art moved",
        "Your ideas vs. evidence (any table)",
        "State of the art",
        "New directions",
        "Open questions",
        "Methods & benchmarks",
        "Research groups: none found",
    ):
        assert title in out
    assert "Possibilities" not in out  # only older summaries have them


# -- what the web says ---------------------------------------------------------------
def test_the_page_has_what_the_web_says_as_it_was_written(two: Map) -> None:
    text = "# Web\n\n- [Docs](https://x.org), 2026-01-02. Reliability: high </script>\n"
    path = two.folder.dir / "web-sources.md"
    _ = path.write_text(text, encoding="utf-8")
    done = two.build()
    assert two.data()["web"] == text.splitlines()[1:]  # the tab has the title
    assert "</script" not in data_block(two.page())
    # Its sources are none of the works, nor is it a view that every survey has.
    assert "2 works in 2 lanes" in done.out
    assert "web" not in done.out.partition("standard views missing:")[2].lower()


def test_what_the_web_says_keeps_its_headings(two: Map) -> None:
    text = "# Facts\n\nOne\n\n# Repos"
    _ = (two.folder.dir / "web-sources.md").write_text(text, encoding="utf-8")
    _ = two.build()
    assert two.data()["web"] == text.splitlines()


@pytest.mark.parametrize("text", [None, "", " \n", "# Web\n"])
def test_without_a_word_from_the_web_the_page_has_none(
    two: Map, text: str | None
) -> None:
    if text is not None:
        _ = (two.folder.dir / "web-sources.md").write_text(text, encoding="utf-8")
    _ = two.build()
    assert two.data()["web"] is None


# -- the page itself -----------------------------------------------------------------
def test_no_text_can_end_the_script_of_the_page_or_keep_it_open(two: Map) -> None:
    _ = two.build(lede="<!-- <script>")
    page = two.page()
    assert "<" not in data_block(page)  # though the title of k2 has "</script>"
    assert two.works()[two.k2]["title"].endswith("routing</script>")
    assert two.data()["lede"] == "<!-- <script>"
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
    # The other styles add to the base. All but the first four, which know
    # nothing of the page, use what the core defines, and boot.js starts it.
    assert min(styles, key=places.__getitem__) == "base.css"
    in_order = sorted(modules, key=places.__getitem__)
    assert in_order[4] == "core.js"
    assert in_order[-1] == "boot.js"


def test_every_page_credits_semantic_scholar(two: Map) -> None:
    _ = two.build(footer="Mine")
    # In the markup itself, so that nobody has to write it and no script to run.
    markup, _, _ = two.page().partition("<script>")
    credit = '<a href="https://www.semanticscholar.org/">Semantic Scholar</a>'
    assert f"Paper data from {credit}" in markup


def test_a_page_says_how_it_is_to_be_read(two: Map) -> None:
    _ = two.build()
    assert two.page().startswith('<!doctype html>\n<meta charset="utf-8">\n')


def test_the_script_looks_only_for_what_the_page_has() -> None:
    assets = SCRIPTS.parent / "assets" / "atlas"
    text = "".join(path.read_text(encoding="utf-8") for path in assets.iterdir())
    has = set(re.findall(r"""\bid(?:="|: ")([\w-]+)""", text))
    sought = set(re.findall(r"""(?:"#|ById\(")([\w-]+)[" ]""", text))
    assert {"tl", "earlier", "gsvg"} <= sought <= has


def test_the_script_of_the_page_parses(two: Map, pytester: pytest.Pytester) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node, to parse JavaScript")
    two.know_authors()
    _ = two.build()
    scripts = re.findall(r"<script>(.*?)</script>", two.page(), re.DOTALL)
    script = pytester.path / "atlas.js"
    _ = script.write_text("\n".join(cast("list[str]", scripts)), encoding="utf-8")
    assert pytester.run(node, "--check", script).ret == 0


def test_a_published_page_can_be_compared(two: Map, tmp_path: Path) -> None:
    published = tmp_path / "old.html"

    def changes() -> str:
        return two.folder.run("atlas-diff", published).out

    def publish() -> None:
        _ = shutil.copy(two.folder.dir / "atlas.html", published)

    _ = two.build()
    publish()
    assert changes() == "no data changes\n"
    now = published.read_text(encoding="utf-8")
    assert '"tables":{},' in now  # which a page from before these does not have
    _ = published.write_text(now.replace('"tables":{},', ""), encoding="utf-8")
    assert changes() == "no data changes\n"
    card = {"title": "t", "body": "b"}
    _ = two.build(cards={"possibilities": [card]}, title="Renamed", filters=[])
    out = changes()
    assert "cards.possibilities: 0 → 1 item(s)" in out
    assert "title: 'Survey atlas' → 'Renamed'" in out
    assert "papers:" not in out
    publish()
    _ = two.build(roles={two.k1: "First"}, cards={"possibilities": [card]})
    out = changes()
    assert f"~1 (e.g. {two.k1})" in out
    assert "cards" not in out
    table = "## State of the art\n| Leads |\n|---|\n| One |\n"
    _ = (two.folder.dir / "SUMMARY.md").write_text(table, encoding="utf-8")
    _ = two.build(roles={two.k1: "First"}, cards={"possibilities": [card]})
    assert "tables.sota: changed\n" in changes()
    publish()
    _ = (two.folder.dir / "web-sources.md").write_text("# Web\n\nNew", encoding="utf-8")
    _ = two.build(roles={two.k1: "First"}, cards={"possibilities": [card]})
    assert changes() == "web: changed (None → 2)\n"


def test_cards_and_tables_are_compared_with_a_page_that_has_them_or_not(
    two: Map, tmp_path: Path
) -> None:
    summary = two.folder.dir / "SUMMARY.md"
    leads = "## State of the art\n| Leads |\n|---|\n"
    card = {"title": "t", "body": "b"}

    def published(name: str, cards: int, table: str) -> Path:
        _ = summary.write_text(table, encoding="utf-8")
        _ = two.build(cards={"possibilities": [card] * cards} if cards else {})
        return Path(shutil.copy(two.folder.dir / "atlas.html", tmp_path / name))

    none = published("none.html", 0, "")
    # As a page from before these has it.
    text = none.read_text(encoding="utf-8")
    for name in ("cards", "tables"):
        text = text.replace(f'"{name}":{{}},', "")
    assert '"cards"' not in text
    assert '"tables"' not in text
    _ = none.write_text(text, encoding="utf-8")
    two_cards = published("two.html", 2, f"{leads}| One |\n")
    three_cards = published("three.html", 3, f"{leads}| Two |\n")

    def changes(before: Path, after: Path) -> str:
        _ = shutil.copy(after, two.folder.dir / "atlas.html")
        return two.folder.run("atlas-diff", before).out

    table = "tables.sota: changed\n"
    out = "cards.possibilities: {} → {} item(s)\n" + table
    assert changes(two_cards, three_cards) == out.format(2, 3)
    assert changes(none, two_cards) == out.format(0, 2)
    assert changes(two_cards, none) == out.format(2, 0)


def test_only_atlas_pages_can_be_compared(two: Map, tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    done = two.folder.run("atlas-diff", page, code=1)
    assert "the survey has no page yet" in done.err
    assert commands_in(done.err) == [["atlas", str(two.folder.dir)]]
    _ = two.build()
    done = two.folder.run("atlas-diff", page, code=1)
    assert done.err == f"cannot read {page}: No such file or directory\n"
    for other in ("<html>Something else</html>", "const DATA = oops;\n</script>"):
        _ = page.write_text(other)
        done = two.folder.run("atlas-diff", page, code=1)
        assert done.err == f"{page} is no page that atlas built\n"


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


def summarized(two: Map, **cards: object) -> Result:
    """Build the atlas of a survey with this summary and these cards by hand."""
    _ = (two.folder.dir / "SUMMARY.md").write_text(SUMMARY, encoding="utf-8")
    return two.build(cards=cards)


def test_the_lists_of_the_summary_become_cards(two: Map) -> None:
    before = SUMMARY.replace("smith2025foo", two.k1)
    _ = (two.folder.dir / "SUMMARY.md").write_text(before, encoding="utf-8")
    _ = two.folder.run("atlas")
    cards = two.data()["cards"]
    baseline, verifier = cards["possibilities"]
    assert baseline == {
        "title": "Try the cheap baseline",
        "body": f"Gain correction `@{two.k1}` first.",
        "refs": [two.k1],
    }
    assert verifier["body"] == "Fewer experts per token, escalate the rest."
    assert cards["open"][1]["body"] == "untested above 16."
    titles = [card["title"] for card in cards["open"]]
    assert titles == ["Divergence on one harness", "Batch regime"]
    assert not (two.folder.dir / "atlas.json").exists()  # that is for people to write


@pytest.mark.parametrize(
    ("heading", "section"),
    [
        ("State of the art", "sota"),
        ("The state-of-the-art, by setting", "sota"),
        ("New directions", "directions"),
        ("3. State of the art", "sota"),
        ("Open questions", "open"),
        ("Open questions on the state of the art", "open"),
    ],
)
def test_each_numbered_part_of_a_summary_has_its_section(
    two: Map, heading: str, section: str
) -> None:
    text = f"# Survey\n\n## {heading}\n\n1. **Busy servers.** Up to 2x [@{two.k1}].\n"
    _ = (two.folder.dir / "SUMMARY.md").write_text(text, encoding="utf-8")
    _ = two.build()
    card = {
        "title": "Busy servers",
        "body": f"Up to 2x [@{two.k1}].",
        "refs": [two.k1],
    }
    assert two.data()["cards"] == {section: [card]}


def test_a_summary_may_cite_what_is_not_on_the_map(two: Map) -> None:
    done = summarized(two)
    assert "SUMMARY.md cites @smith2025foo under 'Try the cheap" in done.err
    assert two.data()["cards"]["possibilities"][0]["refs"] == []


def test_a_page_follows_the_summary(two: Map) -> None:
    _ = summarized(two)
    shorter = SUMMARY.replace("1. Divergence on one harness. Nobody has done it.\n", "")
    _ = (two.folder.dir / "SUMMARY.md").write_text(shorter, encoding="utf-8")
    _ = two.folder.run("atlas")
    assert [c["title"] for c in two.data()["cards"]["open"]] == ["Batch regime"]


def test_the_table_of_a_section_is_on_the_page(two: Map) -> None:
    rows = ["| Setting | Leads |", "|---|---|", f"| Chat | [@{two.k1}] |"]
    lines = ["## State of the art", "", "Hard.", "", *rows, "", "## Coverage", "| a |"]
    text = "\n".join(lines)
    _ = (two.folder.dir / "SUMMARY.md").write_text(text, encoding="utf-8")
    done = two.build()
    tables = two.data()["tables"]
    assert [row for row in tables["sota"] if row] == rows
    assert set(tables) == {"sota"}
    assert "- State of the art: " not in done.out
    assert "SUMMARY.md cites" not in done.err


def test_a_table_may_cite_what_is_not_on_the_map(two: Map) -> None:
    text = f"## State of the art\n| Leads |\n|---|\n| [@{two.k1}] [@smith2025foo] |\n"
    _ = (two.folder.dir / "SUMMARY.md").write_text(text, encoding="utf-8")
    err = two.build().err
    assert "SUMMARY.md cites @smith2025foo in a sota table, and the map has" in err
    assert f"cites @{two.k1}" not in err


def test_a_heading_without_a_numbered_list_has_no_cards(two: Map) -> None:
    prose = "# Survey\n\n## Open questions\n\nMany.\n\n- One of them\n"
    summary = two.folder.dir / "SUMMARY.md"
    _ = summary.write_text(prose, encoding="utf-8")
    mine = {"title": "Déjà vu", "body": "By hand."}
    assert "SUMMARY.md" not in two.build(cards={"open": [mine]}).err
    assert two.data()["cards"]["open"] == [mine]
    listed = f"{prose}\n## Open questions, in order\n\n1. The first. Of all.\n"
    _ = summary.write_text(listed, encoding="utf-8")
    _ = two.build()
    assert [card["title"] for card in two.data()["cards"]["open"]] == ["The first"]


def test_cards_written_by_hand_count_before_the_summary(two: Map) -> None:
    mine = {"title": "Déjà vu", "body": "By hand."}
    done = summarized(two, open=[mine], insights=[mine], possibilities=[])
    cards = two.data()["cards"]
    assert cards["open"] == cards["insights"] == [mine]
    assert len(cards["possibilities"]) == 2
    assert "cards.open in atlas.json is shown, not the list in SUMMARY.md" in done.err
    # As from a list that an older version copied into atlas.json.
    older = [
        {"title": "Divergence on one harness", "body": "Nobody has done it."},
        {"title": "Batch regime", "body": "untested above 16.", "refs": [two.k1]},
    ]
    assert "atlas.json is shown" not in summarized(two, open=older).err
    older[1]["body"] = "tested up to 32 by now."
    assert "atlas.json is shown" in summarized(two, open=older).err
