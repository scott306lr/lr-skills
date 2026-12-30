"""The tables, against values worked out by hand.

Of 100 papers to read two are included, so 95% of them is both. The interval of a median
of three values reaches from the lowest to the highest: a value is drawn at least twice
of three times, and so is the median, in 7 of 27 cases.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from evals.report import Results, Screened, compare, report

if TYPE_CHECKING:
    from evals.simulation import Run

    Found = tuple[list[int], list[int]]

# When both included papers were found, from two starts.
#                               read to 95%   recall@10   recall@20   ATD
OLD: dict[str, Found] = {
    "none": ([20, 60], [20, 60]),  # 60           0           50        40
    "some": ([5, 50], [5, 50]),  #   50          50           50        27.5
    "half": ([15, 30], [15, 30]),  # 30           0           50        22.5
}
NEW: dict[str, Found] = {
    "none": ([5, 20], [5, 60]),  #   40          50           75        22.5
    "some": ([20, 70], [20, 70]),  # 70           0           50        45
    "half": ([5, 8], [5, 8]),  #      8         100          100         6.5
}
LINKED = {"none": 0.0, "some": 0.49, "half": 0.5}


def results(version: str, found_at: dict[str, Found]) -> Results:
    def runs(found: Found) -> list[Run]:
        return [{"unread": 100, "found_at": at} for at in found]

    reviews: list[Screened] = [
        {
            "name": name,
            "domain": "Physical Sciences" if name == "half" else "Health Sciences",
            "field": "Computer Science" if name == "half" else "Medicine",
            "papers": 106,
            "included": 5,
            "linked": linked,
            "digest": name,
            "runs": {"program": runs(found_at[name])},
        }
        for name, linked in LINKED.items()
    ]
    return {
        "program": version,
        "data": "made up",
        "protocol": {"starts": 2},
        "reviews": reviews,
    }


def tables(text: str) -> list[dict[str, list[str]]]:
    """The cells of every table, by the first one of their row. Without the heads."""
    return [
        {first: cells for first, *cells in map(_cells, part.splitlines()[2:])}
        for part in text.split("\n\n")
        if part.startswith("|")
    ]


def _cells(row: str) -> list[str]:
    return row.strip("| ").split(" | ")


def test_compare_says_what_the_new_one_changed() -> None:
    first, read, _ = tables(compare(results("old", OLD), results("new", NEW)))
    assert first == {
        "read to 95%": [
            "3",
            "50.0 [30.0, 60.0]",
            "40.0 [8.0, 70.0]",
            "-20.0 [-22.0, 20.0] 2:1",
        ],
        "WSS@95": [
            "3",
            "45.0 [35.0, 65.0]",
            "55.0 [25.0, 87.0]",
            "20.0 [-20.0, 22.0] 2:1",
        ],
        "recall@10": [
            "3",
            "0.0 [0.0, 50.0]",
            "50.0 [0.0, 100.0]",
            "50.0 [-50.0, 100.0] 2:1",
        ],
        "recall@20": [
            "3",
            "50.0 [50.0, 50.0]",
            "75.0 [50.0, 100.0]",
            "25.0 [0.0, 50.0] 2:0",
        ],
        "ATD": [
            "3",
            "27.5 [22.5, 40.0]",
            "22.5 [6.5, 45.0]",
            "-16.0 [-17.5, 17.5] 2:1",
        ],
    }
    assert read == {
        "all reviews": first["read to 95%"],
        "no included paper linked to another": ["1", "60.0", "40.0", "-20.0 1:0"],
        "less than half of them linked": ["1", "50.0", "70.0", "20.0 0:1"],
        "half or more linked": ["1", "30.0", "8.0", "-22.0 1:0"],
        "Health Sciences": [
            "2",
            "55.0 [50.0, 60.0]",
            "55.0 [40.0, 70.0]",
            "0.0 [-20.0, 20.0] 1:1",
        ],
        "Physical Sciences": ["1", "30.0", "8.0", "-22.0 1:0"],
        "field Computer Science": ["1", "30.0", "8.0", "-22.0 1:0"],
    }


def test_compare_calls_the_way_back_worse() -> None:
    first, _, atd = tables(compare(results("new", NEW), results("old", OLD)))
    assert {name: row[-1] for name, row in first.items()} == {
        "read to 95%": "20.0 [-20.0, 22.0] 1:2",
        "WSS@95": "-20.0 [-22.0, 20.0] 1:2",
        "recall@10": "-50.0 [-100.0, 50.0] 1:2",
        "recall@20": "-25.0 [-50.0, 0.0] 0:2",
        "ATD": "16.0 [-17.5, 17.5] 1:2",
    }
    assert atd["half or more linked"] == ["1", "6.5", "22.5", "16.0 0:1"]


def test_only_like_is_compared_with_like() -> None:
    one = results("old", OLD)
    with pytest.raises(ValueError, match="not the same data"):
        _ = compare(one, {**one, "data": "made up again"})
    with pytest.raises(ValueError, match="not the same protocol"):
        _ = compare(one, {**one, "protocol": {"starts": 3}})
    [first, *others] = one["reviews"]
    changed: Screened = {**first, "digest": "another"}
    for reviews in (others, [changed, *others]):
        with pytest.raises(ValueError, match="not the same papers and labels"):
            _ = compare(one, {**one, "reviews": reviews})


def test_report_gives_the_medians_and_what_is_found_by_who_stops_early() -> None:
    text = report(results("new", NEW))
    assert "3 review(s) of 318 papers, 15 of them included. starts 2" in text
    medians, stops = tables(text)
    assert medians["all reviews"] == [
        "3",
        "40.0 [8.0, 70.0]",
        "55.0 [25.0, 87.0]",
        "50.0 [0.0, 100.0]",
        "75.0 [50.0, 100.0]",
        "22.5 [6.5, 45.0]",
    ]
    half = ["1", "8.0", "87.0", "100.0", "100.0", "6.5"]
    assert medians["half or more linked"] == half
    # The second run on "none" stops after 55, with one of two found.
    fifty = ["62.5 [58.0, 100.0]", "100.0 [75.0, 100.0]", "80.0", "75.0"]
    assert stops["50 in a row"] == fifty
    assert stops["100 in a row"][0] == "100.0 [100.0, 100.0]"
