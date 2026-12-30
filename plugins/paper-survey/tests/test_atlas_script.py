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
        (
            "[`a` **b** <c>](https://x.org/a_(b)), then",
            link("https://x.org/a_(b)", "<code>a</code> <strong>b</strong> &lt;c&gt;")
            + ", then",
        ),
        (
            "([[Bug]: slow](https://x.org/1), [2] and [b](https://x.org/2))",
            (
                f"({link('https://x.org/1', '[Bug]: slow')}, [2] and "
                f"{link('https://x.org/2', 'b')})"
            ),
        ),
        (
            "*Do* **it**, *a <b> of [@k2024a]*.",
            "<em>Do</em> <strong>it</strong>, <em>a &lt;b&gt; of <k2024a></em>.",
        ),
        ("2 * 3 * 4, a*b*c and *", "2 * 3 * 4, a*b*c and *"),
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


def tabs(script: Script, cards: object, tables: object = None) -> dict[str, str]:
    call = f"""(cards, tables) => Object.fromEntries(
        cardTabs(cards, tables, [{{id: "B", name: "Beta"}}], (thread) => "red", {CHIP})
            .map((tab) => [tab.title, tab.html]))"""
    return cast("dict[str, str]", script(call, cards, tables or {}))


def test_every_section_of_cards_is_a_tab_with_its_texts_alike(script: Script) -> None:
    text = "**Bold** `code` [@k2024a]"
    html = "<strong>Bold</strong> <code>code</code> <k2024a>"
    one = {"title": "t", "body": text, "thread": "B", "refs": ["k2024b"]}
    shown = tabs(
        script,
        {
            "sota": [one],
            "directions": [one],
            "insights": [one],
            "open": [one],
            "possibilities": [one],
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
        *("State of the art", "New directions", "Insights"),
        *("Open questions", "Possibilities", "Ways", "Any", step),
    }
    for title, panel in shown.items():
        assert html in panel, title
        assert ("<k2024b>" in panel) == (title != "Any")
        assert "Beta" in panel or title == "Any"


def test_a_table_stands_above_the_cards_of_its_section(script: Script) -> None:
    rows = ["| Setting | Leads |", "|---|---|", "| Chat | [@k2024a] |"]
    shown = tabs(script, {"sota": [{"title": "Beneath"}]}, {"sota": rows})
    before, _, after = shown["State of the art"].partition("</table>")
    assert "<th>Leads</th>" in before
    assert "<td><k2024a></td>" in before
    assert "<h3>Beneath</h3>" in after
    assert "of 1" not in after  # it is no setting of its own
    assert "<table" in tabs(script, {}, {"sota": rows})["State of the art"]


def test_a_table_may_lack_columns_and_cells(script: Script) -> None:
    rows = [{"cells": ["a", "b"], "refs": ["k2024a"]}, {}]
    panel = tabs(script, {"table": {"rows": rows}})["Table"]
    assert panel.count("<th>") == 3  # one for each cell, and the works to read
    assert panel.count("<td>") == 6


def table(*rows: str) -> str:
    """The HTML of a table, its rows as HTML."""
    names, *cells = rows
    return (
        '<div class="tablewrap card scrolls"><table class="grid" style="--columns:2">'
        f"<thead><tr>{names}</tr></thead>"
        f"<tbody>{''.join(f'<tr>{row}</tr>' for row in cells)}</tbody></table></div>"
    )


@pytest.mark.parametrize(
    ("text", "html"),
    [
        (
            "# A\n## **B** <i>\n### C",
            "<h3>A</h3><h3><strong>B</strong> &lt;i&gt;</h3><h4>C</h4>",
        ),
        ("One\ntext.\n\nTwo #3 - 4", "<p>One text.</p><p>Two #3 - 4</p>"),
        (
            "Text\n- a\n- b\n\n* c\nAfter",
            (
                "<p>Text</p><ul><li><p>a</p></li>"
                "<li><p>b</p></li><li><p>c After</p></li></ul>"
            ),
        ),
        ("- a\n\nAfter", "<ul><li><p>a</p></li></ul><p>After</p>"),
        (
            "- a\n  goes on\n  - b\n    - c\n- d",
            (
                "<ul><li><p>a goes on</p><ul><li><p>b</p>"
                "<ul><li><p>c</p></li></ul></li></ul></li><li><p>d</p></li></ul>"
            ),
        ),
        (
            "3. a\n\n   more\n4. b",
            '<ol start="3"><li><p>a</p><p>more</p></li><li><p>b</p></li></ol>',
        ),
        # The end of a sentence at the start of a line.
        ("It came in\n2026. Then", "<p>It came in 2026. Then</p>"),
        ("```sh\n# a <b>\n\n- c\n```\nd", "<pre># a &lt;b&gt;\n\n- c</pre><p>d</p>"),
        ("```\nnever closed", "<pre>never closed</pre>"),
        (
            "| A | B |\n| --- | :-: |\n| a \\| b | `c` |\n| <d> |\nAfter",
            table(
                "<th>A</th><th>B</th>",
                "<td><strong>a | b</strong></td><td><code>c</code></td>",
                "<td><strong>&lt;d&gt;</strong></td><td></td>",
            )
            + "<p>After</p>",
        ),
        ("| no table |", "<p>| no table |</p>"),
        (
            "- [x](javascript:alert(1)) <img src=x onerror=alert(1)>",
            (
                "<ul><li><p>[x](javascript:alert(1)) &lt;img src=x onerror=alert(1)&gt;"
                "</p></li></ul>"
            ),
        ),
        ("As @k2024a says", "<p>As <k2024a> says</p>"),
        ("", ""),
    ],
)
def test_markdown_becomes_html(script: Script, text: str, html: str) -> None:
    lines = text.splitlines()
    assert script(f"(lines) => markdown(lines, {CHIP})", lines) == html


def test_the_reliability_of_a_web_source_stands_out(script: Script) -> None:
    lines = ["- Fast. Reliability: medium, as it is old. Reliability: unknown"]
    assert script(f"(lines) => webText(lines, {CHIP})", lines) == (
        '<ul><li><p>Fast. <span class="pill">Reliability: medium</span>, as it is old. '
        "Reliability: unknown</p></li></ul>"
    )


def test_the_values_of_a_facet_are_counted_after_its_label(script: Script) -> None:
    facet = {"facet": "how", "label": "How <fast>?", "values": ["by_hand", "b", "c"]}
    works = [{"facets": {"how": how}} for how in ("c", "by_hand", "c", None)]
    said = "How &lt;fast&gt;?: <b>1</b> by hand · <b>2</b> c"
    assert script("tally", facet, works) == said
    assert script("tally", facet, []) == ""


def test_names_are_shown_as_words(script: Script) -> None:
    assert script("words", "batch_evidence") == "batch evidence"
    assert script("words", "measured-serving") == "measured-serving"


def test_several_dates_are_shown_by_their_years(script: Script) -> None:
    dates = ["2025-03-02", "", "2024", "2025-01"]
    assert script("yearsOf", dates) == "2024\N{EN DASH}2025"
    assert script("yearsOf", ["2024-02", "2024"]) == "2024"
    assert script("yearsOf", [""]) == ""


# -- the filters ---------------------------------------------------------------------
WORK = {
    "key": "k",
    "thread": "A",
    "grade": 3,
    "date": "2024-05-03",
    "title": "Fast Decoding",
    "short": "FD",
    "role": "",
    "abstract": "We draft tokens.",
    "tldr": "",
    "authors": ["Ada Lovelace"],
    "facets": {"kind": "exact"},
    "fields": {"Problem": "Batches"},
}
ALL = {"cut": 0, "threads": ["A", "B"], "facets": [], "q": "", "sel": "other"}


def chosen(*values: str) -> dict[str, object]:
    return {"facets": [{"facet": "kind", "chosen": values}]}


def rule(script: Script, name: str, on: dict[str, object], **work: object) -> object:
    """What a rule of filter.js says of the work when the user has chosen this."""
    call = f"""(p, on) => {name}(p, {{...on,
        threads: new Set(on.threads),
        facets: on.facets.map((f) => ({{...f, chosen: new Set(f.chosen)}})),
        highlight: on.highlight ? new Set(on.highlight) : null}})"""
    return script(call, {**WORK, **work}, {**ALL, **on})


@pytest.mark.parametrize(
    ("on", "passes"),
    [
        ({}, True),
        ({"cut": 3}, True),
        ({"cut": 4}, False),
        ({"threads": ["B"]}, False),
        (chosen(), True),
        (chosen("exact", "lossy"), True),
        (chosen("lossy"), False),
        *(({"q": q}, True) for q in ("fast dec", "fd", "draft", "love", "batches")),
        ({"q": "exact"}, False),
        ({"sel": "k", "cut": 4}, False),  # it is there for another reason
    ],
)
def test_a_work_is_shown_when_it_passes_every_filter(
    script: Script, on: dict[str, object], *, passes: bool
) -> None:
    assert rule(script, "shown", on) == passes


def test_a_work_without_a_note_has_none_of_the_values_of_a_facet(
    script: Script,
) -> None:
    assert not rule(script, "shown", chosen("exact"), facets={})
    assert rule(script, "shown", chosen(), facets={})


@pytest.mark.parametrize(
    ("on", "fades"),
    [
        ({}, False),
        ({"threads": ["B"]}, True),
        ({"q": "nothing"}, True),
        # What a link leads to, or a view marks, is there whatever the filters say.
        ({"cut": 5, "threads": [], "q": "nothing", "sel": "k"}, False),
        ({"cut": 5, "threads": [], "q": "nothing", "highlight": ["k"]}, False),
        # Others fade while some are marked, unless a search finds them.
        ({"highlight": ["x"]}, True),
        ({"highlight": ["x"], "q": "fast"}, False),
        ({"highlight": ["x"], "q": "fast", "threads": ["B"]}, True),
    ],
)
def test_the_timeline_fades_what_the_filters_leave_out(
    script: Script, on: dict[str, object], *, fades: bool
) -> None:
    assert rule(script, "faded", on) == fades


@pytest.mark.parametrize(
    ("on", "work", "timeline", "in_list", "links"),
    [
        ({}, {}, True, True, True),
        # The cut makes room on the timeline, and the other filters fade works there.
        ({"cut": 4}, {}, False, False, False),
        ({"threads": ["B"]}, {}, True, False, False),
        (chosen("lossy"), {}, True, False, False),
        # A search leaves the links of what it does not find.
        ({"q": "nothing"}, {}, True, False, True),
        # What a link leads to, or a view marks, is there whatever the filters say.
        ({"cut": 4, "threads": [], "q": "nothing", "sel": "k"}, {}, True, True, True),
        ({"cut": 4, "threads": [], "highlight": ["k"]}, {}, True, True, True),
        # But a work without a date has no place in time.
        ({}, {"date": ""}, False, True, True),
        ({"sel": "k"}, {"date": ""}, False, True, True),
    ],
)
def test_each_view_has_the_works_that_the_filters_leave_it(
    script: Script,
    on: dict[str, object],
    work: dict[str, object],
    *,
    timeline: bool,
    in_list: bool,
    links: bool,
) -> None:
    assert rule(script, "onTimeline", on, **work) == timeline
    assert rule(script, "inList", on, **work) == in_list
    assert rule(script, "linked", on, **work) == links


@pytest.mark.parametrize(
    ("on", "points"),
    [
        ({}, False),
        ({"sel": "k"}, False),
        ({"q": "fast"}, True),
        ({"q": "nothing"}, False),
        ({"highlight": ["k"], "q": "nothing"}, True),
        ({"highlight": ["x"]}, False),
    ],
)
def test_a_search_or_another_view_points_at_a_work(
    script: Script, on: dict[str, object], *, points: bool
) -> None:
    assert rule(script, "pointedOut", on) == points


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
    named: bool


class Tick(TypedDict):
    x: float
    text: str


class Timeline(TypedDict):
    width: int
    place: dict[str, Place]
    rows: dict[str, int]
    ticks: list[Tick]
    fold: float | None
    today: float | None


TODAY = 2026.96
NEW, OLD = 2026.8, 1990.0
REACH = 10  # px of a mark on either side of its place


def work(
    key: str, year: float, lane: str = "A", width: int = 90, rank: int = 1
) -> dict[str, object]:
    room = {"reach": REACH, "after": width}
    return {"key": key, "lane": lane, "t": year, "rank": rank, **room}


def many(number: int) -> list[dict[str, object]]:
    """Works spread over eleven years, three lanes and labels of 40 to 160 px."""
    return [
        work(f"w{i}", 2016 + i * 0.618 % 1 * 10.8, "ABC"[i % 3], 40 + i * 37 % 121, i)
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
    assert xs[-1] < (plot["today"] or 0) <= room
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
        assert place["x"] - REACH >= ends.get(row, 0)
        assert place["row"] < plot["rows"][lane_of[key]]
        assert place["end"] <= plot["width"]
        ends[row] = place["end"]


def test_a_crowded_lane_names_what_matters_most_and_stays_low(script: Script) -> None:
    plot = drawn(script, many(400), 776)
    assert max(plot["rows"].values()) <= 13  # the bare marks alone take 11
    named = [plot["place"][f"w{i}"]["named"] for i in range(400)]
    assert all(named[:12])  # by rank, whatever their date
    assert 40 < sum(named) < 200
    assert all(p["named"] for p in drawn(script, many(40), 776)["place"].values())


def test_a_month_with_too_many_works_still_names_the_first(script: Script) -> None:
    month = [work(f"w{i}", 2026.5, rank=i) for i in range(30)]
    plot = drawn(script, [work("old", 2025.0, rank=99), *month], 776)
    assert plot["rows"]["A"] == 30  # one under the other
    assert plot["place"]["w0"]["named"]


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
    plot = cast("Timeline", script("timeline", [work("a", 2025.4)], 2026.03, 776))
    last = plot["ticks"][-1]
    assert last["x"] < (plot["today"] or 0)
    assert last["text"] == ""


def test_a_survey_of_past_years_ends_at_its_newest_work(script: Script) -> None:
    works = [work(f"w{year}", year + 0.5) for year in range(2015, 2024)]
    plot = drawn(script, works, 776)
    assert plot["today"] is None
    assert [tick["text"] for tick in plot["ticks"][-2:]] == ["2023", "H2"]
    assert plot["place"]["w2023"]["end"] > 700
    assert drawn(script, [*works, work("new", NEW)], 776)["today"]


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
