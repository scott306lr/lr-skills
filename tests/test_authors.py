from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, TypedDict, cast

import pytest
from authors import label_propagation

from tests.support import Folder, record

if TYPE_CHECKING:
    from tests.support import Outside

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
# The file that holds what S2 said about the authors a, b, c, d and e, who have two
# papers each.
PROFILES = "c43fbb574a8fad4b438c3c33f6bf388fb0b192d7.json"
THREADS = {"p1": "A", "p2": "A", "p3": "B", "p4": "B"}


class Group(TypedDict):
    id: int
    members: list[str]
    extended: list[str]
    works: list[str]
    thread: str
    affiliations: list[str]
    other: dict[str, object]


class Person(TypedDict):
    group: int
    core: bool
    affiliations: list[str]
    merge: str | None
    split: str | None


class Groups(TypedDict):
    built: str
    groups: list[Group]
    people: dict[str, Person]
    ungrouped: list[str]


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
    folder.enter(*(paper(p, who) for p, who in MAPPED.items()), decision="keep")
    folder.enter(*(paper(p, who) for p, who in OTHERS.items()), decision="discard")
    _ = folder.run("notes")
    for pid, thread in THREADS.items():
        _ = folder.notes("set", folder.note(pid).stem, f"thread={thread}")
    return folder


def groups(folder: Folder) -> Groups:
    text = (folder.dir / "authors.json").read_text(encoding="utf-8")
    return cast("Groups", json.loads(text))


def key(folder: Folder, pid: str) -> str:
    return folder.note(pid).stem.removeprefix("@")


def test_groups_come_from_every_answer_s2_ever_gave(field: Folder) -> None:
    everything = {p: paper(p, who) for p, who in (MAPPED | OTHERS).items()}
    p1, p2, p3, *rest = everything.values()
    field.cache("search.json", {"data": [p1]})
    field.cache("references.json", {"data": [{"citedPaper": p2}, {"citedPaper": None}]})
    field.cache("citations.json", {"data": [{"citingPaper": p3}]})
    field.cache("batch.json", [*rest, None])
    _ = (field.dir / ".cache" / "half.json").write_bytes(b'{"data": "\xc3')
    done = field.run("authors", "--offline")
    assert "4 works" in done.out

    data = groups(field)
    (group,) = [g for g in data["groups"] if set(g["members"]) == {"a", "b"}]
    assert group["works"] == sorted([key(field, "p1"), key(field, "p2")])
    assert (group["thread"], group["other"]["count"]) == ("A", 1)
    assert group["extended"] == ["x1"]  # a one-paper author joins their co-authors
    assert data["people"]["x1"]["group"] == group["id"]
    assert data["people"]["c"]["core"]
    assert data["ungrouped"] == []


def test_a_name_that_may_hide_two_people_is_flagged(field: Folder) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    ada = {
        "authorId": "a",
        "name": "Augusta King",
        "paperCount": 900,
        "hIndex": 10,
        "affiliations": ["Analytical Engines"],
    }
    field.cache(PROFILES, [ada, None])
    done = field.run("authors", "--print")
    assert "Analytical Engines" in done.out
    people = groups(field)["people"]
    assert "900 papers at h-index 10" in (people["a"]["merge"] or "")
    assert "named 'Augusta King'" in (people["a"]["merge"] or "")
    # e wrote p4 and o5 with c, and o3 and o4 with y, who share no one but e
    assert "split into 2 co-author sets" in (people["e"]["merge"] or "")
    assert "same name as S2 id c" in (people["e"]["split"] or "")
    assert people["b"]["merge"] is None


def test_s2_is_asked_for_the_authors_the_cache_does_not_have(
    field: Folder, outside: Outside
) -> None:
    field.cache("others.json", [paper(p, who) for p, who in OTHERS.items()])
    outside.papers = {p: paper(p, who) for p, who in MAPPED.items()}
    outside.authors["a"] = {"authorId": "a", "affiliations": ["Analytical Engines"]}
    _ = field.run("authors")
    assert len(outside.asked) == 2  # the papers on the map, then the authors
    assert groups(field)["people"]["a"]["affiliations"] == ["Analytical Engines"]
    assert groups(field)["built"] == "2027-01-15"


def test_a_refusal_of_s2_leaves_the_groups_as_they_were(
    field: Folder, outside: Outside
) -> None:
    _ = field.run("authors", "--offline")
    before = field.files()
    outside.env["S2_API_KEY"] = "short"
    done = field.run("authors", code=1)
    assert "stopped: key from $S2_API_KEY" in done.err
    assert field.files() == before


def test_only_the_mapped_papers_can_be_the_evidence(field: Folder) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    _ = field.run("authors", "--offline", "--evidence", "mapped")
    # e has one paper on the map, so is no core author; d never was
    assert not groups(field)["people"]["e"]["core"]


def test_without_a_note_on_a_thread_there_are_no_groups(folder: Folder) -> None:
    done = folder.run("authors", "--offline", code=1)
    assert "no mapped works" in done.err


def test_the_file_holds_all_that_atlas_shows(folder: Folder) -> None:
    unresolved = [{"authorId": None, "name": name} for name in ("Zoë  Q", "Zoë Q")]
    ada, alan, solo = ({"authorId": i, "name": NAMES[i]} for i in ("a", "b", "x1"))
    on_map = {
        "p1": {**paper("p1", ""), "authors": [ada, *unresolved]},
        "p2": {**paper("p2", ""), "authors": [alan, ada]},
        "p3": {**paper("p3", ""), "authors": [solo]},
    }
    few = {**paper("o1", "a z"), "citationCount": 1, "year": None}
    folder.enter(*on_map.values(), decision="keep", thread="A")
    folder.enter(few, paper("o2", "b a"))
    _ = folder.run("notes")
    folder.cache("papers.json", [few, paper("o2", "b a"), *on_map.values()])
    ada_now = {
        "authorId": "a",
        "name": "Ada Lovelace",
        "paperCount": 90,
        "hIndex": 30,
        "affiliations": ["", "MIT"],
        "url": "https://ada",
    }
    folder.cache("6c1f0243dc322ec0ecb7eb5eae1fd82c67a1336c.json", [ada_now])
    done = folder.run("authors")
    one, two, three = (key(folder, pid) for pid in on_map)
    site = "https://www.semanticscholar.org/author/"
    unknown: dict[str, object] = {
        "affiliations": [],
        "hIndex": None,
        "paperCount": None,
    }
    unflagged = {"merge": None, "split": None}
    shown = {"title": "O2paper about something else entirely", "year": 2025}
    other = {"title": "O1paper about something else entirely", "year": None}
    written = groups(folder)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", written["built"])
    assert written == {
        "built": written["built"],
        "groups": [
            {
                "id": 0,
                "label": "Ada Lovelace · MIT",
                "members": ["a", "b"],
                "extended": ["name:zoq"],
                "works": [one, two],
                "threads": {"A": 2},
                "thread": "A",
                "affiliations": ["MIT"],
                "other": {
                    "count": 2,
                    "decisions": {"untriaged": 2},
                    "top": [
                        {**shown, "decision": None, "cites": 10},
                        {**other, "decision": None, "cites": 1},
                    ],
                },
            }
        ],
        "people": {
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
                **unflagged,
            },
            "b": {
                "name": "Alan Turing",
                "works": [two],
                "papers": 2,
                "group": 0,
                "core": True,
                **unknown,
                "url": f"{site}b",
                **unflagged,
            },
            "name:zoq": {
                "name": "Zoë  Q",
                "works": [one],
                "papers": 1,
                "group": 0,
                "core": False,
                **unknown,
                "url": "",
                **unflagged,
            },
            "x1": {
                "name": "Solo Author",
                "works": [three],
                "papers": 1,
                "group": None,
                "core": False,
                **unknown,
                "url": f"{site}x1",
                **unflagged,
            },
        },
        "team": {one: ["a", "name:zoq"], two: ["b", "a"], three: ["x1"]},
        "ungrouped": [three],
        "evidence": {"scope": "store", "papers": 5},
    }
    assert (
        "3 works, 4 authors, 1 groups from 5 evidence papers, 1 works with" in done.out
    )


def test_the_groups_can_be_printed(field: Folder) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    out = field.run("authors", "--offline", "--print").out
    assert "; no affiliations (offline)" in out
    hopper = "Grace Hopper: Grace Hopper⚠, Grace  Hopper⚠, Edsger Dijkstra"
    assert f"  [ 0]  2 works +  4 other  B  {hopper}\n" in out
    assert "  ⚠ Grace Hopper: 4 survey papers split into 2 co-author sets of 2/2" in out
    assert "  ⇄ Grace Hopper: same name as S2 id e (group 0)" in out


@pytest.mark.parametrize(
    ("papers", "h_index", "flagged"),
    [(300, 24, True), (299, 1, False), (300, 25, False), (300, None, True)],
)
def test_a_profile_of_many_papers_for_its_h_index_is_flagged(
    field: Folder, papers: int, h_index: int | None, *, flagged: bool
) -> None:
    field.cache("all.json", [paper(p, w) for p, w in (MAPPED | OTHERS).items()])
    field.cache(PROFILES, [{"authorId": "a", "paperCount": papers, "hIndex": h_index}])
    _ = field.run("authors")
    assert bool(groups(field)["people"]["a"]["merge"]) == flagged
