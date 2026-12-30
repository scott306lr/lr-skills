"""Reading SYNERGY+, from a site that has two small reviews."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from evals.support import Site
from evals.synergy import Listed, Synergy

if TYPE_CHECKING:
    from pathlib import Path


def test_the_benchmark_is_the_open_records_with_an_abstract(tmp_path: Path) -> None:
    [review] = Synergy(tmp_path, Site().get).reviews("open")
    assert (review.name, review.domain) == ("Clark_2021", "Social Sciences")
    assert [p.title for p in review.corpus.papers] == [f"Work {n}" for n in range(1, 5)]
    assert review.corpus.papers[0].abstract == " ".join(["w1", "w0"] * 10)
    assert {pid[-1] for pid in review.included} == {"1", "2", "3"}
    assert [(a[-1], b[-1]) for a, b in review.corpus.citations] == [("1", "2")]


def test_all_records_can_be_had_too(tmp_path: Path) -> None:
    [review] = Synergy(tmp_path, Site().get).reviews("all")
    assert len(review.corpus.papers) == 6
    assert [(a[-1], b[-1]) for a, b in review.corpus.citations] == [
        ("1", "2"),
        ("1", "5"),
    ]


def test_the_list_of_the_experts_has_every_paper_they_included(tmp_path: Path) -> None:
    site = Site()
    experts = Synergy(tmp_path, site.get).experts("Clark_2021")
    assert len(site.asked) == 4  # the listing, and three files of this review
    review = Listed("What Clark_2021 found", "10.1000/Clark_2021", 2021)
    assert experts.review == review
    assert experts.included == (
        # The most cited first.
        Listed("Work 6", "10.1000/W6", 2020),  # hardly an abstract
        Listed("Work 5", "10.1000/W5", 2020),  # not open access
        Listed("Work 3", "", 2020),
        Listed("Work 2", "10.1000/W2", 2020),
        Listed("Work 1", "10.1000/W1", 2020),
    )


def test_the_test_split_is_not_even_fetched(tmp_path: Path) -> None:
    site = Site()
    data = Synergy(tmp_path, site.get)
    for only in ((), ("Clark_2021", "Moran_2020")):
        assert [r.name for r in data.reviews("open", only)] == ["Clark_2021"]
    assert len(data.reviews("all")) == 1
    assert len(site.asked) == 4  # the listing, and three files of one review


def test_a_damaged_file_is_refused(tmp_path: Path) -> None:
    site = Site()
    site.files["access/datafile/1"] += b"x"
    with pytest.raises(ValueError, match=r"labels.csv \(1\) came damaged"):
        _ = Synergy(tmp_path, site.get).reviews("open")
    assert not list(tmp_path.rglob("Clark_2021*"))


def test_a_folder_name_that_is_a_path_is_passed_over(tmp_path: Path) -> None:
    site = Site()
    site.add("plus/..", "labels.csv", b"")
    assert len(Synergy(tmp_path, site.get).reviews("open")) == 1
