"""Find the research groups behind the mapped works: co-author communities.

  python3 authors.py DIR                 # writes authors.json (atlas.py reads it)
  python3 authors.py DIR --offline       # cache only: no S2 calls, no affiliations
  python3 authors.py DIR --print         # also list the groups
  python3 authors.py DIR --evidence mapped   # co-authorship from mapped works only

Works: the notes on a thread lane, the same set the atlas maps and shows.
Evidence: the papers whose co-authorship forms the groups; by default every
paper in the store (a lab with one mapped work is still a lab if the store
holds its other papers), or only the mapped works. Author ids come from the
cached raw S2 responses (the store keeps names only); mapped works missing
from the cache are fetched with /paper/batch, and core authors get
affiliations, h-index and paper count from /author/batch.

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

import argparse
import itertools
import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, cast

import atlas
import store
from s2 import S2, S2Author, S2Error, S2Paper, S2Profile, cached_papers
from world import World, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

MAX_ROUNDS = 50
# An author of this many evidence papers helps form groups.
CORE_PAPERS = 2
# A profile with this many papers per h-index point (and at least MERGE_MIN_PAPERS
# papers) is more likely several people than one very prolific one.
MERGE_RATIO, MERGE_MIN_PAPERS = 12, 300
_TIE = 1e-12


def authors_path(d: Path) -> Path:
    return d / "authors.json"


# -- what authors.json holds ---------------------------------------------------
class OtherPaper(TypedDict):
    title: str
    year: int | None
    decision: str | None
    cites: int


class OtherPapers(TypedDict):
    """A group's evidence papers that are not on the map."""

    count: int
    decisions: dict[str, int]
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


class Person(TypedDict):
    name: str
    works: list[str]
    papers: int
    group: int | None
    core: bool
    affiliations: list[str]
    hIndex: int | None
    paperCount: int | None
    url: str
    merge: str | None
    split: str | None


class Evidence(TypedDict):
    scope: str
    papers: int


class Groups(TypedDict):
    built: str
    groups: list[Group]
    people: dict[str, Person]
    team: dict[str, list[str]]  # note key -> its authors
    ungrouped: list[str]
    evidence: Evidence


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
    """Groups and people for the mapped works. `profiles` may lack anyone (offline);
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
        decisions = Counter(p["decision"] or "untriaged" for p in other)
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
                    "decisions": dict(decisions.most_common()),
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
        page = (
            ""
            if a.startswith("name:")
            else f"https://www.semanticscholar.org/author/{a}"
        )
        out[a] = {
            "name": name,
            "works": works_of[a],
            "papers": len(papers_of[a]),
            "group": group_of.get(a),
            "core": a in label,
            "affiliations": affiliations(a),
            "hIndex": profile.get("hIndex") if profile else None,
            "paperCount": profile.get("paperCount") if profile else None,
            "url": (profile.get("url") if profile else None) or page,
            "merge": "; ".join(flags) or None,
            "split": f"same name as S2 id {split}: one person split, or two people"
            if split
            else None,
        }
    return groups, out


# -- reading the evidence --------------------------------------------------------
def _person_id(a: S2Author) -> str:
    """S2 authorId, or a name key for authors S2 left unresolved."""
    return a.get("authorId") or "name:" + "".join(_letters(a.get("name") or ""))


class _Note(TypedDict):
    key: str
    fm: dict[str, str]


class _Node(TypedDict):
    title: str | None
    year: int | None
    decision: str | None
    citationCount: int | None


def _bylines(
    node_of: Mapping[str, str], records: Iterable[S2Paper]
) -> dict[str, list[S2Author]]:
    """The authors, with their S2 ids, of the survey's papers among `records`.
    `node_of` gives the node of every id a paper is known by."""
    out: dict[str, list[S2Author]] = {}
    for record in records:
        node, authors = node_of.get(record["paperId"]), record.get("authors")
        if node and authors:
            _ = out.setdefault(node, authors)
    return out


def find_groups(d: Path, client: S2 | None, scope: str, today: str) -> Groups | None:
    """The groups behind the mapped works, or None when no work is mapped. Without
    a client, only what the cache holds is used. `scope`: "store" or "mapped", the
    papers that are evidence."""
    meta, papers = store.load_meta(d), store.load_papers(d)
    alias = atlas.alias_map(papers)
    key_of: dict[str, str] = {}
    thread_of: dict[str, str] = {}
    for n, pid in atlas.mapped_notes(d, meta.get("threads") or {}, papers):
        if pid:
            note = cast("_Note", cast("object", n))
            key_of[pid] = note["key"]
            thread_of[note["key"]] = note["fm"]["thread"]
    if not key_of:
        return None
    bylines = _bylines(alias, cached_papers(store.cache_dir(d)))
    missing = [pid for pid in key_of if pid not in bylines]
    if client and missing:
        bylines |= _bylines(alias, client.batch(missing, fields="paperId,authors"))

    names: dict[str, str] = {}
    evidence: dict[str, list[str]] = {}
    for pid, authors in bylines.items():
        if scope == "store" or pid in key_of:
            for a in authors:
                _ = names.setdefault(_person_id(a), a.get("name") or _person_id(a))
            evidence[pid] = list(dict.fromkeys(map(_person_id, authors)))
    team = {key: evidence.get(pid, []) for pid, key in key_of.items()}
    who = CoAuthors(team, evidence, names)
    known = [a for a in who.core() if not a.startswith("name:")]
    profiles = client.author_batch(known) if client and known else []
    groups, people = build(
        who,
        {a: profile for profile in profiles if (a := profile.get("authorId"))},
        thread_of,
        {
            pid: {
                "title": r.get("title") or "",
                "year": r.get("year"),
                "decision": r.get("decision"),
                "cites": r.get("citationCount") or 0,
            }
            for pid, r in cast("dict[str, _Node]", papers).items()
            if pid in evidence and pid not in key_of
        },
    )
    grouped = {k for g in groups for k in g["works"]}
    return {
        "built": today,
        "groups": groups,
        "people": people,
        "team": team,
        "ungrouped": sorted(set(team) - grouped),
        "evidence": {"scope": scope, "papers": len(evidence)},
    }


def _list_groups(data: Groups) -> None:
    people = data["people"]
    for g in data["groups"]:
        first = [people[a] for a in g["members"][:6]]
        names = ", ".join(p["name"] + ("⚠" if p["merge"] else "") for p in first)
        say(
            f"  [{g['id']:>2}] {len(g['works']):>2} works",
            f"+{g['other']['count']:>3} other  {g['thread']}  {g['label']}: {names}"
            + (" …" if len(g["members"]) > len(first) else ""),
        )
    for p in people.values():
        if p["merge"]:
            say(f"  ⚠ {p['name']}: {p['merge']}")
    for p in people.values():
        if p["split"] and p["core"]:
            say(f"  ⇄ {p['name']}: {p['split']}")


class _Args(Protocol):
    dir: str
    offline: bool
    print: bool
    evidence: str


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(
        description="co-author research groups of the mapped works"
    )
    _ = ap.add_argument("dir")
    _ = ap.add_argument(
        "--offline",
        action="store_true",
        help="use the S2 cache only (no affiliations; uncached works get no authors)",
    )
    _ = ap.add_argument(
        "--print", action="store_true", help="list the groups after writing"
    )
    _ = ap.add_argument(
        "--evidence",
        choices=["store", "mapped"],
        default="store",
        help=(
            "papers whose co-authorship forms groups: the whole store (default) "
            "or the mapped works only"
        ),
    )
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        warn(f"{d} is not initialised")
        return 1
    client = None if args.offline else S2(world, store.cache_dir(d))
    today = time.strftime("%Y-%m-%d", time.localtime(world.now()))
    try:
        data = find_groups(d, client, args.evidence, today)
    except S2Error as e:
        warn(f"stopped: {e}")
        return 1
    if not data:
        warn("no mapped works: notes need a `thread:` from meta.json threads")
        return 1
    text = json.dumps(data, indent=1, ensure_ascii=False)
    _ = authors_path(d).write_text(text, encoding="utf-8")
    people = data["people"].values()
    flagged = sum(bool(p["merge"]) for p in people)
    anonymous = sum(not authors for authors in data["team"].values())
    say(
        f"wrote {authors_path(d)}: {len(data['team'])} works,",
        f"{len(people)} authors, {len(data['groups'])} groups from",
        f"{data['evidence']['papers']} evidence papers,",
        f"{len(data['ungrouped'])} works with no repeat author,",
        f"{flagged} suspected merge(s)"
        + (f"; {anonymous} work(s) without author data" if anonymous else "")
        + ("; no affiliations (offline)" if args.offline else ""),
    )
    if args.print:
        _list_groups(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
