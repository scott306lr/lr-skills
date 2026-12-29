"""What the page of the atlas works out for itself, run by node: the modules that need
no browser. How the page then looks is for a person to see."""

from __future__ import annotations

import json
import shutil
from typing import Protocol, cast

import pytest

from tests.support import SKILL

ASSETS = SKILL / "assets" / "atlas"


class Script(Protocol):
    def __call__(self, function: str, *args: object) -> object: ...


@pytest.fixture
def script(pytester: pytest.Pytester) -> Script:
    """Calls a JavaScript function with these arguments."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node, to run JavaScript")
    names = ("text.js",)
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
