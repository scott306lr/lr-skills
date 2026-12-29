"""What the page of the atlas works out for itself, run by node: the modules that need
no browser. How the page then looks is for a person to see."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING, Protocol, TypedDict, cast

import pytest

from tests.support import SKILL

if TYPE_CHECKING:
    from collections.abc import Sequence


ASSETS = SKILL / "assets" / "atlas"


class Script(Protocol):
    def __call__(self, function: str, *args: object) -> object: ...


@pytest.fixture
def script(pytester: pytest.Pytester) -> Script:
    """Calls a JavaScript function with these arguments."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node, to run JavaScript")
    names = ("text.js", "layout.js", "filter.js", "ties.js")
    source = "".join((ASSETS / name).read_text(encoding="utf-8") for name in names)

    def call(function: str, *args: object) -> object:
        file = pytester.path / "call.js"
        run = f"console.log(JSON.stringify(({function})(...{json.dumps(args)})));"
        _ = file.write_text(source + run, encoding="utf-8")
        done = pytester.run(node, file)
        assert done.ret == 0
        return cast("object", json.loads(done.outlines[-1]))

    return call


# -- text ----------------------------------------------------------------------------
# A chip for the works k2024a and k2024b, and none for anything else.
CHIP = '(key) => /^k2024[ab]$/.test(key) ? `<${key}>` : ""'


def link(url: str, text: str = "") -> str:
    return f'<a href="{url}" target="_blank" rel="noopener">{text or url}</a>'


@pytest.mark.parametrize(
    ("text", "html"),
    [
        (
            "**So** use `a**b**c` <now>",
            "<strong>So</strong> use <code>a**b**c</code> &lt;now&gt;",
        ),
        ("**use `x` & y**", "<strong>use <code>x</code> &amp; y</strong>"),
        ("Falls [@k2024a]. And", "Falls <k2024a>. And"),
        ("As in `@k2024a`, @k2024b.", "As in <k2024a>, <k2024b>."),
        ("[@k2024a; @k2024b]", "<k2024a> <k2024b>"),
        ("[@k2024a, @gone2024]", "<k2024a> @gone2024"),
        ("[@gone2024] and me@k2024a.org", "[@gone2024] and me@k2024a.org"),
        (
            'see https://x.org/?b=1&c="2".',
            f"see {link('https://x.org/?b=1&amp;c=')}&quot;2&quot;.",
        ),
        (
            "[the <code>](https://x.org/a)",
            link("https://x.org/a", "the &lt;code&gt;"),
        ),
        ("[x](javascript:alert(1))", "[x](javascript:alert(1))"),
        ("**<img src=x>**", "<strong>&lt;img src=x&gt;</strong>"),
        (12, "12"),
        (None, ""),
    ],
)
def test_text_becomes_html(script: Script, text: object, html: str) -> None:
    assert script(f"(text) => rich(text, {CHIP})", text) == html


def test_a_card_links_each_work_once(script: Script) -> None:
    show = f'(card_) => card(card_, "Question 1", "red", {CHIP})'
    refs = ["k2024a", "k2024b", "gone2024"]
    texts = {"title": "It `pays`", "body": "Up to **2x** [@k2024a]."}
    assert script(show, {**texts, "refs": refs}) == (
        '<div class="card" style="--c:red"><div class="kicker">Question 1</div>'
        "<h3>It <code>pays</code></h3><p>Up to <strong>2x</strong> <k2024a>.</p>"
        '<div class="reflist"><k2024b></div></div>'
    )
    bare = (
        '<div class="card" style="--c:red"><div class="kicker">Question 1</div></div>'
    )
    assert script(show, {}) == bare


def tabs(script: Script, cards: object) -> dict[str, str]:
    call = f"""(cards) => Object.fromEntries(
        cardTabs(cards, [{{id: "B", name: "Beta"}}], (thread) => "red", {CHIP})
            .map((tab) => [tab.title, tab.html]))"""
    return cast("dict[str, str]", script(call, cards))


def test_every_section_of_cards_is_a_tab_with_its_texts_alike(script: Script) -> None:
    text = "**Bold** `code` [@k2024a]"
    html = "<strong>Bold</strong> <code>code</code> <k2024a>"
    one = {"title": "t", "body": text, "thread": "B", "refs": ["k2024b"]}
    shown = tabs(
        script,
        {
            **{name: [one] for name in ("insights", "open", "possibilities")},
            "methods": [one],
            "methodsTitle": "Ways",
            "progression": {"B": [["k2024b", text]]},
            "table": {
                "title": "Any",
                "columns": [text],
                "rows": [{"cells": [1, text]}],
            },
        },
    )
    step = "How the state of the art moved"
    assert set(shown) == {
        *("Insights", "Open questions", "Possibilities", "Ways", "Any", step)
    }
    for title, panel in shown.items():
        assert html in panel, title
        assert ("<k2024b>" in panel) == (title != "Any")
        assert "Beta" in panel or title == "Any"


def test_a_table_may_lack_columns_and_cells(script: Script) -> None:
    rows = [{"cells": ["a", "b"], "refs": ["k2024a"]}, {}]
    panel = tabs(script, {"table": {"rows": rows}})["Table"]
    assert panel.count("<th>") == 3  # one for each cell, and the works to read
    assert panel.count("<td>") == 6


def test_names_are_shown_as_words(script: Script) -> None:
    assert script("words", "batch_evidence") == "batch evidence"
    assert script("words", "measured-serving") == "measured-serving"


# -- the filters ---------------------------------------------------------------------
WORK = {
    "key": "k",
    "thread": "A",
    "title": "Fast Decoding",
    "short": "FD",
    "facets": {"kind": "exact"},
    "fields": {"Problem": "Batches"},
}
ALL = {"threads": ["A", "B"], "facets": [], "q": ""}


def chosen(*values: str) -> dict[str, object]:
    return {"facets": [{"facet": "kind", "chosen": values}]}


def rule(script: Script, name: str, on: dict[str, object]) -> object:
    """What a rule of filter.js says of the work when the user has chosen this."""
    call = f"""(p, on) => {name}(p, {{...on,
        threads: new Set(on.threads),
        facets: on.facets.map((f) => ({{...f, chosen: new Set(f.chosen)}})),
        highlight: on.highlight ? new Set(on.highlight) : null}})"""
    return script(call, WORK, {**ALL, **on})


@pytest.mark.parametrize(
    ("on", "fades"),
    [
        ({}, False),
        ({"threads": ["B"]}, True),
        (chosen(), False),
        (chosen("exact", "lossy"), False),
        (chosen("lossy"), True),
        *(({"q": q}, False) for q in ("fast dec", "fd", "batches")),
        ({"q": "exact"}, True),
        ({"highlight": ["k"]}, False),
        ({"highlight": ["x"]}, True),
        ({"highlight": ["x"], "q": "fast"}, False),
        ({"highlight": ["k"], "threads": ["B"]}, True),
    ],
)
def test_the_timeline_fades_what_the_filters_leave_out(
    script: Script, on: dict[str, object], *, fades: bool
) -> None:
    assert rule(script, "faded", on) == fades


# -- the network of groups -----------------------------------------------------------
# Two labs, with one work that both wrote.
GROUPS = [
    {"id": 0, "works": ["a1", "a2", "both"]},
    {"id": 1, "works": ["b1", "both"]},
]
PEOPLE = {
    "ann": {"group": 0, "core": True, "papers": 3, "works": ["a1", "a2", "both"]},
    "bob": {"group": 1, "core": True, "papers": 5, "works": ["b1"]},
    "cy": {"group": 1, "core": True, "papers": 2, "works": ["b1", "both"]},
    "di": {"group": 0, "core": False, "papers": 2, "works": ["a1", "a2"]},
    "eve": {"group": None, "core": True, "papers": 4, "works": ["both"]},
}
WRITTEN = {
    "a1": ("X", ["ann", "di"]),
    "a2": ("Y", ["ann", "di"]),
    "both": ("Y", ["ann", "cy", "eve"]),
    "b1": ("X", ["bob", "cy"]),
}
CITATIONS = [["a1", "b1"], ["b1", "a2"], ["a1", "a2"], ["a2", "b1"]]


class Share(TypedDict, total=False):
    works: list[str]
    threads: dict[str, int]
    thread: str
    recurs: bool


class Ties(TypedDict):
    groups: dict[str, Share]
    people: dict[str, Share]
    authorsIn: dict[str, list[int]]
    coauthored: list[object]
    cited: list[object]
    together: list[object]


def ties(script: Script, *keys: str) -> Ties:
    works = [
        {"key": key, "thread": thread, "people": people}
        for key, (thread, people) in WRITTEN.items()
        if key in keys
    ]
    return cast("Ties", script("groupTies", works, CITATIONS, GROUPS, PEOPLE))


def recurring(found: Ties) -> set[str]:
    return {person for person, has in found["people"].items() if has.get("recurs")}


def test_the_network_ties_groups_and_authors_by_their_works(script: Script) -> None:
    found = ties(script, *WRITTEN)
    assert found["groups"]["0"] == {
        "works": ["a1", "a2", "both"],
        "threads": {"X": 1, "Y": 2},
        "thread": "Y",
    }
    assert found["authorsIn"]["both"] == [0, 1]
    assert found["coauthored"] == [{"a": 0, "b": 1, "by": ["both"]}]
    # The citation within a group is no tie.
    assert found["cited"] == [{"a": 0, "b": 1, "there": 2, "back": 1}]
    # Two works, or many papers. Never someone who is not of the core.
    assert recurring(found) == {"ann", "bob", "cy"}
    # A work of three ties two of them half as much as a work of two.
    assert found["together"] == [
        {"a": "ann", "b": "cy", "w": 0.5},
        {"a": "bob", "b": "cy", "w": 1},
    ]


def test_the_network_counts_only_the_works_it_is_given(script: Script) -> None:
    found = ties(script, "a1", "b1")
    assert found["groups"]["0"] == {"works": ["a1"], "threads": {"X": 1}, "thread": "X"}
    assert found["coauthored"] == []
    assert found["cited"] == [{"a": 0, "b": 1, "there": 1, "back": 0}]
    assert recurring(found) == {"bob"}  # the others have one work left
    assert found["together"] == []
    assert ties(script)["groups"]["1"] == {"works": [], "threads": {}}


def test_two_authors_have_one_tie_in_whatever_order_works_name_them(
    script: Script,
) -> None:
    people = {who: {"core": True, "papers": 5, "works": ["p", "q"]} for who in "xy"}
    works = [
        {"key": "p", "thread": "X", "people": ["x", "y"]},
        {"key": "q", "thread": "X", "people": ["y", "x"]},
    ]
    found = cast("Ties", script("groupTies", works, [], [], people))
    assert found["together"] == [{"a": "x", "b": "y", "w": 2}]


# -- the timeline --------------------------------------------------------------------
class Place(TypedDict):
    x: float
    row: int
    end: float


class Tick(TypedDict):
    x: float
    text: str


class Timeline(TypedDict):
    width: int
    place: dict[str, Place]
    rows: dict[str, int]
    ticks: list[Tick]
    fold: float | None
    today: float


TODAY = 2026.96
NEW, OLD = 2026.8, 1990.0
BEFORE = 10  # px of a mark on the left of its place


def work(key: str, year: float, lane: str = "A", width: int = 90) -> dict[str, object]:
    return {"key": key, "lane": lane, "t": year, "before": BEFORE, "after": width}


def many(number: int) -> list[dict[str, object]]:
    """Works spread over eleven years, three lanes and labels of 40 to 160 px."""
    return [
        work(f"w{i}", 2016 + i * 0.618 % 1 * 10.8, "ABC"[i % 3], 40 + i * 37 % 121)
        for i in range(number)
    ]


def drawn(script: Script, works: Sequence[object], room: int) -> Timeline:
    return cast("Timeline", script("timeline", works, TODAY, room))


def hidden(script: Script, plot: Timeline, left: float, room: int) -> object:
    return script("outOfSight", list(plot["place"].values()), left, room)


@pytest.mark.parametrize("room", [600, 776, 1200, 2000])
def test_few_works_are_all_in_view(script: Script, room: int) -> None:
    # The survey of the trial, whose two newest works were past the right edge.
    years = {"su": 2023.8, "liu": 2024.5, "magic": 2024.6, "vllm": 2026.04, "tune": NEW}
    plot = drawn(script, [work(key, year) for key, year in years.items()], room)
    assert plot["width"] == room
    assert hidden(script, plot, 0, room) == {"earlier": 0, "later": 0}
    xs = [plot["place"][key]["x"] for key in years]
    assert xs == sorted(xs)
    assert xs[-1] < plot["today"] <= room
    assert plot["fold"] is None


def test_a_map_without_works_is_drawn(script: Script) -> None:
    assert drawn(script, [], 776)["width"] == 776


def test_a_narrow_window_opens_at_the_newest_works(script: Script) -> None:
    room = 228
    plot = drawn(script, [work("old", 2023.1), work("new", NEW)], room)
    assert plot["width"] > room
    newest_end = plot["width"] - room
    assert hidden(script, plot, newest_end, room) == {"earlier": 1, "later": 0}
    assert hidden(script, plot, 0, room) == {"earlier": 0, "later": 1}


@pytest.mark.parametrize("number", [1, 40, 400])
def test_no_label_covers_another(script: Script, number: int) -> None:
    works = many(number)
    plot = drawn(script, works, 776)
    lane_of = {str(w["key"]): str(w["lane"]) for w in works}
    ends: dict[tuple[str, int], float] = {}
    for key, place in sorted(plot["place"].items(), key=lambda kv: kv[1]["x"]):
        row = (lane_of[key], place["row"])
        assert place["x"] - BEFORE >= ends.get(row, 0)
        assert place["row"] < plot["rows"][lane_of[key]]
        assert place["end"] <= plot["width"]
        ends[row] = place["end"]


def test_a_crowded_timeline_gets_wider_but_not_without_end(script: Script) -> None:
    widths = [drawn(script, many(n), 776)["width"] for n in (10, 120, 800)]
    assert widths[0] == 776 < widths[1] <= widths[2] == 1560
    assert drawn(script, many(800), 2000)["width"] == 2000


def test_a_long_past_is_folded(script: Script) -> None:
    works = [work("old", OLD), work("mid", 2024.0), work("new", NEW)]
    plot = drawn(script, works, 1000)
    fold = plot["fold"]
    assert fold is not None
    assert plot["place"]["old"]["x"] < fold < plot["place"]["mid"]["x"]
    assert fold < 1000 / 4
    texts = [tick["text"] for tick in plot["ticks"]]
    assert texts[0] == "1990"
    assert texts[-2:] == ["2026", "H2"]


def test_the_name_of_a_year_is_not_under_that_of_today(script: Script) -> None:
    plot = cast("Timeline", script("timeline", [work("a", 2023.5)], 2026.03, 776))
    last = plot["ticks"][-1]
    assert last["x"] < plot["today"]
    assert last["text"] == ""


# -- the network of groups -------------------------------------------------------------
def test_nodes_gather_by_thread_and_along_links(script: Script) -> None:
    nodes = [
        {"id": name, "thread": thread, "r": 10, "reach": 10, "label": ""}
        for name, thread in ("aA", "bA", "cB", "dC")
    ]
    links, threads = [{"a": "a", "b": "c", "w": 1}], [{"id": t} for t in "ABC"]
    call = """(nodes, ...rest) => {
        spread(nodes, ...rest);
        return nodes.map((n) => [Math.round(n.x), Math.round(n.y)]);
    }"""
    places = [[499, 160], [450, 104], [656, 342], [195, 398]]
    assert script(call, nodes, links, threads, 900, 600) == places


BELOW, ABOVE = [90, 110, 110, 130], [90, 70, 110, 90]
RIGHT, LEFT = [110, 90, 150, 110], [50, 90, 90, 110]


@pytest.mark.parametrize(
    ("taken", "place"),
    [
        ([], {"anchor": "middle", "x": 100, "y": 123}),
        ([BELOW], {"anchor": "middle", "x": 100, "y": 86}),
        ([BELOW, ABOVE], {"anchor": "start", "x": 115, "y": 104}),
        ([BELOW, ABOVE, RIGHT], {"anchor": "end", "x": 85, "y": 104}),
        ([BELOW, ABOVE, RIGHT, LEFT], None),
    ],
)
def test_a_label_goes_where_there_is_room(
    script: Script, taken: list[list[int]], place: object
) -> None:
    node = {"x": 100, "y": 100, "r": 10, "reach": 10, "label": "Abc"}
    call = "(n, taken) => { placeLabels([n], taken, 900); return n.lab; }"
    assert script(call, node, taken) == place


class Spot(TypedDict):
    x: float
    y: float


class Node(Spot):
    reach: float
    lab: Spot | None


class Network(TypedDict):
    width: int
    height: int
    titles: list[Spot]
    nodes: list[Node]
    boxes: list[tuple[float, float, float, float]]


THREADS = [{"id": t, "name": f"Thread {t} with a name"} for t in "ABCDE"]


def network(script: Script, number: int, threads: int, room: int) -> Network:
    nodes = [
        {"id": f"n{i}", "thread": "ABCDE"[i % threads], "r": 9, "reach": 15}
        | {"label": f"N. Somebody{i}"}
        for i in range(number)
    ]
    links = [{"a": f"n{i}", "b": f"n{i + 1}", "w": 1} for i in range(0, number - 1, 3)]
    call = """(nodes, ...rest) => {
        const drawing = network(nodes, ...rest);
        return {...drawing, nodes, boxes: [
            ...nodes.map(nodeBox),
            ...drawing.titles.map((t) => textBox(t.name, "title", t)),
            ...nodes.filter((n) => n.lab).map((n) => textBox(n.label, "label", n.lab)),
        ]};
    }"""
    return cast("Network", script(call, nodes, links, THREADS, room))


@pytest.mark.parametrize(
    ("number", "threads", "room", "height"),
    [
        (1, 1, 936, 100),
        (4, 2, 936, 200),
        (4, 2, 340, 220),
        (12, 3, 936, 460),
        (60, 5, 936, 760),
        (60, 5, 340, 760),
    ],
)
def test_the_drawing_of_the_groups_fits_what_is_in_it(
    script: Script, number: int, threads: int, room: int, height: int
) -> None:
    drawing = network(script, number, threads, room)
    assert drawing["width"] == (720 if (number, room) == (60, 340) else room)
    assert drawing["height"] <= height
    nodes, titles = drawing["nodes"], drawing["titles"]
    assert len(titles) == threads
    assert min(title["y"] for title in titles) >= 12
    reaches = [node["y"] + node["reach"] for node in nodes]
    assert drawing["height"] - 60 < max(reaches) <= drawing["height"]
    for node in nodes:
        assert node["reach"] <= node["x"] <= drawing["width"] - node["reach"]
        assert node["y"] >= node["reach"]
    if number <= 4 and room > 340:
        assert all(node["lab"] for node in nodes)


@pytest.mark.parametrize("room", [340, 936])
@pytest.mark.parametrize("number", [4, 12, 20, 60])
def test_no_title_or_label_covers_anything(
    script: Script, number: int, room: int
) -> None:
    drawing = network(script, number, min(number // 2, 5), room)
    boxes, nodes = drawing["boxes"], len(drawing["nodes"])
    assert len(boxes) > nodes
    for i, (left, top, right, bottom) in enumerate(boxes[nodes:], nodes):
        for x0, y0, x1, y1 in boxes[:i]:
            apart = left >= x1 or right <= x0 or top >= y1 or bottom <= y0
            assert apart


def test_without_groups_the_drawing_is_empty(script: Script) -> None:
    assert network(script, 0, 1, 936)["titles"] == []
