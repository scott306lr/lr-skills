"""The folder of a survey: what is in it, and the one way to change it.

  papers.jsonl   one node per line: what S2 says of the paper, then its triage
  edges.jsonl    one edge per line: {"src","dst","rel"}, where src CITES dst
  meta.json      question, scope, years, target, criteria, seed queries, trace history,
                 config
  .cache/        raw answers of S2, Crossref and arXiv (never refetched), the lock, and
                 the lists that were shown and lines of `triage` to send again
  notes/         per-paper @citekey.md notes
  web-sources.md   what the web says, when the question has a practical side
  SUMMARY.md, atlas.json, atlas.html   written later

Open one with `Survey.open(dir, world)` and read it through plain values, which are
frozen: `Paper` (papers.py) and `Config` (frame.py). What more there is to know of a
survey goes into modules above this one, as functions that take the survey. So far:

  reading.py    reading the list from its top: grades, and when the rest may go unread

The rest of Survey has still to go there, by the sections below, so add nothing to
these. Each module makes a change in one `Survey.change`. That reads the folder afresh
and saves all of the change or none. So there is nothing to remember to save, two
commands can work on one folder, and a run that dies or fails leaves the survey as it
was before the call or as it is after it. Only these modules may touch the raw
`Contents`: each knows its own part of meta.json, and papers.py says what is in the
line of a paper. A command calls them, and never `change` or `contents`.
"""

from __future__ import annotations

import difflib
import fcntl
import json
import math
import re
import shutil
import unicodedata
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple, TypedDict, cast

from paper_survey.dates import in_years, years_in
from paper_survey.frame import Config, Frames, Years, config_in, put_config
from paper_survey.older import bring_up_to_date
from paper_survey.papers import (
    IN_SURVEY,
    LISTED,
    TO_TRACE,
    TRACED,
    UNTRIAGED,
    Direction,
    ListState,
    Origin,
    Paper,
    Record,
    as_paper,
    from_s2,
    join,
    note_dated,
    note_list,
    refresh,
)
from paper_survey.stopping import enough_again
from paper_survey.terms import Terms
from paper_survey.titles import TELLING_TITLE, normal_title
from paper_survey.words import likeness
from paper_survey.world import next_step

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Collection,
        Generator,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )
    from pathlib import Path

    from paper_survey.frame import FrameChange
    from paper_survey.s2 import Holding, S2Paper
    from paper_survey.world import World

Citation = tuple[str, str]  # (citing paper, cited paper)
# Enough of an S2 id, 40 hexadecimal digits, to tell the papers of most surveys apart.
_SHORT = 8


class SurveyError(Exception):
    """What was asked cannot be done to this survey. The message is for the user."""


@dataclass(frozen=True)
class Connection:
    """How a paper is tied to those in the survey through citations."""

    citing: int  # how many papers in the survey cite it
    # How closely it is tied to those that cite it or that it cites. A tie is worth less
    # the more its cited paper is cited (Adamic/Adar), so sharing generic canon counts
    # for almost nothing.
    weight: float


@dataclass(frozen=True)
class Files:
    """The parts of the folder that other modules read and write."""

    # Answers of S2, Crossref and arXiv, the lists that were shown, and the lines of
    # `triage` that wait for others to be mended. Deleting it only costs asking for
    # them, listing or sending them again.
    cache: Path
    notes: Path
    web_sources: Path
    summary: Path
    atlas_config: Path
    atlas_page: Path


# -- which records are one work -----------------------------------------------
@dataclass(frozen=True)
class Duplicates:
    """Papers that look like one work, the one to fold the others into first."""

    reason: str
    papers: tuple[Paper, ...]


def _identity(p: Paper) -> list[str]:
    """Keys that mark two S2 records as the same work (S2 sometimes issues several
    paperIds for one arXiv paper, or for a paper and its renamed revision). One title is
    one work when the first author is the same too, as an article may follow the talk
    after years, or when the year is and any author. A record that names no author is
    then one work only with another such, or it would tie together two works that share
    a title."""
    keys: list[str] = []
    if p.arxiv:
        keys.append("arxiv:" + p.arxiv.lower())
    if p.doi:
        keys.append("doi:" + p.doi.lower())
    title = normal_title(p.title)
    if len(title) >= TELLING_TITLE:
        keys += [
            f"title:{title}:{year}:{name}"
            for year in years_in(p.dates) or (None,)
            for name in _surnames(p) or ("",)
        ]
        if author := _first_author(p):
            keys.append(f"title:{title}:{author}")
    return keys


def _first_author(p: Paper) -> str:
    """Their surname, "" when nobody knows."""
    return next(iter(_surnames(p)), "")


def _surnames(p: Paper) -> list[str]:
    """What to know its authors by, as S2 may have the first names or their initials."""
    return [normal_title((name.split() or [""])[-1]) for name in p.authors]


def _own_name(p: Paper) -> tuple[str, str] | None:
    """What a paper calls its work, before the colon of the title, and its first
    author. Both outlive a new title. None when it lacks one."""
    name, colon, _ = p.title.partition(":")
    own = normal_title(name), _first_author(p)
    return own if colon and all(own) else None


def _are_near(some: Iterable[int], others: Collection[int]) -> bool:
    """Whether a year of the one work is that of the other, or next to it."""
    return any(abs(year - other) <= 1 for year in some for other in others)


def _worth(p: Paper) -> tuple[bool, bool, int]:
    """Which record of a work to go by, the highest: `trace` asks S2 for the citations
    of that one alone, and the page shows its authors and links to it. A copy in a
    journal often lacks the reference list. The grade and the reading are not of the
    record, but of the work, which keeps them."""
    return p.references > 0, bool(p.arxiv), p.cites


def _is_better(r: Record, other: Record) -> bool:
    return _worth(as_paper(r)) > _worth(as_paper(other))


def _best_first(papers: Iterable[Paper]) -> tuple[Paper, ...]:
    """The records of one work, the one to go by first."""
    return tuple(sorted(papers, key=_worth, reverse=True))


class Nodes:
    """The nodes in these contents, each by all that tells which work it is. This takes
    a look at every paper, so use one for the whole of a change."""

    def __init__(self, c: Contents, today: str) -> None:
        self._contents: Contents = c
        self._today: str = today
        # The node of each mark of a work (see `_identity`), made when first needed.
        self._known: dict[str, str] | None = None

    @property
    def _holder(self) -> dict[str, str]:
        if self._known is None:
            self._known = {}
            for pid, r in self._contents.papers.items():
                for key in _identity(as_paper(r)):
                    _ = self._known.setdefault(key, pid)
        return self._known

    def node_of(self, found: S2Paper) -> str | None:
        """The node of the work that this is a record of, or None if it is not here."""
        p = as_paper(from_s2(found))
        same = (node for key in _identity(p) if (node := self._holder.get(key)))
        return self._contents.owner.get(p.id) or next(same, None)

    def enter(
        self, found: Iterable[S2Paper], role: str, via: str, number: int = 0
    ) -> tuple[list[str], int]:
        """Add papers, or refresh the S2 part of those already here. Of two records of a
        work the better becomes the node, whichever came first, and the other an alias
        of it. A new node says how it got here: in which `role`, by what (`via`, as in
        `Paper.found_via`), and in the trace round of this `number`. Returns the node of
        each record, and how many are new."""
        c = self._contents
        origin: Origin = {
            "role": role,
            "discovered_via": via,
            "round": number,
            "after_round": c.rounds_made,
            "after_search": c.searches_made,
            "added": self._today,
        }
        nodes: list[str] = []
        new = 0
        for p in found:
            fresh, pid = from_s2(p), p["paperId"]
            node, is_known = self.node_of(p), pid in c.owner
            if node and (is_known or not _is_better(fresh, c.papers[node])):
                refresh(c.papers[node], pid, fresh)
            else:
                row = {**fresh, **UNTRIAGED, **origin}
                c.add(cast("Record", cast("object", row)))
                if node:
                    self.fold(pid, [node])
                else:
                    new += 1
                node = pid
            r = c.papers[node]
            if not is_known and pid != node:
                c.add_alias(r, pid)
            if "publicationDate" in fresh:
                note_dated(r, pid)
            elif not is_known:  # an answer from before S2 was asked for it
                r["undated"] = [*(r.get("undated") or []), pid]
            for key in _identity(as_paper(fresh)):
                _ = self._holder.setdefault(key, node)
            nodes.append(node)
        # One may have been folded into another meanwhile.
        return [c.owner[node] for node in nodes], new

    def fold(self, keep: str, drops: Collection[str]) -> None:
        """Make the nodes `drops` a part of the node `keep`, as `papers.join` has it."""
        c = self._contents
        join(c.papers[keep], [c.papers[pid] for pid in drops], c.frames.holds)
        self.remove(drops, into=keep)

    def remove(self, nodes: Collection[str], into: str = "") -> None:
        """Take these nodes out, as `Contents.remove` does."""
        self._contents.remove(nodes, into)
        self._known = None


def _apart(survey: Survey) -> list[frozenset[Paper]]:
    meta = survey.contents.known_meta
    return [
        frozenset(p for pid in ids if (p := survey.get(pid)))
        for ids in meta.get("apart") or []
    ]


# -- rounds of citation tracing -----------------------------------------------
@dataclass(frozen=True)
class Round:
    """A round of citation tracing, as it is on record."""

    number: int
    is_open: bool  # it was cut short, and the next trace goes on with it
    direction: str  # "backward", "forward" or "both"
    sources: int
    picked: int  # how many of them were named


@dataclass(frozen=True)
class Answer:
    """What tracing one way from a paper gave: the papers that it cites (backward) or
    that cite it (forward)."""

    source: str  # its id
    direction: Direction
    found: Sequence[S2Paper]
    # Backward: who had the list. It counts as traced whatever that gave. `held` has the
    # ids of cited papers that the survey has already.
    reference_list: ListState = "S2"
    held: Collection[str] = ()
    left_out: int = 0  # entries of the list that led to no paper


@dataclass(frozen=True)
class OpenRound:
    """What the round of citation tracing in progress has come to, over all its runs."""

    number: int
    picked: int  # how many of its sources were named
    traced: frozenset[tuple[str, Direction]]  # by the id of the source
    # The sources that count: traced for the first time, or a new citation came up, as
    # when arXiv answers at last. To trace one again only reads the answers kept in the
    # folder.
    sources: frozenset[str]
    found: int
    new: int
    new_citations: int
    # Those of all sources that were traced backward.
    backward: tuple[Paper, ...]

    @property
    def is_news(self) -> bool:
        """Whether it goes on record."""
        return bool(self.sources)

    @property
    def direction(self) -> str:
        """Which way it went, or "both"."""
        ways = {way for _, way in self.traced}
        return ways.pop() if len(ways) == 1 else "both"


class _Traced(TypedDict, total=False):
    """What tracing one direction of one source gave."""

    found: int
    new: int
    cited: int  # new citations; missing in a line of an older version
    again: bool  # an earlier round traced it too
    picked: bool  # it was named


class _Partial(TypedDict):
    finished: dict[str, _Traced]  # by "SOURCE:DIRECTION"
    edges: int


class _Trace(TypedDict, total=False):
    round: int
    picked: int  # missing in old folders, as in the ledger
    direction: str
    sources: int
    skipped: int
    hub_skipped: int
    discovered: int
    new: int
    edges_added: int


def _as_trace(r: OpenRound, skipped: int = 0, hubs: int = 0) -> _Trace:
    """What goes on record of a round."""
    return {
        "round": r.number,
        "direction": r.direction,
        "picked": r.picked,
        "sources": len(r.sources),
        "skipped": skipped,
        "hub_skipped": hubs,
        "discovered": r.found,
        "new": r.new,
        "edges_added": r.new_citations,
    }


def _as_round(number: int, t: _Trace, *, is_open: bool) -> Round:
    """A round from its record, of which old folders lack some."""
    return Round(
        number=number,
        is_open=is_open,
        direction=t.get("direction") or "both",
        sources=t.get("sources") or 0,
        picked=t.get("picked") or 0,
    )


# -- searches -----------------------------------------------------------------
@dataclass(frozen=True)
class Searches:
    """The searches made between two rounds, or before the first."""

    count: int


@dataclass(frozen=True)
class Named:
    """Papers that came in by name between two rounds, or before the first."""

    count: int


@dataclass(frozen=True)
class Step:
    """A step of the search for papers, and what came of it."""

    what: Searches | Named | Round
    brought: int  # new papers that have grade TO_TRACE and up by now


@dataclass(frozen=True)
class Repeat:
    """Searches to make again."""

    queries: tuple[str, ...]
    limit: int  # the highest that one of them had, and 0 when nobody knows


@dataclass(frozen=True)
class WideSearch:
    """A search for every paper that holds the key terms of the survey."""

    terms: Terms
    years: str  # those that it asked for, as `Years.text`
    date: str  # the day up to which it looked
    total: int  # how many papers had the terms
    is_all: bool  # whether all of them came in, and not the most cited and the newest
    # The date that the newest go back to, or "" when none has one. Never how new they
    # are, as some papers have a date to come.
    back_to: str


class Haul(NamedTuple):
    """What a wide search brought."""

    search: WideSearch
    new: int
    taken_back: int  # papers that are out again, as only other terms had brought them


class Again(NamedTuple):
    """What a wide search returns of what the queries of the survey have found."""

    held: int
    of: int


@dataclass(frozen=True)
class Check:
    """What the searches since the last paper worth tracing came in say of those that
    are still missing. They found no new one, or it would be the last."""

    searches: int
    again: int  # how many papers worth tracing these returned, each counted once
    known: int  # how many there are
    # How many of them, found again, show that the search is done. None when `known` are
    # too few to show it.
    enough: int | None

    @property
    def is_enough(self) -> bool:
        return self.enough is not None and self.again >= self.enough


class _Wide(TypedDict):
    """What `WideSearch` has beside the years."""

    terms: list[list[str]]  # as the fields of `Terms`
    date: str
    total: int
    is_all: bool
    back_to: str


class _Search(TypedDict):
    """A request to S2. In `searches` they are numbered from 1, for `after_search` and
    `last_search` of a node: the last one before it came in, and the last to return
    it."""

    query: str
    limit: int
    years: str  # missing in some folders, and what such a search asked for is lost
    made_for: int  # the place in `frames`, as in `graded_for`
    after_round: int  # how many rounds were on record
    # It looked nowhere new, and is here for the papers that it brought all the same.
    is_again: bool


class _WideSearch(_Search):
    """One for the key terms. Any other in `searches` is for a query."""

    wide: _Wide


# What `Paper.found_via` begins with when no search found it.
_BY_NAME = ("id:", "title:")
_BY_QUERY, _BY_TERMS = "search:", "terms:"  # and when a query or a wide one did


def _words_of(query: str) -> set[str]:
    """What a search looks for. The signs in "C++" and "C#" are a part of it."""
    words = unicodedata.normalize("NFKC", query).lower().split()
    return {word.strip(",.;:?!'\"()") for word in words}


def _as_wide_search(wide: _Wide, years: str) -> WideSearch:
    terms = Terms(*map(tuple, wide["terms"]))
    date, total, is_all = wide["date"], wide["total"], wide["is_all"]
    return WideSearch(terms, years, date, total, is_all, wide["back_to"])


# -- in what order to list papers ---------------------------------------------
# What counts besides the grade, and never how often the whole world cites a paper:
# in four surveys that did not go with how relevant their readers found a paper, and the
# links did.
Order = Literal["links", "foundations", "recent"]
# What each goes by, in the words that every list and the map have for it.
ORDERS: Mapping[Order, str] = {
    "links": "grade, then the closest ties to the survey",
    "foundations": "grade, then most cited by the survey",
    "recent": "date, the latest first",
}
DEFAULT_ORDER: Order = next(iter(ORDERS))
# Reciprocal rank fusion with the constant it was published with (Cormack et al. 2009,
# doi 10.1145/1571941.1572114): places add up where scores would need a scale.
_FUSION = 60


def _recency(p: Paper) -> float:
    """The higher the later it came out. Without a date it counts as the oldest."""
    return in_years(p.date) if p.date else 0


def _text(p: Paper) -> str:
    return f"{p.title} {p.about}"


def _places(scores: Mapping[str, float]) -> dict[str, int]:
    """The place of each by its score, the highest first. Equal ones share the last of
    their places, so that where most have a score of nothing it lifts none of them."""
    highest_first = sorted(scores.values(), reverse=True)
    last = {score: place for place, score in enumerate(highest_first, 1)}
    return {pid: last[score] for pid, score in scores.items()}


# -- the files ---------------------------------------------------------------
_PAPERS, _EDGES, _META = "papers.jsonl", "edges.jsonl", "meta.json"


class _Edge(TypedDict):
    src: str
    dst: str
    rel: str


class _Meta(TypedDict, total=False):
    must_include: dict[str, str | None]  # the ids that the user named, to those here
    apart: list[list[str]]  # ids of papers that look like one work and are not
    traces: list[_Trace]
    trace_partial: _Partial  # the round in progress
    # How many traced papers do not say that S2 had no reference list for them, as a
    # version traced them that only counted them, and did not ask Crossref. Missing when
    # there were none.
    unlisted: int
    seed_queries: list[str]
    searches: list[_Search]
    unrecorded_searches: list[str]  # see `Contents.unrecorded`
    looked_up: list[str]  # ids of papers that someone asked for by title


@dataclass
class Contents:
    """What papers.jsonl, edges.jsonl and meta.json hold, to be changed in place, and
    only so in `Survey.change`. Papers come and go by its methods, so that it knows
    each by all its ids at any time."""

    papers: dict[str, Record]
    citations: dict[Citation, _Edge]
    meta: dict[str, object]
    _node_of: dict[str, str] | None = None

    @property
    def known_meta(self) -> _Meta:
        return cast("_Meta", cast("object", self.meta))

    @property
    def frames(self) -> Frames:
        return Frames(self.meta)

    @property
    def named(self) -> dict[str, str | None]:
        """The ids that the user named, to those of papers here. None is for one that
        S2 lacks."""
        return self.known_meta.get("must_include") or {}

    @property
    def rounds_made(self) -> int:
        """How many rounds of citation tracing are on record."""
        return len(self.known_meta.get("traces") or [])

    @property
    def searches_made(self) -> int:
        return len(self.known_meta.get("searches") or [])

    @property
    def owner(self) -> dict[str, str]:
        """Every id that a paper is known by, its own or an alias, to its node's id."""
        if self._node_of is None:
            self._node_of = {pid: pid for pid in self.papers}
            for pid, r in self.papers.items():
                for alias in r.get("aliases") or []:
                    _ = self._node_of.setdefault(alias, pid)
        return self._node_of

    def record(self, pid: str) -> Record:
        """The line of the paper that goes by this id now. Raises SurveyError when none
        does."""
        node = self.owner.get(pid)
        if node is None:
            msg = f"no paper of the survey has the id {pid!r}"
            raise SurveyError(msg)
        return self.papers[node]

    def add(self, r: Record) -> None:
        self.papers[r["paperId"]] = r
        self.owner[r["paperId"]] = r["paperId"]

    def add_alias(self, r: Record, pid: str) -> None:
        """Let a paper go by this id too."""
        r["aliases"] = [*(r.get("aliases") or []), pid]
        self.owner[pid] = r["paperId"]

    def remove(self, pids: Collection[str], into: str = "") -> None:
        """Take these papers out. Their citations go over to `into`, which has their ids
        for aliases by now. Without it there must be none. Only for `Nodes.remove`,
        which also forgets by what marks they are known."""
        for pid in pids:
            del self.papers[pid]
        self._node_of = None
        if into:
            self.move_citations(dict.fromkeys(pids, into))

    def cite(self, citing: str, cited: str) -> None:
        """Record a citation, once and never of a paper by itself."""
        if citing != cited:
            edge: _Edge = {"src": citing, "dst": cited, "rel": "cites"}
            _ = self.citations.setdefault((citing, cited), edge)

    def move_citations(self, owner: Mapping[str, str]) -> None:
        """Let every citation name the nodes that `owner` gives for its ids."""
        edges = list(self.citations.values())
        self.citations = {}
        for e in edges:
            pair = owner.get(e["src"], e["src"]), owner.get(e["dst"], e["dst"])
            if pair[0] != pair[1]:
                moved: _Edge = {**e, "src": pair[0], "dst": pair[1]}
                _ = self.citations.setdefault(pair, moved)

    def grade(self, pid: str, grade: int) -> None:
        """Give a paper this grade. Every grade that someone or a rule gives comes
        through here."""
        r, frames = self.papers[pid], self.frames
        r["grade"], r["graded_for"] = grade, frames.now
        frames.note_grade()

    @property
    def last_drawn(self) -> int:
        """The last place of a paper that was read from the top of the frontier."""
        return max((r.get("drawn") or 0 for r in self.papers.values()), default=0)

    def text(self) -> dict[str, str]:
        """The files that hold this, by name."""
        # Stable order: highest grade, then most cited first; keeps diffs small.
        rows = sorted(
            self.papers.values(),
            key=lambda r: (
                -(r.get("grade") or 0),
                -(r.get("citationCount") or 0),
                r["paperId"],
            ),
        )
        return {
            _PAPERS: _lines(rows),
            _EDGES: _lines(self.citations.values()),
            _META: json.dumps(self.meta, indent=2, ensure_ascii=False),
        }

    def progress(self) -> _Partial:
        """The ledger of the round in progress."""
        return self.known_meta.get("trace_partial") or {
            "finished": {},
            "edges": 0,
        }

    def queries_made(self) -> dict[int, _Search]:
        """The searches on record that were for a query, by their numbers."""
        searches = enumerate(self.known_meta.get("searches") or [], 1)
        return {number: s for number, s in searches if "wide" not in s}

    def wide_searches(self) -> list[_WideSearch]:
        """Those for the key terms. What the survey looked for is what the last one
        did, as it took the place of the others."""
        searches = self.known_meta.get("searches") or []
        return [cast("_WideSearch", s) for s in searches if "wide" in s]

    def unrecorded(self) -> list[str]:
        """The queries from before these were on record. They count as made for papers
        of any year, and at the start."""
        kept = self.known_meta.get("unrecorded_searches")
        if kept is not None:
            return kept
        made = {s["query"] for s in self.queries_made().values() if not s["is_again"]}
        return [q for q in self.known_meta.get("seed_queries") or [] if q not in made]

    def still_proves(self, search: _Search) -> bool:
        """Whether this search looked for what the survey is about now."""
        years = config_in(self.meta).years.text
        is_for_these = (search.get("years") or "") == years
        return is_for_these and self.frames.holds(search["made_for"])

    def found_by_queries(self) -> set[str]:
        """The papers that a query returned. In a survey from before that was on record
        this lacks some that came in another way first and that a wide search found
        since."""
        queries = self.queries_made()
        return {
            pid
            for pid, r in self.papers.items()
            if r.get("by_query")
            or (r.get("discovered_via") or "").startswith(_BY_QUERY)
            or r.get("last_search") in queries
        }

    def give_way(
        self, known: Nodes, via: str, nodes: Iterable[str], found: Collection[str]
    ) -> int:
        """Let the wide search of `via`, which returned these nodes, take the place of
        those before. What they share is its own from now on, so that it stays when the
        same search leaves it out later. What only they brought goes, but for papers
        `found` some other way, that someone judged, sorted, named or looked up, or that
        have a citation. Returns how many went."""
        for node in nodes:
            r = self.papers[node]
            if (r.get("discovered_via") or "").startswith(_BY_TERMS):
                r["discovered_via"] = via
        owner, named = self.owner, self.named
        asked_for = [*named.values(), *(self.known_meta.get("looked_up") or [])]
        kept = {*found, *(owner.get(pid) for pid in asked_for if pid)}
        kept |= {pid for citation in self.citations for pid in citation}
        gone = [
            pid
            for pid, r in self.papers.items()
            if (r.get("discovered_via") or "").startswith(_BY_TERMS)
            and r.get("discovered_via") != via
            and not any(r.get(told) for told in UNTRIAGED)
            and pid not in kept
        ]
        known.remove(gone)
        return len(gone)


def _lines(rows: Iterable[object]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _rows(text: str) -> Iterator[object]:
    # Not splitlines(): that also splits at a U+2028 or U+0085 inside a text.
    return (cast("object", json.loads(ln)) for ln in text.split("\n") if ln.strip())


# -- the survey --------------------------------------------------------------
class Survey:
    """One survey folder. Wherever a method takes the id of a paper, the id of a
    record folded into it will do. A method that is given an unknown id raises
    SurveyError and changes nothing."""

    def __init__(self, folder: Path, world: World) -> None:
        """Use `Survey.open` or `Survey.init`."""
        self.dir: Path = folder
        self.files: Files = Files(
            cache=folder / ".cache",
            notes=folder / "notes",
            web_sources=folder / "web-sources.md",
            summary=folder / "SUMMARY.md",
            atlas_config=folder / "atlas.json",
            atlas_page=folder / "atlas.html",
        )
        self._staged: Path = folder / ".commit"
        self._world: World = world
        self._contents: Contents = Contents({}, {}, {})
        self._papers: dict[str, Paper] = {}
        self._owner: dict[str, str] = {}
        self._starts: Counter[str] = Counter()  # how many ids start so
        self._outside: frozenset[str] = frozenset()  # see `outside`

    @classmethod
    def open(cls, folder: Path, world: World) -> Survey:
        """The survey in `folder`, as it is now; only a change through this object
        brings it up to date. Raises SurveyError when there is none."""
        survey = cls(folder, world)
        if not survey._exists():
            start = next_step("starts one", "init", folder, "--question", "...")
            msg = f"there is no survey in {folder}\n{start}"
            raise SurveyError(msg)
        try:
            with survey._lock():
                _ = survey._load()
        except OSError:  # a folder we may only look at has no place for a lock
            _ = survey._load()
        return survey

    @classmethod
    def init(
        cls,
        folder: Path,
        world: World,
        revise: Callable[[Config], Config],
        *,
        reworded: bool = False,
    ) -> Survey:
        """Create a survey, or extend the one that is there. `revise` turns the present
        config (an empty one for a new survey) into the wanted one. If it raises,
        nothing is created or changed. `reworded` says that the question, scope,
        target and criteria mean the same as before, so that no grade comes in doubt."""
        survey = cls(folder, world)
        if not survey._exists():
            _ = revise(Config())  # let it raise before there is a folder
        for part in (survey.files.cache, survey.files.notes):
            part.mkdir(parents=True, exist_ok=True)
        with survey.change() as c:
            _ = c.meta.setdefault("created", world.today())
            was = config_in(c.meta)
            config = revise(was)
            put_config(c.meta, config)
            if any(r.get("grade") for r in c.papers.values()):
                c.frames.note_change(was, config, world.today(), reworded=reworded)
            _ = c.meta.setdefault("traces", [])
        return survey

    # -- reading
    @property
    def config(self) -> Config:
        return config_in(self._contents.meta)

    @property
    def papers(self) -> Mapping[str, Paper]:
        """Every paper by its id."""
        return self._papers

    @property
    def citations(self) -> Collection[Citation]:
        return self._contents.citations.keys()

    @property
    def contents(self) -> Contents:
        """The raw contents, to be read. Outside of `change` nobody may change them."""
        return self._contents

    @property
    def today(self) -> str:
        """The day it is, as in 2026-01-31."""
        return self._world.today()

    @property
    def frontier(self) -> list[Paper]:
        """Papers that wait for a grade: the edge of the known."""
        return [p for p in self.inside if p.grade is None]

    @property
    def rest(self) -> list[Paper]:
        """What of the frontier may be set aside. The papers that the user named may
        not, and neither may those that someone has read."""
        named = {p.id for p in self.must_include.values() if p}
        return [p for p in self.frontier if not p.reading_pass and p.id not in named]

    @property
    def outside(self) -> list[Paper]:
        """Papers from outside the years of the survey, but for those that the user
        named. They are no part of it and wait for no grade. One that has a grade keeps
        it, and it counts again when the years change."""
        return [p for p in self._papers.values() if self.is_outside(p)]

    def is_outside(self, paper: Paper) -> bool:
        """Whether it is one of `outside`."""
        return paper.id in self._outside

    @property
    def inside(self) -> list[Paper]:
        """All the other papers."""
        return [p for p in self._papers.values() if not self.is_outside(p)]

    def graded(self, lowest: int) -> list[Paper]:
        """The papers of this grade and up. From IN_SURVEY those in the survey, and from
        TO_TRACE those whose citations are followed."""
        return [p for p in self.inside if (p.grade or 0) >= lowest]

    def includes(self, paper: Paper) -> bool:
        """Whether a paper with this grade is in the survey."""
        return (paper.grade or 0) >= IN_SURVEY and not self.is_outside(paper)

    @property
    def left_out(self) -> list[Paper]:
        """Papers with a grade too low to be in the survey, read or not."""
        return [p for p in self.inside if p.grade is not None and p.grade < IN_SURVEY]

    @property
    def must_include(self) -> dict[str, Paper | None]:
        """The papers the user named, by the id given; None for one S2 lacks."""
        named = self._contents.named
        return {ident: self.get(pid) if pid else None for ident, pid in named.items()}

    @property
    def frame_changes(self) -> list[FrameChange]:
        """What papers are judged against changed so since the first grade."""
        graded_for = [p.graded_for for p in self.graded(1)]
        return self._contents.frames.changes(graded_for)

    @property
    def to_regrade(self) -> list[Paper]:
        """The papers whose grade was given for a frame that means something else than
        the present one. Folders from before this was on record have none until their
        frame changes."""
        holds = self._contents.frames.holds
        return [p for p in self.graded(1) if not holds(p.graded_for)]

    def hold_grades(self) -> None:
        """Say that every grade given so far holds for the present frame."""
        with self.change() as c:
            c.frames.let_hold({p.graded_for for p in self.to_regrade})

    def get(self, paper_id: str) -> Paper | None:
        """The paper that goes by this id, or None."""
        return self._papers.get(self._owner.get(paper_id, ""))

    def find(self, token: str) -> Paper:
        """The one paper whose id is or starts with what the user typed."""
        exact = self.get(token)
        if exact:
            return exact
        hits = {node for pid, node in self._owner.items() if pid.startswith(token)}
        if len(hits) == 1:
            return self._papers[hits.pop()]
        if hits:
            msg = f"{len(hits)} papers have an id that starts with {token!r}: give more"
        else:
            msg = f"no paper of the survey has the id {token!r}"
        raise SurveyError(msg)

    def step_to_define(self, tid: str) -> str:
        """The next step for a thread the survey does not have."""
        return next_step("defines it", "init", self.dir, "--thread", f"{tid}:NAME")

    def find_all(self, tokens: Iterable[str]) -> list[Paper]:
        """The papers that `find` gives, each once. The error names every token that
        fits no paper, or several."""
        papers, errors = self.find_each(tokens)
        if errors:
            raise SurveyError("\n".join(errors))
        return papers

    def find_each(self, tokens: Iterable[str]) -> tuple[list[Paper], list[str]]:
        """The papers that `find` gives, each once, and what is wrong with the other
        tokens."""
        found: dict[str, Paper] = {}
        errors: list[str] = []
        for token in tokens:
            try:
                paper = self.find(token)
            except SurveyError as e:
                errors.append(str(e))
            else:
                found[paper.id] = paper
        return list(found.values()), errors

    def short_id(self, paper: Paper) -> str:
        """The start of its id when that is enough for `find`, else all of it."""
        start = paper.id[:_SHORT]
        return start if self._starts[start] == 1 else paper.id

    def connections(self) -> dict[str, Connection]:
        """How each paper, by id, is tied to those in the survey."""
        inside = {p.id for p in self.graded(IN_SURVEY)}
        citing = Counter[str]()
        weight = dict.fromkeys(self._papers, 0.0)
        for source, cited in self.citations:
            if source not in self._papers or cited not in self._papers:
                continue
            # floored so that a paper with few citations cannot blow up the weight
            tie = 1.0 / math.log(max(self._papers[cited].cites, 3))
            citing[cited] += source in inside
            for one, other in ((source, cited), (cited, source)):
                if one in inside:
                    weight[other] += tie
        return {pid: Connection(citing[pid], weight[pid]) for pid in self._papers}

    # -- which records are one work
    @property
    def undated(self) -> list[str]:
        """The ids of the records that S2 was not asked the date of, as an older version
        entered them. Those folded into a paper are among them."""
        nodes = self.contents.papers.values()
        return [pid for r in nodes for pid in r.get("undated") or []]

    def add_dates(self, dates: Mapping[str, str | None]) -> None:
        """Enter what S2 says of the date of these records, None for nothing."""
        with self.change() as c:
            for pid, date in dates.items():
                if node := c.owner.get(pid):
                    refresh(c.papers[node], pid, {"publicationDate": date})
                    note_dated(c.papers[node], pid)

    def merge(self, keep: str, drops: Iterable[str]) -> None:
        """Fold papers into `keep`, by id. It takes over their ids and citations, and
        `papers.join` says what else. Notes of the dropped papers are left alone."""
        with self.change() as c:
            into = c.record(keep)["paperId"]
            gone = dict.fromkeys(c.record(pid)["paperId"] for pid in drops)
            _ = gone.pop(into, None)
            Nodes(c, self.today).fold(into, gone)

    def duplicates(self) -> list[Duplicates]:
        """The works that the survey holds as several papers, which share an arXiv id, a
        DOI, or a title and its first author, or its year and any author: each two, or
        each with a third. The reason is what the first of them share. Papers that are
        known to be apart share nothing."""
        holders: dict[str, dict[Paper, None]] = {}
        for p in self.papers.values():
            for key in _identity(p):
                holders.setdefault(key, {})[p] = None
        apart = _apart(self)
        works: list[tuple[str, dict[Paper, None]]] = []
        for key, same in sorted(holders.items()):
            if len(same) == 1 or any(known.issuperset(same) for known in apart):
                continue
            tied = [work for work in works if not same.keys().isdisjoint(work[1])]
            works = [work for work in works if work not in tied]
            reason = tied[0][0] if tied else key
            works.append((reason, {p: None for _, ps in tied for p in ps} | same))
        return [Duplicates(reason, _best_first(same)) for reason, same in works]

    def look_alikes(self, threshold: float) -> list[Duplicates]:
        """Papers that may be one work, to check by hand, without those that
        `duplicates` is certain of and those known to be apart: first the groups with
        one name before the colon of the title and one first author, as a retitled
        preprint has. Then pairs with one title, and those whose titles are at least
        `threshold` similar (0-1) and that have a year each that is equal or adjacent,
        the most similar first. Then pairs where all of one title is in the other, as
        when S2 took the name of the journal into it or lost the subtitle, unless they
        have first authors who differ: a title is often in that of another work.

        A group of which every paper is out of the survey is not worth a check, and late
        in a survey these are nearly all. But two that the survey cites may be one hub,
        with the citations of each too few to be listed as one."""
        ties = self.connections()
        in_cites = sorted((tie.citing for tie in ties.values()), reverse=True)
        a_hub_has = in_cites[LISTED - 1] if len(in_cites) >= LISTED else 0
        out_of_it = {p.id for p in (*self.left_out, *self.outside)}
        groups = {frozenset(same.papers) for same in self.duplicates()}
        groups.update(_apart(self))
        out: list[Duplicates] = []

        def needs_a_check(papers: Collection[Paper]) -> bool:
            if not all(p.id in out_of_it for p in papers):
                return True
            cited = [n for p in papers if (n := ties[p.id].citing)]
            return len(cited) > 1 and sum(cited) >= a_hub_has

        def add(reason: str, papers: Collection[Paper]) -> None:
            if (
                len(papers) > 1
                and needs_a_check(papers)
                and not any(group.issuperset(papers) for group in groups)
            ):
                groups.add(frozenset(papers))
                out.append(Duplicates(reason, _best_first(papers)))

        named: dict[tuple[str, str], list[Paper]] = {}
        for p in self.papers.values():
            if own := _own_name(p):
                named.setdefault(own, []).append(p)
        for same in named.values():
            add("one name and first author", same)
        titles = {
            pid: title
            for pid, p in self.papers.items()
            if len(title := normal_title(p.title)) >= TELLING_TITLE
        }
        words: dict[str, set[str]] = {
            pid: set(re.findall(r"[^\W_]+", self.papers[pid].title.lower()))
            for pid in titles
        }
        having: dict[str, list[str]] = {}
        for pid in titles:
            for word in words[pid]:
                having.setdefault(word, []).append(pid)
        years = {pid: years_in(self.papers[pid].dates) for pid in titles}
        authors = {pid: _first_author(self.papers[pid]) for pid in titles}
        alike: list[tuple[float, str, str]] = []
        inside: list[tuple[str, str]] = []
        for a, title_a in titles.items():
            # Only pairs that share one of a title's three rarest words are compared,
            # so a 4,750-paper survey takes thousands of comparisons, not millions.
            rare = sorted(words[a], key=lambda w: (len(having[w]), w))[:3]
            matcher = difflib.SequenceMatcher(None, "", title_a)
            for b in sorted({b for word in rare for b in having[word] if b != a}):
                title_b = titles[b]
                if title_a in title_b and (
                    authors[a] == authors[b] or not (authors[a] and authors[b])
                ):
                    inside.append((a, b))
                if b < a or (
                    title_a != title_b
                    and years[a]
                    and years[b]
                    and not _are_near(years[a], years[b])
                ):
                    continue
                matcher.set_seq1(title_b)
                if (
                    matcher.real_quick_ratio() >= threshold
                    and matcher.quick_ratio() >= threshold
                    and matcher.ratio() >= threshold
                ):
                    alike.append((matcher.ratio(), a, b))
        for ratio, a, b in sorted(alike, key=lambda pair: -pair[0]):
            pair = self.papers[a], self.papers[b]
            ours, theirs = map(_surnames, pair)
            is_other = ours and theirs and set(ours).isdisjoint(theirs)
            others = ", but no author in common" if is_other else ""
            add(f"titles {ratio:.3f} alike{others}", pair)
        for a, b in inside:
            add("one title is in the other", (self.papers[a], self.papers[b]))
        return out

    def keep_apart(self, papers: Iterable[Paper]) -> None:
        """Note that these are works of their own, however alike. With a record that
        comes later they may be a group again."""
        with self.change() as c:
            meta = c.known_meta
            meta.setdefault("apart", []).append([p.id for p in papers])

    # -- rounds of citation tracing
    #
    # The round in progress is part of the folder. So a run that stops is resumed by
    # the next one, with whatever options, and each source and direction is traced and
    # counted once.
    @property
    def open_round(self) -> OpenRound:
        """The round that traces now belong to, until `close_round`."""
        progress = self._contents.progress()
        lines = progress["finished"].values()
        # Two sources may have become one paper since they were traced.
        ledger: list[tuple[str, Direction, _Traced]] = []
        for key, line in progress["finished"].items():
            source, _, way = key.rpartition(":")
            node = self._owner.get(source, source)
            ledger.append((node, cast("Direction", way), line))

        backward = dict.fromkeys(s for s, way, _ in ledger if way == "backward")
        sources = frozenset(
            s for s, _, t in ledger if not t.get("again") or t.get("cited", 1)
        )
        return OpenRound(
            number=self._contents.rounds_made + 1,
            picked=len({s for s, _, t in ledger if t.get("picked")} & sources),
            traced=frozenset((source, way) for source, way, _ in ledger),
            sources=sources,
            found=sum(t.get("found", 0) for t in lines),
            new=sum(t.get("new", 0) for t in lines),
            new_citations=progress["edges"],
            backward=tuple(p for pid in backward if (p := self.get(pid))),
        )

    def add_traces(self, answers: Iterable[Answer], *, picked: bool = False) -> None:
        """Enter what tracing gave; `picked` says that its sources were named. It is one
        change, whose cost goes by the size of the survey: so give many answers at once,
        when many are there."""
        with self.change() as c:
            nodes = Nodes(c, self.today)
            for answer in answers:
                self._add_trace(c, nodes, answer, picked=picked)

    def _add_trace(
        self, c: Contents, nodes: Nodes, answer: Answer, *, picked: bool
    ) -> None:
        r = c.record(answer.source)
        node = r["paperId"]
        direction = answer.direction
        again = bool(r.get(TRACED[direction]))
        via = "ref_of" if direction == "backward" else "cited_by"
        if answer.reference_list != "S2":
            via = f"{answer.reference_list.lower()}_{via}"
        via = f"{via}:{node}"
        others, new = nodes.enter(answer.found, direction, via, c.rounds_made + 1)
        r = c.record(node)  # among them may be a better record of it
        node = r["paperId"]
        if node == answer.source:  # and S2 was asked about this record
            r[TRACED[direction]] = True
        held = (c.record(pid)["paperId"] for pid in answer.held)
        others += [pid for pid in dict.fromkeys(held) if pid not in others]
        before = len(c.citations)
        for other in others:
            if direction == "backward":
                c.cite(node, other)
            else:
                c.cite(other, node)
        line: _Traced = {
            "found": len(others),
            "new": new,
            "cited": len(c.citations) - before,
            "again": again,
            "picked": picked,
        }
        if direction == "backward":
            self._note_list(c, r, answer, again=again)
        progress = c.progress()
        # By the id asked for: if it was merged into another source of this round
        # meanwhile, that one has a line of its own.
        progress["finished"][f"{answer.source}:{direction}"] = line
        progress["edges"] += line["cited"]
        c.known_meta["trace_partial"] = progress

    @staticmethod
    def _note_list(c: Contents, r: Record, answer: Answer, *, again: bool) -> None:
        state, meta = answer.reference_list, c.known_meta
        if (
            again
            and not r.get("reference_list")
            and state != "S2"
            and meta.get("unlisted")
        ):
            # Then it is one of these, as S2 gives the answer that it gave before.
            meta["unlisted"] = meta.get("unlisted", 0) - 1
        note_list(r, answer.source, state, answer.left_out)

    def skip_hubs(self, sources: Iterable[str]) -> None:
        """Mark papers too widely cited to trace from, so that they do not count as
        waiting to be traced."""
        with self.change() as c:
            for source in sources:
                r = c.record(source)
                r["hub_skipped"] = r.get("citationCount") or 0

    def close_round(self, *, skipped: int, hubs: int) -> OpenRound:
        """End the round and return what it came to. It goes on record if it is news.
        The counts are of the papers passed over, as already traced or as hubs."""
        with self.change() as c:
            done = self.open_round
            _ = c.known_meta.pop("trace_partial", None)
            if done.is_news:
                row = _as_trace(done, skipped, hubs)
                c.known_meta.setdefault("traces", []).append(row)
        return done

    @property
    def unlisted(self) -> int:
        """How many of the traced papers S2 had no reference list for when an older
        version traced them, which did not ask Crossref. They are among those whose
        `reference_list` is None."""
        silent = sum(
            "backward" in p.traced and p.reference_list is None
            for p in self._papers.values()
        )
        return min(self._contents.known_meta.get("unlisted", 0), silent)

    @property
    def open_lists(self) -> frozenset[str]:
        """The ids of the traced papers whose reference list may still turn up. Someone
        who may have it did not answer, or an older version did not ask everyone."""
        is_open = ("unanswered", None) if self.unlisted else ("unanswered",)
        return frozenset(
            pid
            for pid, p in self._papers.items()
            if "backward" in p.traced and p.reference_list in is_open
        )

    # -- searches
    @property
    def queries(self) -> Collection[str]:
        """The queries that were made."""
        return self._contents.known_meta.get("seed_queries") or []

    def add_search(
        self, query: str, found: Sequence[S2Paper], limit: int, years: Years
    ) -> int:
        """Enter the results of a seed query, the best first, for up to `limit` papers
        of these years, as those of the survey may have changed since S2 was asked.
        Returns how many papers are new. A search of the same words, in any order, looks
        only at those past its old limit, unless the papers are judged against something
        else by now, or the years are others. One from before searches were on record
        looks nowhere new unless it is for some years, as nobody knows its limit."""
        with self.change() as c:
            queries = c.known_meta.setdefault("seed_queries", [])
            searches = c.known_meta.setdefault("searches", [])
            words, asked_for = _words_of(query), years.text
            looked_at = max(
                (
                    s["limit"]
                    for s in c.queries_made().values()
                    if _words_of(s["query"]) == words
                    and (s.get("years") or "") == asked_for
                    and c.frames.holds(s["made_for"])
                ),
                default=0,
            )
            is_known = words in map(_words_of, queries)
            unrecorded = c.known_meta["unrecorded_searches"] = c.unrecorded()
            if not asked_for and words in map(_words_of, unrecorded):
                looked_at = limit
            is_again = looked_at >= limit
            made: _Search = {
                "query": query,
                "limit": limit,
                "years": asked_for,
                "made_for": c.frames.now,
                "after_round": c.rounds_made,
                "is_again": is_again,
            }
            searches.append(made)
            nodes, new = Nodes(c, self.today).enter(
                found, "seed", f"{_BY_QUERY}{query}"
            )
            if not is_known:
                queries.append(query)
            for node in nodes:
                c.papers[node]["by_query"] = True
            for node in nodes[looked_at:]:
                c.papers[node]["last_search"] = len(searches)
            if is_again and not new:
                _ = searches.pop()
        return new

    def add_wide_search(self, terms: Terms, found: Holding, years: Years) -> Haul:
        """Enter the papers that hold the key terms, for these years. The terms take the
        place of those before, which may have been too wide: a paper that only those
        brought, and that nobody judged, is taken out again. Terms that find nothing
        take no place, as they may be a slip: nothing goes out, and a search before that
        found any stays the one on record.

        For the end of the search (`last_check`) only the first that found any counts. A
        later one, in whatever terms for the topic, returns by design what that one
        brought, and that it finds this again says nothing of what is missing."""
        papers = [*found.most_cited, *found.newest]
        dates = [date for p in found.newest if (date := p.get("publicationDate"))]
        wide: _Wide = {
            "terms": [[*terms.thing], [*terms.narrow]],
            "date": found.date,
            "total": found.total,
            "is_all": found.is_all,
            "back_to": min(dates, default=""),
        }
        with self.change() as c:
            searches = c.known_meta.setdefault("searches", [])
            earlier = c.wide_searches()
            last = next((s for s in earlier[-1:] if c.still_proves(s)), None)
            is_again = not papers or any(s["wide"]["total"] for s in earlier)
            by_queries = c.found_by_queries()
            made: _WideSearch = {
                "query": terms.text,
                "limit": len(papers),
                "years": years.text,
                "made_for": c.frames.now,
                "after_round": c.rounds_made,
                "is_again": is_again,
                "wide": wide,
            }
            searches.append(made)
            via = f"{_BY_TERMS}{terms.text}"
            known = Nodes(c, self.today)
            nodes, new = known.enter(papers, "seed", via)
            taken_back = c.give_way(known, via, nodes, by_queries) if papers else 0
            if not is_again:
                for node in nodes:
                    c.papers[node]["last_search"] = len(searches)
            is_slip = not papers and last and last["wide"]["total"]
            is_told = not new and last and last["wide"] == wide
            if is_slip or is_told:
                _ = searches.pop()
        return Haul(_as_wide_search(wide, years.text), new, taken_back)

    def found_again(self, found: Holding) -> Again:
        """How many of the papers that the queries found these are, which shows whether
        the terms fit. Papers from outside the years do not count, as S2 was not asked
        for any."""
        c, years = self._contents, self.config.years
        found_before = c.found_by_queries()
        theirs = {pid for pid in found_before if years.take(self._papers[pid].dates)}
        these = map(Nodes(c, self.today).node_of, (*found.most_cited, *found.newest))
        return Again(len(theirs.intersection(these)), len(theirs))

    @property
    def wide_search(self) -> WideSearch | None:
        """The last one, which counts alone, as it took the place of the others."""
        made = self._contents.wide_searches()
        return _as_wide_search(made[-1]["wide"], made[-1]["years"]) if made else None

    @property
    def lacks_wide_search(self) -> bool:
        """Whether there is none, or the last one was for other years or another
        question than now."""
        made = self._contents.wide_searches()
        return not made or not self._contents.still_proves(made[-1])

    @property
    def to_bring_up_to_date(self) -> WideSearch | None:
        """The wide search that brings what is new since, when it is made again. None on
        the day of it, or while papers wait to be judged or another is to be made."""
        wide = self.wide_search
        if not wide or self.lacks_wide_search or self.frontier:
            return None
        return wide if wide.date != self.today else None

    def add_named(self, records: Mapping[str, S2Paper | None]) -> int:
        """Enter papers the user named as must-includes, by what the user called them;
        None for one that S2 does not have. Returns how many papers are new."""
        total = 0
        with self.change() as c:
            named = c.known_meta.setdefault("must_include", {})
            known = Nodes(c, self.today)
            for ident, found in records.items():
                via = f"id:{ident}"
                nodes, new = known.enter([found] if found else [], "seed", via)
                named[ident] = nodes[0] if nodes else None
                total += new
        return total

    def add_titled(self, title: str, found: S2Paper) -> int:
        """Enter a paper that was looked up by its title, as when another one names it.
        That is no search, and nobody asked for it to be in. Returns how many papers are
        new."""
        with self.change() as c:
            _, new = Nodes(c, self.today).enter([found], "seed", f"title:{title}")
        return new

    def note_looked_up(self, paper: Paper) -> None:
        """Put on record that someone asked for this paper by its title, whatever
        brought it first. So it stays when other terms take the place of those that
        brought it."""
        if paper.id not in (self._contents.known_meta.get("looked_up") or []):
            with self.change() as c:
                c.known_meta.setdefault("looked_up", []).append(paper.id)

    @property
    def steps(self) -> list[Step]:
        """What the search for papers did so far, in order: the first searches, each
        round on record, and what was searched for or named between two of them.

        What came in before its step was on record counts as from before the rounds."""
        meta = self._contents.known_meta
        traces = meta.get("traces") or []
        rounds = [_as_round(n, t, is_open=False) for n, t in enumerate(traces, 1)]
        if meta.get("trace_partial"):
            now = self.open_round
            rounds.append(_as_round(now.number, _as_trace(now), is_open=True))
        searches = meta.get("searches") or []
        made = Counter(s["after_round"] for s in searches)
        made[0] += len(self._contents.unrecorded())
        came, brought = Counter[tuple[type, int]](), Counter[tuple[type, int]]()
        worth_tracing = {p.id for p in self.graded(TO_TRACE)}
        for p in self._papers.values():
            if p.round:
                step = Round, p.round
            else:
                kind = Named if p.found_via.startswith(_BY_NAME) else Searches
                step = kind, self._contents.papers[p.id].get("after_round") or 0
            came[step] += 1
            brought[step] += p.id in worth_tracing
        steps: list[Step] = []
        for place in range(len(rounds) + 1):
            if place:
                steps.append(Step(rounds[place - 1], brought[Round, place]))
            if made[place] or came[Searches, place]:
                steps.append(Step(Searches(made[place]), brought[Searches, place]))
            if named := came[Named, place]:
                steps.append(Step(Named(named), brought[Named, place]))
        return steps

    @property
    def to_repeat(self) -> Repeat:
        """The queries for what the survey is about that were made for other years and
        not for the present ones."""
        c, years = self._contents, self.config.years.text
        made = [
            *((q, 0, "", 0) for q in c.unrecorded()),
            *(
                (s["query"], s["limit"], s.get("years") or "", s["made_for"])
                for s in c.queries_made().values()
            ),
        ]
        done = [_words_of(query) for query, _, asked, _ in made if asked == years]
        missing = [
            (query, limit)
            for query, limit, _, made_for in made
            if c.frames.holds(made_for) and _words_of(query) not in done
        ]
        queries = {frozenset(_words_of(query)): query for query, _ in missing}
        limit = max((limit for _, limit in missing), default=0)
        return Repeat(tuple(queries.values()), limit)

    @property
    def last_check(self) -> Check:
        """What was searched for since the last paper of grade TO_TRACE and up came in,
        whatever brought it, and since the question and the years are what they are now.
        When earlier ones come back, only searches in new words count for them.
        Searches that are not on record were made before that, for all that is known."""
        searches = self._contents.known_meta.get("searches") or []
        nodes = self._contents.papers
        known = [nodes[p.id] for p in self.graded(TO_TRACE)]
        for_another = [
            number
            for number, s in enumerate(searches, 1)
            if not self._contents.still_proves(s)
        ]
        came_in = (r.get("after_search") or 0 for r in known)
        since = max([0, *came_in, *for_another])
        return Check(
            searches=sum(not s["is_again"] for s in searches[since:]),
            again=sum((r.get("last_search") or 0) > since for r in known),
            known=len(known),
            enough=enough_again(len(known)),
        )

    # -- in what order to list papers
    def by_importance(
        self, papers: Iterable[Paper], order: Order = DEFAULT_ORDER
    ) -> list[Paper]:
        """These papers, the one that matters most first, by what ORDERS says of this
        one. A new paper goes by its date before its grade, as who graded it could not
        see yet what comes of it. What is left equal goes by links, then by date."""
        ties = self.connections()

        def key(p: Paper) -> tuple[tuple[float, float], float, float, str]:
            grade, tie, date = -(p.grade or 0), ties[p.id], -_recency(p)
            first: Mapping[Order, tuple[float, float]] = {
                "links": (grade, -tie.weight),
                "foundations": (grade, -tie.citing),
                "recent": (date, grade),
            }
            return first[order], -tie.weight, date, p.id

        return sorted(papers, key=key)

    def by_promise(self, papers: Collection[Paper]) -> list[Paper]:
        """These papers, the one that most likely belongs in the survey first.

        Two orders make this one, and a place near the top of either counts: the ties to
        the papers in the survey (Connection.weight), and how the title and abstract
        read, by `_examples`. While grades are in doubt (`to_regrade`) the ties do not
        count, as they lead to what belonged before the frame changed."""
        like, unlike = self._examples()
        reads = likeness([_text(p) for p in papers], like, unlike)
        orders = [_places({p.id: r for p, r in zip(papers, reads, strict=True)})]
        if not self.to_regrade:
            ties = self.connections()
            orders.append(_places({p.id: ties[p.id].weight for p in papers}))

        def key(p: Paper) -> tuple[float, float, str]:
            fused = sum(1 / (_FUSION + places[p.id]) for places in orders)
            return -fused, -_recency(p), p.id

        return sorted(papers, key=key)

    def _examples(self) -> tuple[list[str], list[str]]:
        """Texts like that of a paper that belongs in the survey, and unlike it: the
        papers in it, and those that someone read and left out.

        What the user asked for counts as a paper in the survey, and so does one the
        user named until it has a grade. So there is an order before the first grade.
        The scope does not count, since it names what is out as well as what is in, and
        words alone do not tell which.

        While grades are in doubt what is asked for now has to lead, or the order finds
        what it was asked for before. So the question, the target and each criterion
        count as a paper of their own, next to the grades given since, and the searches
        and the named papers, which are from before, do not count."""
        doubted = {p.id for p in self.to_regrade}
        read = [p for p in self.left_out if not p.is_set_aside_unread]
        like = [_text(p) for p in self.graded(IN_SURVEY) if p.id not in doubted]
        unlike = [_text(p) for p in read if p.id not in doubted]
        config = self.config
        asked = [config.question, config.target, *config.criteria]
        if doubted:
            return [*like, *asked], unlike
        named = {p.id: p for p in self.must_include.values() if p and p.grade is None}
        like += map(_text, named.values())
        if wide := self.wide_search:
            asked += [*wide.terms.thing, *wide.terms.narrow]
        return [*like, " ".join([*asked, *self.queries])], unlike

    # -- loading and saving
    #
    # A change may touch three files, and must reach all of them or none. The new files
    # are written to a draft folder, and renaming that to `_staged` is the moment the
    # change happens: a staged file counts before the one it is to replace, until the
    # next change or the end of this one has moved it into place.
    def _exists(self) -> bool:
        # The staged file first: if another process is just moving it, it is in place.
        return any((d / _PAPERS).is_file() for d in (self._staged, self.dir))

    def _path(self, name: str) -> Path:
        staged = self._staged / name
        return staged if staged.is_file() else self.dir / name

    @contextmanager
    def _lock(self) -> Generator[None]:
        """Wait until no other process is changing the folder, and keep it so."""
        self.files.cache.mkdir(parents=True, exist_ok=True)
        with (self.files.cache / "lock").open("a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def _load(self) -> dict[str, str]:
        """Take in what the folder holds now. Returns the text of each file."""
        text = {
            name: path.read_text(encoding="utf-8")
            for name in (_PAPERS, _EDGES, _META)
            if (path := self._path(name)).is_file()
        }
        lines = cast("Iterator[dict[str, object]]", _rows(text.get(_PAPERS, "")))
        edges = cast("Iterator[_Edge]", _rows(text.get(_EDGES, "")))
        meta = cast("dict[str, object]", json.loads(text.get(_META, "{}")))
        self._contents = Contents(
            papers={r["paperId"]: r for r in bring_up_to_date(lines, meta)},
            citations={(e["src"], e["dst"]): e for e in edges},
            meta=meta,
        )
        self._show()
        # A folder may still cite a work under an id since folded into another.
        self._contents.move_citations(self._owner)
        return text

    def _show(self) -> None:
        """Let readers see the contents."""
        self._papers = {pid: as_paper(r) for pid, r in self._contents.papers.items()}
        self._owner = dict(self._contents.owner)
        years = self.config.years
        named = {p.id for p in self.must_include.values() if p}
        self._outside = frozenset(
            pid
            for pid, p in self._papers.items()
            if pid not in named and not years.take(p.dates)
        )
        self._starts = Counter(pid[:_SHORT] for pid in self._owner)

    @contextmanager
    def change(self) -> Generator[Contents]:
        """The one way to write: change the contents given, and they are saved at
        the end of the block, unless it raised. Inside the block `papers` and what
        builds on it show the folder as it was at the start."""
        with self._lock():
            self._move_staged()
            before = self._load()
            waited = {pid for p in self.rest for pid in (p.id, *p.aliases)}
            try:
                yield self._contents
                self._show()
                # Whatever a change is about, it may put papers on the list to read, and
                # reading.py has to know which of them were there for which draw.
                if last_drawn := self._contents.last_drawn:
                    for p in self.rest:
                        # A work may go by another of its records now.
                        if waited.isdisjoint((p.id, *p.aliases)):
                            self._contents.papers[p.id]["after_drawn"] = last_drawn
                after = self._contents.text()
                self._save({n: t for n, t in after.items() if t != before.get(n)})
            except BaseException:
                _ = self._load()  # what is on disk is the truth, not what was tried
                raise

    def _save(self, files: Mapping[str, str]) -> None:
        if not files:
            return
        draft = self.dir / ".commit.draft"
        shutil.rmtree(draft, ignore_errors=True)  # of a run that died
        draft.mkdir()
        for name, text in files.items():
            _ = (draft / name).write_text(text, encoding="utf-8")
        _ = draft.rename(self._staged)
        self._move_staged()

    def _move_staged(self) -> None:
        if self._staged.is_dir():
            for new in list(self._staged.iterdir()):
                _ = new.replace(self.dir / new.name)
            self._staged.rmdir()
