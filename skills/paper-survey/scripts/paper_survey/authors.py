"""Find the research groups behind the mapped works: co-author communities.

Works: the notes on a thread lane, the same set the atlas maps and shows.
Evidence: the papers whose co-authorship forms the groups, which is every paper of
the survey, so a lab with one mapped work is still a lab if the survey holds its other
papers. S2 is asked for the author ids of mapped works, where its cached answers lack
them, and for the affiliations, h-index and paper count of core authors.

Groups: label propagation over the co-author graph of the *core* authors
(authors of a mapped work with >= 2 evidence papers). Each evidence paper
adds 1/(n-1) to every pair of its n authors, so one 30-author paper does not
glue unrelated labs together. Nodes update in sorted id order and ties keep
the current label, so a rebuild gives the same groups. A one-paper author
joins the group most of their work's core authors are in; a mapped work with
no core author stays ungrouped.

Identity flags, hints for a human and never applied. S2 sometimes files two
people under one id (merge) or one person under two ids (split):
  merge  the author's survey papers fall into co-author sets that share no
         one but them; the S2 profile is far larger than its h-index
         suggests; or the profile's name differs from the byline's surname
  split  another author id on the map carries the same name
"""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, TypeVar, cast

from paper_survey.notes import mapped_notes
from paper_survey.s2 import S2, S2Author, S2Error, S2Paper, S2Profile, cached_records

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from paper_survey.folder import Survey

MAX_ROUNDS = 50
# An author of this many evidence papers helps form groups.
CORE_PAPERS = 2
# A profile with this many papers per h-index point (and at least MERGE_MIN_PAPERS
# papers) is more likely several people than one very prolific one.
MERGE_RATIO, MERGE_MIN_PAPERS = 12, 300
_TIE = 1e-12
_UNRESOLVED = "name:"  # how the id of an author starts whom S2 has no id for


# -- what the page shows ---------------------------------------------------------
class OtherPaper(TypedDict):
    title: str
    year: int | None
    grade: int | None
    cites: int


class OtherPapers(TypedDict):
    """A group's evidence papers that are not on the map."""

    count: int
    grades: dict[str, int]  # how many there are of each, in words
    top: list[OtherPaper]


class Group(TypedDict):
    id: int
    label: str
    members: list[str]  # core authors
    extended: list[str]  # one-paper co-authors
    works: list[str]  # note keys
    threads: dict[str, int]
    thread: str | None
    affiliations: list[str]
    other: OtherPapers


class Person(TypedDict, total=False):
    """An author on the map. What is not known is left out, and so is all but the first
    three of someone with one paper, who helps form no group."""

    name: str
    works: list[str]
    group: int
    papers: int
    core: bool
    affiliations: list[str]
    hIndex: int
    paperCount: int
    url: str
    merge: str
    split: str


class Groups(TypedDict):
    groups: list[Group]
    people: dict[str, Person]
    team: dict[str, list[str]]  # note key -> its authors


# -- finding groups --------------------------------------------------------------
Weights = dict[str, dict[str, float]]


def label_propagation(nodes: Collection[str], weights: Weights) -> dict[str, str]:
    """Weighted asynchronous label propagation, deterministic: sorted update
    order, and a node keeps its label unless another label strictly wins."""
    label = {n: n for n in nodes}
    for _ in range(MAX_ROUNDS):
        changed = False
        for n in sorted(nodes):
            score: dict[str, float] = defaultdict(float)
            for m, x in weights.get(n, {}).items():
                score[label[m]] += x
            best = max(score.values(), default=0) - _TIE
            if score and score.get(label[n], -1) < best:
                label[n] = min(name for name, total in score.items() if total >= best)
                changed = True
        if not changed:
            break
    return label


def _coauthor_sets(person: str, papers: Sequence[Collection[str]]) -> list[int]:
    """The sizes of the sets a person's papers fall into when papers are linked by a
    shared co-author other than them. More than one suggests two people under one
    id."""
    sets: list[tuple[int, set[str]]] = []
    for paper in papers:
        others = set(paper) - {person}
        linked = [s for s in sets if s[1] & others]
        sets = [s for s in sets if not s[1] & others]
        size = 1 + sum(n for n, _ in linked)
        sets.append((size, others.union(*(who for _, who in linked))))
    return sorted((n for n, _ in sets), reverse=True)


def _letters(name: str) -> list[str]:
    return [m.group() for m in re.finditer(r"[a-z]+", name.lower())]


@dataclass(frozen=True)
class CoAuthors:
    """Who wrote what: the input of the grouping. People are person ids."""

    team: Mapping[str, list[str]]  # note key -> authors, for the mapped works
    evidence: Mapping[str, list[str]]  # paper id -> authors; includes the mapped works
    names: Mapping[str, str]

    def core(self) -> list[str]:
        """The authors on the map with enough evidence papers to form groups."""
        count = Counter(a for people in self.evidence.values() for a in people)
        on_map = {a for people in self.team.values() for a in people}
        return sorted(a for a in on_map if count[a] >= CORE_PAPERS)

    def labels(self) -> dict[str, str]:
        """A label for each core author, the same within a group."""
        core = self.core()
        in_core = set(core)
        weights: Weights = defaultdict(lambda: defaultdict(float))
        for people in self.evidence.values():
            for a, b in itertools.combinations([a for a in people if a in in_core], 2):
                weights[a][b] += 1 / (len(people) - 1)
                weights[b][a] += 1 / (len(people) - 1)
        return label_propagation(core, weights)


def build(
    who: CoAuthors,
    profiles: Mapping[str, S2Profile],
    thread_of: Mapping[str, str],
    unmapped: Mapping[str, OtherPaper],
) -> tuple[list[Group], dict[str, Person]]:
    """Groups and people for the mapped works. `profiles` may lack anyone;
    `thread_of` is by note key; `unmapped` are the evidence papers off the map."""
    papers_of: dict[str, list[str]] = defaultdict(list)
    for pid, people in who.evidence.items():
        for a in people:
            papers_of[a].append(pid)
    works_of: dict[str, list[str]] = defaultdict(list)
    for key in sorted(who.team):
        for a in who.team[key]:
            works_of[a].append(key)

    label = who.labels()
    members: dict[str, list[str]] = defaultdict(list)
    for a, name in label.items():
        members[name].append(a)
    works = {
        g: sorted({k for a in ms for k in works_of[a]}) for g, ms in members.items()
    }
    papers = {
        g: sorted({p for a in ms for p in papers_of[a]}) for g, ms in members.items()
    }
    order = sorted(
        members, key=lambda g: (-len(works[g]), -len(papers[g]), -len(members[g]), g)
    )
    group_of = {a: order.index(name) for a, name in label.items()}
    for people in who.team.values():  # one-paper authors follow their work's core
        votes = Counter(group_of[a] for a in people if a in label)
        for a in people:
            if votes and a not in group_of:
                group_of[a] = min(votes, key=lambda g: (-votes[g], g))

    def affiliations(a: str) -> list[str]:
        profile = profiles.get(a)
        return [
            x for x in (profile.get("affiliations") if profile else None) or [] if x
        ]

    def rank(a: str) -> tuple[int, int, int, str]:
        """Who names the group: most mapped works, then papers, then h-index."""
        profile = profiles.get(a)
        h = (profile.get("hIndex") if profile else None) or 0
        return (-len(works_of[a]), -len(papers_of[a]), -h, who.names.get(a, a))

    groups: list[Group] = []
    for i, g in enumerate(order):
        first, *_ = ranked = sorted(members[g], key=rank)
        places = Counter(x for a in ranked for x in affiliations(a))
        threads = Counter(thread_of[k] for k in works[g])
        other = [unmapped[p] for p in papers[g] if p in unmapped]
        other.sort(key=lambda p: -p["cites"])
        grades = Counter(p["grade"] or 0 for p in other)
        groups.append(
            {
                "id": i,
                "label": " · ".join(
                    [who.names.get(first, first), *affiliations(first)[:1]]
                ),
                "members": ranked,
                "extended": sorted(
                    a for a, at in group_of.items() if at == i and a not in label
                ),
                "works": works[g],
                "threads": dict(threads.most_common()),
                "thread": next((t for t, _ in threads.most_common(1)), None),
                "affiliations": [x for x, _ in places.most_common(3)],
                "other": {
                    "count": len(other),
                    "grades": {
                        f"grade {grade}" if grade else "not graded": n
                        for grade, n in sorted(grades.items(), reverse=True)
                    },
                    "top": other[:5],
                },
            }
        )

    same_name: dict[str, list[str]] = defaultdict(list)
    for a in sorted(works_of):
        same_name[" ".join(_letters(who.names.get(a, a)))].append(a)
    twins = {
        a: [b for b in same if b != a] for same in same_name.values() for a in same
    }

    out: dict[str, Person] = {}
    for a in sorted(works_of):
        name = who.names.get(a, a)
        profile = profiles.get(a)
        flags: list[str] = []
        if a in label:
            sets = _coauthor_sets(a, [who.evidence[p] for p in papers_of[a]])
            if len(sets) > 1 and min(sets) >= CORE_PAPERS:
                sizes = "/".join(map(str, sets))
                flag = (
                    f"{len(papers_of[a])} survey papers split into {len(sets)} "
                    f"co-author sets of {sizes} that share no one else"
                )
                flags.append(flag)
        if profile:
            count, h = profile.get("paperCount") or 0, profile.get("hIndex") or 0
            if count >= MERGE_MIN_PAPERS and count > MERGE_RATIO * max(h, 1):
                flags.append(f"S2 profile lists {count} papers at h-index {h}")
            known_as = profile.get("name") or ""
            if known_as and _letters(known_as)[-1:] != _letters(name)[-1:]:
                flags.append(f"S2 profile is named {known_as!r}, the byline {name!r}")
        split = ", ".join(
            b + (f" (group {group_of[b]})" if b in group_of else "") for b in twins[a]
        )
        shown: dict[str, object] = {
            "name": name,
            "works": works_of[a],
            "group": group_of.get(a),
        }
        if a in label:
            page = f"https://www.semanticscholar.org/author/{a}"
            shown |= {
                "papers": len(papers_of[a]),
                "core": True,
                "affiliations": affiliations(a),
                "hIndex": profile.get("hIndex") if profile else None,
                "paperCount": profile.get("paperCount") if profile else None,
                "url": (profile.get("url") if profile else None)
                or ("" if a.startswith(_UNRESOLVED) else page),
                "merge": "; ".join(flags),
                "split": f"same name as S2 id {split}: one person split, or two people"
                if split
                else "",
            }
        known = {k: v for k, v in shown.items() if v not in (None, [], "")}
        out[a] = cast("Person", cast("object", known))
    return groups, out


# -- reading the evidence --------------------------------------------------------
def _person_id(a: S2Author) -> str:
    """S2 authorId, or a name key for authors S2 left unresolved."""
    return a.get("authorId") or _UNRESOLVED + "".join(_letters(a.get("name") or ""))


def _add_bylines(
    bylines: dict[str, list[S2Author]], survey: Survey, records: Iterable[S2Paper]
) -> None:
    """Note the authors, with their S2 ids, of the survey's papers among `records`."""
    for record in records:
        paper, authors = survey.get(record["paperId"]), record.get("authors")
        if paper and authors:
            _ = bylines.setdefault(paper.id, authors)


_Answer = TypeVar("_Answer")


def find_groups(survey: Survey, client: S2) -> tuple[Groups, str]:
    """The groups behind the mapped works, and what kept S2 from answering for them, ""
    when nothing did. They are then what the answers in the cache say, so works may lack
    their authors, and authors their affiliations."""
    key_of: dict[str, str] = {}
    thread_of: dict[str, str] = {}
    for note in mapped_notes(survey):
        paper = survey.get(note.paper_id)
        if paper:
            key_of[paper.id] = note.key
            thread_of[note.key] = note.thread

    trouble: list[str] = []

    def ask(
        fetch: Callable[[list[str]], list[_Answer]], ids: list[str]
    ) -> list[_Answer]:
        if trouble or not ids:  # one refusal is enough
            return []
        try:
            return fetch(ids)
        except S2Error as e:
            trouble.append(str(e))
            return []

    bylines: dict[str, list[S2Author]] = {}
    profiles: dict[str, S2Profile] = {}
    for record in cached_records(survey.files.cache):
        if "paperId" in record:
            _add_bylines(bylines, survey, [record])
        elif author := record["authorId"]:
            _ = profiles.setdefault(author, record)
    unread = [pid for pid in key_of if pid not in bylines]
    authors = ask(lambda ids: client.batch(ids, fields="paperId,authors"), unread)
    _add_bylines(bylines, survey, authors)

    names: dict[str, str] = {}
    evidence: dict[str, list[str]] = {}
    for pid, byline in bylines.items():
        for a in byline:
            _ = names.setdefault(_person_id(a), a.get("name") or _person_id(a))
        evidence[pid] = list(dict.fromkeys(map(_person_id, byline)))
    team = {key: evidence.get(pid, []) for pid, key in key_of.items()}
    who = CoAuthors(team, evidence, names)
    core = [a for a in who.core() if not a.startswith(_UNRESOLVED)]
    # Ask for them all, known or not: this answer then counts at every build, whatever
    # older ones the cache holds, and as long as the core stays the same it is in there.
    for profile in ask(client.author_batch, core):
        profiles[profile["authorId"] or ""] = profile
    groups, people = build(
        who,
        profiles,
        thread_of,
        {
            pid: {
                "title": p.title,
                "year": p.year,
                "grade": p.grade,
                "cites": p.cites,
            }
            for pid, p in survey.papers.items()
            if pid in evidence and pid not in key_of
        },
    )
    return {"groups": groups, "people": people, "team": team}, "".join(trouble)


def doubtful(people: Mapping[str, Person]) -> list[str]:
    """A line for each person whom S2 may have merged with another, or split in two."""
    return [
        f"{mark} {person.get('name')}: {why}"
        for mark, flag in (("⚠", "merge"), ("⇄", "split"))
        for person in people.values()
        if (why := person.get(flag))
    ]
