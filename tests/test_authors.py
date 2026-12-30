from __future__ import annotations

from typing import TYPE_CHECKING, cast
from urllib.error import URLError

import pytest
from paper_survey.authors import label_propagation

from tests.support import Folder, record

if TYPE_CHECKING:
    from tests.support import Outside, Page

NAMES = {
    "a": "Ada Lovelace",
    "b": "Alan Turing",
    "c": "Grace Hopper",
    "d": "Edsger Dijkstra",
    "e": "Grace  Hopper",
    "x1": "Solo Author",
    "y": "Why Not",
    "z": "Zed Zero",
}
# Who wrote the four papers with a note, and the five without.
MAPPED = {"p1": "a b x1", "p2": "a b", "p3": "c d", "p4": "c e"}
OTHERS = {"o1": "c d", "o2": "a z", "o3": "e y", "o4": "e y", "o5": "c e"}
THREADS = {"p1": "A", "p2": "A", "p3": "B", "p4": "B"}


def test_label_propagation_splits_weak_ties_the_same_way_every_time() -> None:
    ties = {
        "a": {"b": 1.0, "c": 1.0},
        "b": {"a": 1.0, "c": 1.0},
        "c": {"a": 1.0, "b": 1.0, "d": 0.05},
        "d": {"c": 0.05, "e": 1.0, "f": 1.0},
        "e": {"d": 1.0, "f": 1.0},
        "f": {"d": 1.0, "e": 1.0},
    }
    label = label_propagation(sorted(ties), ties)
    assert label == label_propagation(sorted(ties, reverse=True), ties)
    assert len({label[x] for x in "abc"}) == len({label[x] for x in "def"}) == 1
    assert label["a"] != label["d"]


def paper(pid: str, authors: str) -> dict[str, object]:
    people = [{"authorId": a, "name": NAMES[a]} for a in authors.split()]
    title = f"{pid.title()}paper about something else entirely"
    return {**record(pid, title), "authors": people}


@pytest.fixture
def field(folder: Folder) -> Folder:
    """A survey of nine papers, of which the notes put four on the map."""
    folder.enter(*(paper(p, who) for p, who in MAPPED.items()), grade=4)
    folder.enter(*(paper(p, who) for p, who in OTHERS.items()), grade=1)
    _ = folder.run("note")
    for pid, thread in THREADS.items():
        _ = folder.edit(folder.note(pid).stem, f"thread={thread}")
    return folder


def atlas(folder: Folder) -> Page:
    _ = folder.run("atlas")
    return folder.page()


def key(folder: Folder, pid: str) -> str:
    return folder.note(pid).stem.removeprefix("@")


# -- groups ------------------------------------------------------------------------
def test_groups_come_from_every_answer_s2_ever_gave(field: Folder) -> None:
    everything = {p: paper(p, who) for p, who in (MAPPED | OTHERS).items()}
    p1, p2, p3, *rest = everything.values()
    field.cache("search.json", {"data": [p1]})
    field.cache("references.json", {"data": [{"citedPaper": p2}, {"citedPaper": None}]})
    field.cache("citations.json", {"data": [{"citingPaper": p3}]})
    field.cache("batch.json", [*rest, None])
    _ = (field.dir / ".cache" / "half.json").write_bytes(b'{"data": "\xc3')
    data = atlas(field)
    (group,) = [g for g in data["groups"] if set(g["members"]) == {"a", "b"}]
    assert group["works"] == sorted([key(field, "p1"), key(field, "p2")])
    assert group["other"]["count"] == 1
    assert group["extended"] == ["x1"]  # a one-paper author joins their co-authors
    assert data["people"]["x1"]["group"] == group["id"]
    assert data["people"]["c"]["core"]
    assert set(data["people"]["x1"]) == {"name", "works", "group"}  # wrote one paper


@pytest.mark.parametrize("files", [("a", "b"), ("b", "a")])
def test_the_authors_are_those_of_the_record_that_a_work_goes_by(
    field: Folder, files: tuple[str, str]
) -> None:
    copy = {**paper("p1", "y z"), "paperId": "p9"}
    field.enter(copy)
    _ = field.run("merge", "p1", "p9")
    for name, found in zip(files, (copy, paper("p1", "a b")), strict=True):
        field.cache(f"{name}.json", [found])
    (work,) = [w for w in atlas(field)["papers"] if w["key"] == key(field, "p1")]
    assert work["people"] == ["a", "b"]


def test_another_record_tells_the_authors_only_when_s2_does_not(
    field: Folder, outside: Outside
) -> None:
    field.enter({**paper("p1", "y z"), "paperId": "p9"})
    _ = field.run("merge", "p1", "p9")
    field.cache("a.json", [{**paper("p1", "y z"), "paperId": "p9"}])
    outside.papers["p1"] = paper("p1", "a b")

    def people() -> object:
        papers = {w["key"]: w for w in atlas(field)["papers"]}
        return papers[key(field, "p1")]["people"]

    address = "api.semanticscholar.org/graph/v1/paper/batch"
    outside.fails(address, lambda: URLError("down"))
    assert people() == ["y", "z"]
    outside.recovers()
    assert people() == ["a", "b"]


def test_the_other_papers_of_a_group_come_by_importance(field: Folder) -> None:
    # The world cites o6 most. o7 has a lower grade than o1, and no tie to the survey.
    famous, near = paper("o6", "c d"), paper("o7", "c d")
    field.enter({**famous, "citationCount": 9_000}, grade=1)
    field.enter(near, grade=2)
    field.cite(("o1", "p1"))
    everything = [paper(p, who) for p, who in (MAPPED | OTHERS).items()]
    field.cache("all.json", [*everything, famous, near])
    groups = atlas(field)["groups"]
    (group,) = [g for g in groups if key(field, "p3") in g["works"]]
    top = cast("list[dict[str, str]]", group["other"]["top"])
    assert [other["title"][:2] for other in top][:2] == ["O7", "O1"]


def test_a_name_that_may_hide_two_people_is_flagged(field: Folder) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    ada = {
        "authorId": "a",
        "name": "Augusta King",
        "paperCount": 900,
        "hIndex": 10,
        "affiliations": ["Analytical Engines"],
    }
    field.cache("profiles.json", [ada, None])
    out = field.run("atlas").out
    people = field.page()["people"]
    assert "900 papers at h-index 10" in people["a"]["merge"]
    assert "named 'Augusta King'" in people["a"]["merge"]
    # e wrote p4 and o5 with c, and o3 and o4 with y, who share no one but e
    assert "split into 2 co-author sets" in people["e"]["merge"]
    assert "same name as S2 id c" in people["e"]["split"]
    assert "merge" not in people["b"]
    # The human is told who to check.
    assert "\n  ⚠ Grace  Hopper: 4 papers found, split into 2 co-author" in out
    assert "\n  ⇄ Grace  Hopper: same name as S2 id c (group 0)" in out


def test_only_the_first_of_many_people_to_check_are_listed(folder: Folder) -> None:
    pairs = [f"{first} Twin" for first in "ABCDEFGHIJ"]
    twins = [
        [{"authorId": f"{name[0]}{i}", "name": name} for i in (1, 2)] for name in pairs
    ]
    papers = [
        {**record(f"{who[0]['authorId']}{n}", f"Paper {n} of {i}"), "authors": who}
        for n in (1, 2)
        for i, who in enumerate(twins)
    ]
    folder.enter(*papers[:-1], grade=3, thread="A")
    folder.enter(papers[-1], grade=5, thread="A")
    folder.cache("papers.json", papers)
    # Another doubt, on someone who wrote only what matters less.
    folder.cache("a.json", [{"authorId": "A1", "paperCount": 900, "hIndex": 10}])
    out = folder.run("atlas").out
    listed = [line for line in out.splitlines() if line.startswith(("  ⇄ ", "  ⚠ "))]
    assert len(listed) == 8
    assert "J Twin" in listed[0]  # who wrote the paper that matters most
    assert any("900 papers at h-index 10" in line for line in listed)
    assert "  … and 13 more, whom the page marks too" in out


def test_s2_is_asked_for_the_authors_the_cache_does_not_have(
    field: Folder, outside: Outside
) -> None:
    field.cache("others.json", [paper(p, who) for p, who in OTHERS.items()])
    # An older answer, for one author. It is the first that a build comes across.
    field.cache("0.json", [{"authorId": "b", "affiliations": ["Bletchley"]}])
    outside.papers = {p: paper(p, who) for p, who in MAPPED.items()}
    outside.authors = {
        "a": {"authorId": "a", "affiliations": ["Analytical Engines"]},
        "b": {"authorId": "b", "affiliations": ["Manchester"]},
    }
    page = atlas(field)
    people = page["people"]
    assert len(outside.asked) == 2  # the papers on the map, then the authors
    assert people["a"]["affiliations"] == ["Analytical Engines"]
    assert people["b"]["affiliations"] == ["Manchester"]
    assert atlas(field) == page
    assert len(outside.asked) == 2


@pytest.mark.parametrize("known", [True, False])
def test_without_an_answer_of_s2_the_groups_are_what_the_cache_says(
    field: Folder, outside: Outside, *, known: bool
) -> None:
    if known:
        field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
        field.cache("some.json", [{"authorId": "a", "affiliations": ["Bletchley"]}])
    for path in ("paper/batch", "author/batch"):
        address = f"api.semanticscholar.org/graph/v1/{path}"
        outside.fails(address, lambda: URLError("down"))
    done = field.run("atlas")
    assert "warning: the research groups lack what S2 did not answer (" in done.err
    assert "build again later" in done.err
    assert sum(outside.waits) < 10  # nobody waits minutes for a map
    assert len(outside.asked) == 2  # and once S2 is silent it is left alone
    page = field.page()
    assert len(page["papers"]) == 4
    assert len(page["groups"]) == (2 if known else 0)
    if known:
        assert page["people"]["a"]["affiliations"] == ["Bletchley"]


def test_a_key_that_cannot_be_right_does_not_stop_the_map(
    field: Folder, outside: Outside
) -> None:
    outside.env["S2_API_KEY"] = "short"
    assert "key from $S2_API_KEY has length 5" in field.run("atlas").err
    assert outside.asked == []


def test_a_group_and_its_people_are_described(folder: Folder) -> None:
    unresolved = [{"authorId": None, "name": name} for name in ("Zoë  Q", "Zoë Q")]
    ada, alan, solo = ({"authorId": i, "name": NAMES[i]} for i in ("a", "b", "x1"))
    on_map = {
        "p1": {**paper("p1", ""), "authors": [ada, *unresolved]},
        "p2": {**paper("p2", ""), "authors": [alan, ada]},
        "p3": {**paper("p3", ""), "authors": [solo]},
    }
    few = {**paper("o1", "a z"), "citationCount": 1, "year": None}
    folder.enter(*on_map.values(), grade=4, thread="A")
    folder.enter(few, paper("o2", "b a"))
    _ = folder.run("note")
    folder.cache("papers.json", [few, paper("o2", "b a"), *on_map.values()])
    ada_now = {
        "authorId": "a",
        "name": "Ada Lovelace",
        "paperCount": 90,
        "hIndex": 30,
        "affiliations": ["", "MIT"],
        "url": "https://ada",
    }
    folder.cache("profiles.json", [ada_now])
    page = atlas(folder)
    one, two, three = (key(folder, pid) for pid in on_map)
    shown = {"title": "O2paper about something else entirely", "date": "2025"}
    other = {"title": "O1paper about something else entirely", "date": ""}
    assert page["groups"] == [
        {
            "id": 0,
            "label": "Ada Lovelace · MIT",
            "members": ["a", "b"],
            "extended": ["name:zoq"],
            "works": [one, two],
            "affiliations": ["MIT"],
            "other": {
                "count": 2,
                "grades": {"not graded": 2},
                "top": [
                    {**shown, "grade": None, "cites": 10},
                    {**other, "grade": None, "cites": 1},
                ],
            },
        }
    ]
    assert page["people"] == {
        "a": {
            "name": "Ada Lovelace",
            "works": [one, two],
            "papers": 4,
            "group": 0,
            "core": True,
            "affiliations": ["MIT"],
            "hIndex": 30,
            "paperCount": 90,
            "url": "https://ada",
        },
        "b": {
            "name": "Alan Turing",
            "works": [two],
            "papers": 2,
            "group": 0,
            "core": True,
            "url": "https://www.semanticscholar.org/author/b",
        },
        "name:zoq": {"name": "Zoë  Q", "works": [one], "group": 0},
        "x1": {"name": "Solo Author", "works": [three]},
    }
    team = {work["key"]: work["people"] for work in page["papers"]}
    assert team == {one: ["a", "name:zoq"], two: ["b", "a"], three: ["x1"]}


@pytest.mark.parametrize(
    ("papers", "h_index", "flagged"),
    [(300, 24, True), (299, 1, False), (300, 25, False), (300, None, True)],
)
def test_a_profile_of_many_papers_for_its_h_index_is_flagged(
    field: Folder, papers: int, h_index: int | None, *, flagged: bool
) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    profile = {"authorId": "a", "paperCount": papers, "hIndex": h_index}
    field.cache("profiles.json", [profile])
    assert ("merge" in atlas(field)["people"]["a"]) == flagged
