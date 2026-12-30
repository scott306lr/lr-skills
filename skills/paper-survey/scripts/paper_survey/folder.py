"""A survey folder, and the only code that knows what is in it.

  papers.jsonl   one node per line: what S2 says of the paper, then its triage
  edges.jsonl    one edge per line: {"src","dst","rel"}, where src CITES dst
  meta.json      question, scope, years, target, criteria, seed queries, trace history,
                 config
  .cache/        raw answers of S2, Crossref and arXiv (never refetched), the lock, and
                 the lists that were shown and lines of `triage` to send again
  notes/         per-paper @citekey.md notes
  web-sources.md   what the web says, when the question has a practical side
  SUMMARY.md, atlas.json, atlas.html   written later

Open one with `Survey.open(dir, world)` and read it through plain values (`Paper`,
`Config`, `Step`). Those are frozen: the only way to change a survey is to call one
of its methods. Each call reads the folder afresh, makes its whole change and saves it
before it returns. So there is nothing to remember to save, two commands can work on
one folder, and a run that dies or fails leaves the survey as it was before the call
or as it is after it.
"""

from __future__ import annotations

import difflib
import fcntl
import hashlib
import json
import math
import re
import shutil
import unicodedata
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Literal, NamedTuple, TypedDict, cast

from paper_survey.dates import in_order, in_years, years_in
from paper_survey.stopping import enough, enough_again
from paper_survey.terms import Terms
from paper_survey.titles import TELLING_TITLE, normal_title
from paper_survey.words import likeness
from paper_survey.world import next_step, save_text, saved_json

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

    from paper_survey.s2 import Holding, S2Author, S2Paper
    from paper_survey.world import World

# A grade says how much a paper matters to the question: 5 answers it, 1 is off topic.
GRADES = range(1, 6)
IN_SURVEY = 3  # the grade from which a paper is in the survey
TO_TRACE = 4  # and the one from which its citations are followed
LISTED = 50  # how many papers a list shows unless told otherwise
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
PASSES = range(4)
DEEP_READ = 2  # the reading pass from which a paper counts as deep-read
Direction = Literal["backward", "forward"]
DIRECTIONS: tuple[Direction, ...] = ("backward", "forward")
Citation = tuple[str, str]  # (citing paper, cited paper)
# What came of looking for the reference list of a paper: who had it, or that nobody
# has, or that S2 has none and one who may have it did not answer.
ListState = Literal["S2", "Crossref", "arXiv", "unanswered", "none"]
# Who is asked for the lists that S2 lacks.
BESIDE_S2: tuple[ListState, ...] = ("Crossref", "arXiv")


class SurveyError(Exception):
    """What was asked cannot be done to this survey. The message is for the user."""


# -- what a survey holds, as callers see it ----------------------------------
@dataclass(frozen=True)
class Paper:
    """One node of the citation graph. Text S2 does not have is "", and a count it does
    not have is 0."""

    id: str
    title: str
    dates: tuple[str, ...]  # of the records of this work, the first one first
    authors: tuple[str, ...]
    venue: str
    cites: int  # how many papers cite it
    references: int  # how many it cites
    arxiv: str
    doi: str
    url: str
    abstract: str
    tldr: str
    # Triage: set by whoever judges the paper, never by a refetch.
    grade: int | None  # one of GRADES, or None until someone judges it
    graded_for: int  # a place in the folder's own record: ask `Survey.to_regrade`
    reading_pass: int  # the deepest so far, one of PASSES (1: its title or abstract)
    thread: str  # id of a sub-thread in Config.threads
    # How it got here: "search:QUERY", "terms:TERMS", "id:ID", "title:TITLE",
    # "ref_of:PAPER", "cited_by:PAPER"...
    found_via: str
    round: int | None  # the trace round that found it (0 = seeded)
    traced: frozenset[Direction]
    # None when it was not traced backward, or by a version that did not say. It is of
    # the work: another of its records may have been traced, and not this one.
    reference_list: ListState | None
    left_out: int  # entries of that list that led to no paper
    is_hub: bool  # a trace passed over it because too many papers cite it
    aliases: tuple[str, ...]  # other S2 ids of the same work, folded into this node

    @property
    def date(self) -> str:
        """When the work first came out, as dates.py has it, and "" when nobody knows.
        What could be read as a preprint before is not new when it is in print."""
        return self.dates[0] if self.dates else ""

    @property
    def year(self) -> int | None:
        return int(self.date[:4]) if self.date else None

    @property
    def addresses(self) -> dict[str, str]:
        """Where to read it, by the name of the site, the best first."""
        known = (
            ("arXiv", "https://arxiv.org/abs/", self.arxiv),
            ("DOI", "https://doi.org/", self.doi),
            ("S2", "", self.url),
        )
        return {name: f"{site}{ident}" for name, site, ident in known if ident}

    @property
    def address(self) -> str:
        """The best of them, "" when there is none."""
        return next(iter(self.addresses.values()), "")

    @property
    def is_set_aside_unread(self) -> bool:
        """Whether a rule gave it its grade, the lowest, and nobody has read even its
        title. Such a grade says what became of the paper, not what it is about."""
        return self.grade is not None and self.reading_pass == 0

    @property
    def about(self) -> str:
        """Its abstract, or else a machine's summary of it."""
        return " ".join((self.abstract or self.tldr).split())

    def title_has(self, words: Iterable[str]) -> bool:
        """Whether any of these is part of the title, in upper or lower case."""
        title = self.title.lower()
        return any(word.lower() in title for word in words)


@dataclass(frozen=True)
class Thread:
    name: str
    sub: str = ""


@dataclass(frozen=True)
class Facet:
    values: tuple[str, ...]
    rule: str = ""  # how a reader picks the value


@dataclass(frozen=True)
class Years:
    """From when to when papers belong in the survey. None is no limit on that side."""

    first: int | None = None
    last: int | None = None

    @classmethod
    def read(cls, text: str) -> Years:
        """Years as S2 has them: 2019-, -2022, 2018-2022 or 2020, and "" for no limit.
        Raises ValueError for anything else."""
        first, dash, last = (part.strip() for part in text.partition("-"))
        if odd := [year for year in (first, last) if not re.fullmatch(r"\d{4}|", year)]:
            msg = f"{odd[0]!r} is no year"
            raise ValueError(msg)
        limits = [int(year) if year else None for year in (first, last)]
        years = cls(*limits) if dash else cls(limits[0], limits[0])
        if years.first and years.last and years.first > years.last:
            msg = f"{years.first} is after {years.last}"
            raise ValueError(msg)
        return years

    @property
    def text(self) -> str:
        """What `read` takes for these."""
        if self.first and self.first == self.last:
            return str(self.first)
        if self == Years():
            return ""
        return f"{self.first or ''}-{self.last or ''}"

    def __contains__(self, year: int | None) -> bool:
        """Whether a paper of this year may belong. One without a year may."""
        return year is None or (self.first or year) <= year <= (self.last or year)

    def take(self, dates: Iterable[str]) -> bool:
        """Whether a work with these dates may belong. One of them is enough, as a
        preprint and what came of it are often a year apart."""
        return any(year in self for year in years_in(dates) or (None,))


@dataclass(frozen=True)
class Config:
    """What the survey is about and what its deep reads record."""

    question: str = ""
    scope: str = ""  # what belongs in the survey and what does not
    years: Years = Years()
    target: str = ""  # the system or experiment the survey serves
    criteria: tuple[str, ...] = ()  # what makes a paper matter to the user
    # name -> what to answer
    fields: Mapping[str, str] = field(default_factory=dict[str, str])
    facets: Mapping[str, Facet] = field(default_factory=dict[str, Facet])
    threads: Mapping[str, Thread] = field(default_factory=dict[str, Thread])

    @property
    def aims(self) -> list[tuple[str, str]]:
        """What to judge a paper against, each line with its name. The years are none of
        it: the program goes by them, and no grade is in doubt when they change."""
        lines = [("question", self.question)]
        lines += [("scope", self.scope), ("target", self.target)]
        lines += [("criterion", criterion) for criterion in self.criteria]
        return [(name, " ".join(text.split())) for name, text in lines if text]

    def no_thread(self, tid: str) -> str:
        """The problem with a thread the survey does not have; "" with one it has."""
        if tid in self.threads:
            return ""
        has = ", ".join(self.threads) or "none"
        return f"no thread {tid!r}: the survey has {has}, so define it first"


@dataclass(frozen=True)
class Triage:
    """A judgement of one paper. None leaves that part as it is."""

    grade: int | None = None  # brings the paper to pass 1 at least
    reading_pass: int | None = None
    thread: str | None = None


@dataclass(frozen=True)
class Connection:
    """How a paper is tied to those in the survey through citations."""

    citing: int  # how many papers in the survey cite it
    # How closely it is tied to those that cite it or that it cites. A tie is worth less
    # the more its cited paper is cited (Adamic/Adar), so sharing generic canon counts
    # for almost nothing.
    weight: float


@dataclass(frozen=True)
class Stretch:
    """The papers read one after another, from the top of the frontier, since the last
    one of this grade and up."""

    lowest: int  # the grade
    read: int
    enough: int  # that many in a row, and the rest may go unread
    left: int  # the rest, but for papers that the user named or someone has read

    @property
    def is_enough(self) -> bool:
        """Whether there is a rest, and it may go unread."""
        return self.left > 0 and self.read >= self.enough

    @property
    def takes_all(self) -> bool:
        """Whether every paper that is left has to be read."""
        return self.enough >= self.read + self.left

    @property
    def so_far(self) -> str:
        """How far that is, in words."""
        row = f"{self.read} titles in a row from the top are below grade {self.lowest}"
        if self.takes_all:
            return f"{row}, and none of the rest may go unread yet"
        return f"{row}, and it takes {self.enough} to leave the rest unread"


@dataclass(frozen=True)
class SetAside:
    """What was left of the frontier and got the lowest grade, as it is on record."""

    date: str
    count: int
    reviewed: bool  # someone had read the titles
    stretch: Stretch | None  # before it; None when it went by the rule from before that
    # That rule spared papers with more ties to the survey, and titles that fit a regex.
    max_conn: int | None
    unless_title: str

    @property
    def is_early(self) -> bool:
        """Whether the papers were left unread without leave of the stop rule, as they
        were by any rule from before it."""
        return not self.reviewed and not (self.stretch and self.stretch.is_enough)


@dataclass(frozen=True)
class FrameChange:
    """A change of what papers are judged against, made after some had a grade."""

    date: str
    parts: tuple[str, ...]  # of question, scope, target and criteria
    older_grades: int  # that are from before it, now
    in_doubt: int  # how many of these are to be given again


@dataclass(frozen=True)
class Round:
    """A round of citation tracing, as it is on record."""

    number: int
    is_open: bool  # it was cut short, and the next trace goes on with it
    direction: str  # "backward", "forward" or "both"
    sources: int
    picked: int  # how many of them were named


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


@dataclass(frozen=True)
class Duplicates:
    """Papers that look like one work, the one to fold the others into first."""

    reason: str
    papers: tuple[Paper, ...]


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


# -- the files ---------------------------------------------------------------
_PAPERS, _EDGES, _META = "papers.jsonl", "edges.jsonl", "meta.json"


class _Judgement(TypedDict, total=False):
    grade: int | None
    graded_for: int  # the place in `frames`, or the first when it is not there
    # In place of the grade in folders from before it, until `_graded` has read them.
    relevance: int | None
    decision: str | None
    triage_rule: str  # what set the paper aside


# Not a class, since `pass` is a keyword.
_Node = TypedDict(
    "_Node",
    {
        "paperId": str,
        "title": "str | None",
        "authors": "list[str] | list[S2Author] | None",
        "venue": "str | None",
        "citationCount": "int | None",
        "referenceCount": "int | None",
        "influentialCitationCount": "int | None",
        "externalIds": "dict[str, str] | None",
        "url": "str | None",
        "abstract": "str | None",
        "tldr": "dict[str, str] | None",
        "pass": "int | None",
        "thread": "str | None",
        "discovered_via": "str | None",
        "round": "int | None",
        "after_round": "int | None",
        "after_search": "int | None",
        "last_search": "int | None",
        "by_query": "bool | None",  # whether any query returned it
        "traced_back": "bool | None",
        "traced_fwd": "bool | None",
        "reference_list": "ListState | None",
        "references_left_out": "int | None",
        "hub_skipped": "int | None",
        "aliases": "list[str] | None",
        # These are those of `_Draw`.
        "drawn": "int | None",
        "drawn_for": "int | None",
        "after_drawn": "int | None",
    },
)


class _Dates(TypedDict, total=False):
    year: int | None
    publicationDate: str | None
    dates: list[str]  # all that are known, when that is not just this one
    undated: list[str]  # the ids, of all these records, that S2 was not asked it for
    # In place of these in older folders, until `_dated` has read them.
    other_years: list[int] | None


class _Record(_Node, _Judgement, _Dates):
    """A line of papers.jsonl. Old ones lack some fields, so read any but paperId with
    .get()."""


class _Edge(TypedDict):
    src: str
    dst: str
    rel: str


class _Origin(TypedDict):
    """What a node says of how it got here."""

    role: str
    discovered_via: str
    round: int
    after_round: int
    after_search: int
    added: str


class _Draw(TypedDict, total=False):
    """What a node says of being read from the top of the frontier. All three go
    together: the draw says something of the papers that came on it no later."""

    drawn: int  # its place, from 1, among the papers read so
    drawn_for: int  # the place in `frames`, as in `graded_for`, of what for
    after_drawn: int  # the last `drawn` when it came on the frontier, if there was one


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


class _Rule(TypedDict, total=False):
    date: str
    count: int
    reviewed: bool
    read_in_a_row: int
    enough_in_a_row: int
    # The grade from which papers ended the row. Missing when it was that of a paper in
    # the survey, as it was for all rows once.
    counted_from: int
    # What the rule was before it went by papers read in a row.
    max_conn: int | None
    unless_title: str | None


class _Frame(TypedDict):
    """What papers were judged against for a time."""

    date: str  # since when, but for the first
    aims: list[list[str]]  # as in `Config.aims`, sorted
    # A number that it shares with those that mean the same: a grade given for one of
    # them holds for all.
    means: int
    is_used: bool  # someone or a rule gave a grade for it


class _Thread(TypedDict, total=False):
    name: str
    sub: str


class _Meta(TypedDict, total=False):
    created: str
    question: str
    scope: str
    years: str  # as `Years.read` takes them
    target: str
    criteria: list[str]
    # The last one is what counts now. There are none until the first change after a
    # grade.
    frames: list[_Frame]
    seed_queries: list[str]
    searches: list[_Search]
    unrecorded_searches: list[str]  # see `_Contents.unrecorded`
    must_include: dict[str, str | None]
    looked_up: list[str]  # ids of papers that someone asked for by title
    traces: list[_Trace]
    trace_partial: _Partial  # the round in progress
    auto_rules: list[_Rule]
    fields: list[dict[str, str]]
    facets: dict[str, list[str]]
    facet_rules: dict[str, str]
    threads: dict[str, _Thread]
    # How many traced papers do not say that S2 had no reference list for them, as a
    # version traced them that only counted them, and did not ask Crossref. Missing when
    # there were none.
    unlisted: int
    apart: list[list[str]]  # ids of papers that look like one work and are not


# What a node keeps of an S2 record, in the order it is written.
_S2_KEYS = (
    "title",
    "year",
    "publicationDate",
    "authors",
    "venue",
    "citationCount",
    "referenceCount",
    "influentialCitationCount",
    "externalIds",
    "url",
    "abstract",
    "tldr",
)
_UNTRIAGED = {"grade": None, "pass": 0, "thread": None}
_TRACED_KEY: dict[Direction, Literal["traced_back", "traced_fwd"]] = {
    "backward": "traced_back",
    "forward": "traced_fwd",
}
_LISTS: tuple[ListState, ...] = ("S2", *BESIDE_S2)  # what is a list
# What `Paper.found_via` begins with when no search found it.
_BY_NAME = ("id:", "title:")
_BY_QUERY, _BY_TERMS = "search:", "terms:"  # and when a query or a wide one did
_SET_ASIDE = 1  # the grade that a rule gives
_BY_TITLE = "(title-reviewed)"  # ended a rule whose papers had their titles read


def _graded(r: _Record) -> _Record:
    """A record with a grade in place of the relevance and the decision that folders
    held before. A paper that was kept, or was a maybe, is in the survey, and one that
    was discarded is not, whatever its relevance. One that was rated and still to be
    decided is judged anew, and its rating goes. No other code knows of the old form."""
    if "decision" not in r and "relevance" not in r:
        return r
    decision, relevance = r.pop("decision", None), r.pop("relevance", None)
    rule = r.pop("triage_rule", _BY_TITLE)
    match decision:
        case "keep":
            r["grade"] = max(relevance or IN_SURVEY, IN_SURVEY)
        case "maybe":
            r["grade"] = IN_SURVEY
        case "discard":
            r["grade"] = min(relevance or _SET_ASIDE, IN_SURVEY - 1)
        case _:
            r["grade"] = None
            return r
    # A paper that a rule had set aside unread was at pass 1, like one that was read.
    # The name of the rule alone does not tell: it stayed when a reader judged a paper.
    reading = r.get("pass") or 0
    is_by_rule = (decision, relevance, reading) == ("discard", _SET_ASIDE, 1)
    is_unread = is_by_rule and not rule.endswith(_BY_TITLE)
    r["pass"] = 0 if is_unread else max(reading, 1)
    return r


def _dated(r: _Record) -> _Record:
    """A record with the dates of those folded into it, where folders held only their
    years before, and with all of them still to be asked for. No other code knows of the
    old form."""
    if years := r.pop("other_years", None):
        r["dates"] = [str(year) for year in years]
    if "publicationDate" not in r and "undated" not in r:
        r["undated"] = [r["paperId"], *(r.get("aliases") or [])]
    return r


def _was_asked(r: _Dates, pid: str) -> None:
    """Note that S2 was asked for the date of this record of a work."""
    left = [other for other in r.get("undated") or [] if other != pid]
    _ = r.pop("undated", None)
    if left:
        r["undated"] = left


def _own_date(r: _Dates) -> str:
    """The date of the record itself, "" when nobody knows."""
    return r.get("publicationDate") or str(r.get("year") or "")


def _dates(r: _Dates) -> tuple[str, ...]:
    """`Paper.dates`."""
    return in_order([_own_date(r), *(r.get("dates") or [])])


def _count_unlisted(meta: _Meta) -> int:
    """How many papers the rounds counted that S2 had no reference list for, in a folder
    from before papers said so themselves. arXiv had some of the lists, and Crossref was
    asked for none. No other code knows of the old form."""
    rounds = cast("list[dict[str, int | None]]", meta.get("traces") or [])
    partial = cast("dict[str, dict[str, object]]", meta.get("trace_partial") or {})
    open_round = cast("dict[str, dict[str, bool]]", partial.get("finished") or {})
    return sum(row.get("no_refs") or 0 for row in rounds) + sum(
        bool(line.get("no_refs")) for line in open_round.values()
    )


def _author_names(authors: Sequence[S2Author | str] | None) -> list[str]:
    return [a if isinstance(a, str) else a.get("name") or "" for a in authors or []]


def _s2_part(p: S2Paper) -> _Record:
    """The part of a node that comes from S2."""
    sent = cast("dict[str, object]", cast("object", p))
    kept = {k: sent[k] for k in _S2_KEYS if k in sent}
    kept["authors"] = _author_names(p.get("authors"))
    return cast("_Record", cast("object", {"paperId": p["paperId"], **kept}))


# The DOI that arXiv gives to every paper it has, which holds the arXiv id.
_ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(.+)", re.IGNORECASE)


def _as_paper(r: _Record) -> Paper:
    ids = r.get("externalIds") or {}
    doi = str(ids.get("DOI") or "")
    # Some records of S2 have the arXiv id in their DOI alone.
    by_doi = _ARXIV_DOI.fullmatch(doi)
    return Paper(
        id=r["paperId"],
        title=r.get("title") or "",
        dates=_dates(r),
        authors=tuple(_author_names(r.get("authors"))),
        venue=r.get("venue") or "",
        cites=r.get("citationCount") or 0,
        references=r.get("referenceCount") or 0,
        arxiv=str(ids.get("ArXiv") or (by_doi.group(1) if by_doi else "")),
        doi=doi,
        url=r.get("url") or "",
        abstract=r.get("abstract") or "",
        tldr=(r.get("tldr") or {}).get("text") or "",
        grade=r.get("grade"),
        graded_for=r.get("graded_for") or 0,
        reading_pass=r.get("pass") or 0,
        thread=r.get("thread") or "",
        found_via=r.get("discovered_via") or "",
        round=r.get("round"),
        traced=frozenset(d for d, key in _TRACED_KEY.items() if r.get(key)),
        reference_list=r.get("reference_list"),
        left_out=r.get("references_left_out") or 0,
        is_hub=bool(r.get("hub_skipped")),
        aliases=tuple(r.get("aliases") or ()),
    )


def _words_of(query: str) -> set[str]:
    """What a search looks for. The signs in "C++" and "C#" are a part of it."""
    words = unicodedata.normalize("NFKC", query).lower().split()
    return {word.strip(",.;:?!'\"()") for word in words}


def _came_in(r: _Node) -> tuple[int, bool, int]:
    """When this record came in, against others: the searches after a round come before
    the next one."""
    number, after = r.get("round") or 0, r.get("after_round")
    before = max(number - 1, 0) if after is None else after
    return before, number > 0, r.get("after_search") or 0


# What a paper says of its reference list: `Paper.reference_list` and `Paper.left_out`.
_ListNote = tuple["ListState | None", int]


def _list_note(r: _Record) -> _ListNote:
    return r.get("reference_list"), r.get("references_left_out") or 0


def _put_list_note(r: _Record, note: _ListNote) -> None:
    _ = r.pop("reference_list", None), r.pop("references_left_out", None)
    state, left_out = note
    if state:
        r["reference_list"] = state
    if left_out:
        r["references_left_out"] = left_out


def _put_part(r: _Record, part: Collection[str], other: _Record) -> None:
    """Let a node say in these fields what the other one does, and no more."""
    if other is not r:
        node = cast("dict[str, object]", cast("object", r))
        for name in part:
            _ = node.pop(name, None)
        node |= {name: said for name, said in other.items() if name in part}


def _of_one_work(notes: Iterable[_ListNote]) -> _ListNote:
    """What holds for a paper that was traced as several records. One list is enough to
    have looked at what it cites, and one that may turn up leaves it open."""
    best_first = (*_LISTS, None, "unanswered", "none")
    return min(notes, key=lambda note: best_first.index(note[0]), default=(None, 0))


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


def _as_set_aside(r: _Rule) -> SetAside:
    count = r.get("count") or 0
    stretch = None
    if "read_in_a_row" in r and "enough_in_a_row" in r:
        stretch = Stretch(
            r.get("counted_from") or IN_SURVEY,
            r["read_in_a_row"],
            r["enough_in_a_row"],
            left=count,
        )
    return SetAside(
        date=r.get("date") or "",
        count=count,
        reviewed=r.get("reviewed") or False,
        stretch=stretch,
        max_conn=r.get("max_conn"),
        unless_title=r.get("unless_title") or "",
    )


def _as_config(meta: _Meta) -> Config:
    rules = meta.get("facet_rules") or {}
    return Config(
        question=meta.get("question") or "",
        scope=meta.get("scope") or "",
        years=Years.read(meta.get("years") or ""),
        target=meta.get("target") or "",
        criteria=tuple(meta.get("criteria") or ()),
        fields={f["name"]: f.get("help") or "" for f in meta.get("fields") or []},
        facets={
            name: Facet(tuple(values), rules.get(name) or "")
            for name, values in (meta.get("facets") or {}).items()
        },
        threads={
            tid: Thread(t.get("name") or tid, t.get("sub") or "")
            for tid, t in (meta.get("threads") or {}).items()
        },
    )


def _as_wide_search(wide: _Wide, years: str) -> WideSearch:
    terms = Terms(*map(tuple, wide["terms"]))
    date, total, is_all = wide["date"], wide["total"], wide["is_all"]
    return WideSearch(terms, years, date, total, is_all, wide["back_to"])


def _as_said(config: Config) -> list[list[str]]:
    """What papers are judged against, the same in whatever order the criteria are."""
    return sorted([name, text] for name, text in config.aims)


def _parts(was: _Frame, now: _Frame) -> tuple[str, ...]:
    """What of question, scope, target and criteria is not the same in both."""
    old, new = was["aims"], now["aims"]
    lines = [line for line in old if line not in new]
    lines += [line for line in new if line not in old]
    changed = {"criteria" if name == "criterion" else name for name, _ in lines}
    parts = ("question", "scope", "target", "criteria")
    return tuple(part for part in parts if part in changed)


def _put_config(meta: _Meta, config: Config) -> None:
    """Record what `config` changes, and leave the rest as it is written: a key that
    is not there, and one that nobody here knows."""
    was = _as_config(meta)
    if "question" not in meta or config.question != was.question:
        meta["question"] = config.question
    if config.scope != was.scope:
        meta["scope"] = config.scope
    if config.years != was.years:
        meta["years"] = config.years.text
    if config.target != was.target:
        meta["target"] = config.target
    if config.criteria != was.criteria:
        meta["criteria"] = list(config.criteria)
    if [*config.fields.items()] != [*was.fields.items()]:
        rows = {f["name"]: f for f in meta.get("fields") or []}
        meta["fields"] = [
            {**rows.get(name, {}), "name": name, "help": help_text}
            for name, help_text in config.fields.items()
        ]
    if config.facets != was.facets:
        meta["facets"] = {n: list(f.values) for n, f in config.facets.items()}
        rules = dict(meta.get("facet_rules") or {})
        for name, facet in config.facets.items():
            if facet.rule or name in rules:
                rules[name] = facet.rule
        if rules:
            meta["facet_rules"] = rules
    if config.threads != was.threads:
        old = meta.get("threads") or {}
        meta["threads"] = {
            tid: old[tid] if t == was.threads.get(tid) else _thread_row(t, old.get(tid))
            for tid, t in config.threads.items()
        }


def _thread_row(t: Thread, old: _Thread | None) -> _Thread:
    return {**(old or {}), "name": t.name, "sub": t.sub}


# How the names of a list and of kept lines of `triage` begin. No id does so.
REST = "rest-"
_OF_A_PART = f"{REST}of-"  # as of the titles with some word, and not from the top
KEPT = "lines-"


# -- which papers are one work -----------------------------------------------
# Enough of an S2 id, 40 hexadecimal digits, to tell the papers of most surveys apart.
_SHORT = 8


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


def _is_better(r: _Record, other: _Record) -> bool:
    return _worth(_as_paper(r)) > _worth(_as_paper(other))


def _best_first(papers: Iterable[Paper]) -> tuple[Paper, ...]:
    """The records of one work, the one to go by first."""
    return tuple(sorted(papers, key=_worth, reverse=True))


# -- the order of papers that are not in the survey --------------------------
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


@dataclass
class _Contents:
    """What papers.jsonl, edges.jsonl and meta.json hold, to be changed in place."""

    papers: dict[str, _Record]
    citations: dict[Citation, _Edge]
    meta: _Meta
    # What `enter` finds a work by: its node by every id, and by every mark of it (see
    # `_identity`). Made when first needed, as that takes a look at every paper.
    _known: tuple[dict[str, str], dict[str, str]] | None = None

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

    def owner(self) -> dict[str, str]:
        """Every id a paper is known by, its own or an alias, to its node's id."""
        ids = {pid: pid for pid in self.papers}
        for pid, r in self.papers.items():
            for alias in r.get("aliases") or []:
                _ = ids.setdefault(alias, pid)
        return ids

    def grade(self, pid: str, grade: int) -> None:
        """Give a paper this grade. Every grade that someone or a rule gives comes
        through here."""
        r = self.papers[pid]
        r["grade"], r["graded_for"] = grade, self.frame
        if frames := self.meta.get("frames"):
            frames[-1]["is_used"] = True

    @property
    def last_drawn(self) -> int:
        """The last place of a paper that was read from the top of the frontier."""
        return max((r.get("drawn") or 0 for r in self.papers.values()), default=0)

    @property
    def frame(self) -> int:
        """The place in `frames` of what papers are judged against now."""
        return max(0, len(self.meta.get("frames") or []) - 1)

    def holds(self, place: int) -> bool:
        """Whether what was judged by the frame in this place still counts."""
        frames = self.meta.get("frames")
        return not frames or frames[place]["means"] == frames[-1]["means"]

    def queries_made(self) -> dict[int, _Search]:
        """The searches on record that were for a query, by their numbers."""
        searches = enumerate(self.meta.get("searches") or [], 1)
        return {number: s for number, s in searches if "wide" not in s}

    def wide_searches(self) -> list[_WideSearch]:
        """Those for the key terms. What the survey looked for is what the last one
        did, as it took the place of the others."""
        searches = self.meta.get("searches") or []
        return [cast("_WideSearch", s) for s in searches if "wide" in s]

    def unrecorded(self) -> list[str]:
        """The queries from before these were on record. They count as made for papers
        of any year, and at the start."""
        kept = self.meta.get("unrecorded_searches")
        if kept is not None:
            return kept
        made = {s["query"] for s in self.queries_made().values() if not s["is_again"]}
        return [q for q in self.meta.get("seed_queries") or [] if q not in made]

    def still_proves(self, search: _Search) -> bool:
        """Whether this search looked for what the survey is about now."""
        years = self.meta.get("years") or ""
        return (search.get("years") or "") == years and self.holds(search["made_for"])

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

    def give_way(self, via: str, nodes: Iterable[str], found: Collection[str]) -> int:
        """Let the wide search of `via`, which returned these nodes, take the place of
        those before. What they share is its own from now on, so that it stays when the
        same search leaves it out later. What only they brought goes, but for papers
        `found` some other way, that someone judged, sorted, named or looked up, or that
        have a citation. Returns how many went."""
        for node in nodes:
            r = self.papers[node]
            if (r.get("discovered_via") or "").startswith(_BY_TERMS):
                r["discovered_via"] = via
        owner, named = self.owner(), self.meta.get("must_include") or {}
        asked_for = [*named.values(), *(self.meta.get("looked_up") or [])]
        kept = {*found, *(owner.get(pid) for pid in asked_for if pid)}
        kept |= {pid for citation in self.citations for pid in citation}
        gone = [
            pid
            for pid, r in self.papers.items()
            if (r.get("discovered_via") or "").startswith(_BY_TERMS)
            and r.get("discovered_via") != via
            and not any(r.get(told) for told in _UNTRIAGED)
            and pid not in kept
        ]
        for pid in gone:
            del self.papers[pid]
        self._known = None
        return len(gone)

    def change_frame(
        self, was: Config, now: Config, date: str, *, reworded: bool
    ) -> None:
        """Put on record that papers are judged against something else from now on, if
        any has a grade already. What comes back means what it did before. `reworded`
        says that it means the same as what it takes the place of."""
        aims = _as_said(now)
        is_graded = any(r.get("grade") for r in self.papers.values())
        if not is_graded or aims == _as_said(was):
            return
        first: _Frame = {
            "date": "",
            "aims": _as_said(was),
            "means": 0,
            "is_used": True,
        }
        frames = self.meta.setdefault("frames", [first])
        before = next((f["means"] for f in frames if f["aims"] == aims), None)
        means = 1 + max(f["means"] for f in frames) if before is None else before
        if reworded:
            means = frames[-1]["means"]
            for frame in frames:
                if frame["means"] == before:
                    frame["means"] = means
        frames.append({"date": date, "aims": aims, "means": means, "is_used": False})

    def progress(self) -> _Partial:
        """The ledger of the round in progress."""
        return self.meta.get("trace_partial") or {
            "finished": {},
            "edges": 0,
        }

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

    def _index(self) -> tuple[dict[str, str], dict[str, str]]:
        """The node of each id, and of all else that tells a work (`_identity`)."""
        if self._known is None:
            holder: dict[str, str] = {}
            for pid, r in self.papers.items():
                for key in _identity(_as_paper(r)):
                    _ = holder.setdefault(key, pid)
            self._known = self.owner(), holder
        return self._known

    def holder_of(self, pid: str) -> str | None:
        """The node that goes by this id now, in the midst of a change."""
        return self._index()[0].get(pid)

    def node_of(self, found: S2Paper) -> str | None:
        """The node of the work that this is a record of, or None if it is not here."""
        owner, holder = self._index()
        p = _as_paper(_s2_part(found))
        same = (node for key in _identity(p) if (node := holder.get(key)))
        return owner.get(p.id) or next(same, None)

    def enter(
        self, found: Iterable[S2Paper], origin: Mapping[str, object]
    ) -> tuple[list[str], int]:
        """Add papers, or refresh the S2 part of those already here. Of two records of a
        work the better becomes the node, whichever came first, and the other an alias
        of it. `origin` is what a new node says of how it got here. Returns the node of
        each record, and how many are new."""
        nodes: list[str] = []
        new = 0
        for p in found:
            fresh = _s2_part(p)
            pid = p["paperId"]
            node = self.node_of(p)
            owner, holder = self._index()
            is_known = pid in owner
            if node and (is_known or not _is_better(fresh, self.papers[node])):
                self._refresh(node, pid, fresh)
            else:
                row = {**fresh, **_UNTRIAGED, **origin}
                self.papers[pid] = cast("_Record", cast("object", row))
                if node:
                    self.fold(pid, [node])
                    owner, holder = self._index()
                else:
                    new += 1
                node = pid
            r = self.papers[node]
            if not is_known and pid != node:
                r["aliases"] = [*(r.get("aliases") or []), pid]
            if "publicationDate" in fresh:
                _was_asked(r, pid)
            elif not is_known:  # an answer from before S2 was asked for it
                r["undated"] = [*(r.get("undated") or []), pid]
            owner[pid] = node
            for key in _identity(_as_paper(fresh)):
                _ = holder.setdefault(key, node)
            nodes.append(node)
        owner, _ = self._index()
        return [owner[node] for node in nodes], new

    def _standing(self, r: _Record) -> tuple[bool, bool, int, int]:
        """What makes the grade of one record of a work count and not that of another:
        that there is one, that it still holds, and that it is higher. Last its place in
        `frames`, which goes with it."""
        grade, place = r.get("grade") or 0, r.get("graded_for") or 0
        return grade > 0, self.holds(place), grade, place

    def _refresh(self, node: str, pid: str, sent: _Dates) -> None:
        """Take in what a record of the work says: all of it when the node goes by its
        id, and else only its date. A date that was known before stays known: the work
        was out by then, though S2 may give the day of the print now."""
        r = self.papers[node]
        known = in_order([*_dates(r), *_dates(sent)])
        if node == pid:
            r.update(cast("_Record", sent))
        if any(date != _own_date(r) for date in known):
            r["dates"] = list(known)

    def add_dates(self, dates: Mapping[str, str | None]) -> None:
        """Note what S2 says of the date of each of these records, None for nothing."""
        owner = self.owner()
        for pid, date in dates.items():
            if node := owner.get(pid):
                self._refresh(node, pid, {"publicationDate": date})
                _was_asked(self.papers[node], pid)

    def fold(self, keep: str, drops: Collection[str]) -> None:
        """Make `drops` aliases of `keep`, which takes over the highest grade, the
        deepest reading and every citation. The grade that a rule gave to a paper nobody
        had read does not count once someone has read a record of the work, and one in
        doubt not when another holds. Only what `keep` was traced for itself counts as
        traced, as S2 was asked for the citations of the others alone."""
        k = self.papers[keep]
        aliases = dict.fromkeys(k.get("aliases") or [])
        records = [k, *(self.papers[pid] for pid in drops)]
        read = [r for r in records if r.get("pass")]
        *_, grade, place = max(map(self._standing, read or records))
        k["grade"], k["graded_for"] = grade or None, place
        for pid in drops:
            r = self.papers.pop(pid)
            self._refresh(keep, pid, r)
            k["pass"] = max(k.get("pass") or 0, r.get("pass") or 0)
            k["thread"] = k.get("thread") or r.get("thread")
            aliases |= dict.fromkeys([pid, *(r.get("aliases") or [])])
        if undated := [pid for r in records for pid in r.get("undated") or []]:
            k["undated"] = undated
        # A list may have come through a record that was folded into one of these.
        lists = [
            _list_note(r)
            for r in records
            if r.get("traced_back") or r.get("reference_list")
        ]
        _put_list_note(k, _of_one_work(lists))
        # The work came in with its first record, and any may have been found since.
        # Of two of one step that is the one which was dropped, as a better record may
        # take over the moment it is found.
        first = min([*records[1:], k], key=_came_in)
        _put_part(k, _Origin.__annotations__, first)
        # The last draw of it, so that the row since then is never too long. The place
        # of the one before stays empty. If there is none, it came with the last one.
        draw = max(
            records, key=lambda r: (r.get("drawn") or 0, r.get("after_drawn") or 0)
        )
        _put_part(k, _Draw.__annotations__, draw)
        if any(r.get("by_query") for r in records):
            k["by_query"] = True
        if last := max(r.get("last_search") or 0 for r in records):
            k["last_search"] = last
        k["aliases"] = [pid for pid in aliases if pid != keep]
        self._known = None
        self.move_citations(dict.fromkeys(drops, keep))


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
        self._contents: _Contents = _Contents({}, {}, {})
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
        with survey._change() as c:
            _ = c.meta.setdefault("created", world.today())
            was = _as_config(c.meta)
            config = revise(was)
            _put_config(c.meta, config)
            c.change_frame(was, config, world.today(), reworded=reworded)
            _ = c.meta.setdefault("traces", [])
        return survey

    # -- reading
    @property
    def config(self) -> Config:
        return _as_config(self._contents.meta)

    @property
    def papers(self) -> Mapping[str, Paper]:
        """Every paper by its id."""
        return self._papers

    @property
    def citations(self) -> Collection[Citation]:
        return self._contents.citations.keys()

    @property
    def frontier(self) -> list[Paper]:
        """Papers that wait for a grade: the edge of the known."""
        return [p for p in self.inside if p.grade is None]

    @property
    def outside(self) -> list[Paper]:
        """Papers from outside the years of the survey, but for those that the user
        named. They are no part of it and wait for no grade. One that has a grade keeps
        it, and it counts again when the years change."""
        return [p for p in self._papers.values() if self.is_outside(p)]

    def is_outside(self, paper: Paper) -> bool:
        """Whether it is one of `outside`."""
        return paper.id in self._outside

    def is_ahead(self, paper: Paper) -> bool:
        """Whether its date is still to come. S2 gives an article that can be read
        already the date of the issue that will print it."""
        date = paper.date
        return date > self._world.today()[: len(date)]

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
    def frame_changes(self) -> list[FrameChange]:
        """The changes of the frame since the first grade, the first one first. What
        nobody gave a grade for before it changed again counts as never said."""
        frames = self._contents.meta.get("frames") or []
        given_for = Counter(p.graded_for for p in self.graded(1))
        doubted = Counter(p.graded_for for p in self.to_regrade)
        last = len(frames) - 1
        used = [n for n, frame in enumerate(frames) if frame["is_used"] or n == last]
        return [
            FrameChange(
                # Since when it was said, though something else came in between.
                date=next(
                    f["date"]
                    for f in frames[was + 1 : now + 1]
                    if f["aims"] == frames[now]["aims"]
                ),
                parts=_parts(frames[was], frames[now]),
                older_grades=sum(given_for[n] for n in range(now)),
                in_doubt=sum(doubted[n] for n in range(now)),
            )
            for was, now in pairwise(used)
            if frames[was]["aims"] != frames[now]["aims"]
        ]

    @property
    def to_regrade(self) -> list[Paper]:
        """The papers whose grade was given for a frame that means something else than
        the present one. Folders from before this was on record have none until their
        frame changes."""
        return [p for p in self.graded(1) if not self._contents.holds(p.graded_for)]

    def hold_grades(self) -> None:
        """Say that every grade given so far holds for the present frame."""
        with self._change() as c:
            frames = c.meta.get("frames") or []
            doubted = {frames[p.graded_for]["means"] for p in self.to_regrade}
            for frame in frames:
                if frame["means"] in doubted:
                    frame["means"] = frames[-1]["means"]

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

    # -- triage
    def remember_list(self, papers: Sequence[Paper], *, from_the_top: bool) -> str:
        """Keep a list of the frontier that was shown. Returns the name that `listed`
        takes, or "" in a folder that nobody may write to. The name comes from what is
        on the list, so that only who saw its end can know it, and it means that list
        for good. A list is not `from_the_top` when it passes papers over."""
        try:
            kind = REST if from_the_top else _OF_A_PART
            return self._keep(kind, [p.id for p in papers])
        except OSError:
            return ""

    def listed(self, name: str) -> list[Paper]:
        """The papers of the list with this name that have no grade yet. Raises
        SurveyError when no list had it."""
        kept = self._kept(name)
        if kept is None:
            msg = f"no list ended with {name!r}: list again"
            raise SurveyError(msg)
        waiting = {p.id for p in self.frontier}
        papers = {p.id: p for pid in kept if (p := self.get(pid))}
        return [p for pid, p in papers.items() if pid in waiting]

    def keep_lines(self, lines: Sequence[str], to_mend: int) -> str:
        """Keep lines that came with some that are still `to_mend`. Returns the name
        that `kept_lines` takes, which means these for good."""
        return self._keep(KEPT, [str(to_mend), *lines])

    def kept_lines(self, name: str) -> tuple[list[str], int]:
        """The lines with this name, and how many others were to mend. Raises
        SurveyError when there are none."""
        kept = self._kept(name)
        if kept is None:
            msg = f"no lines were kept as {name!r}: send them all"
            raise SurveyError(msg)
        to_mend, *lines = kept
        return lines, int(to_mend)

    def _keep(self, kind: str, texts: Sequence[str]) -> str:
        written = json.dumps(texts)
        name = kind + hashlib.sha256(written.encode()).hexdigest()[:_SHORT]
        save_text(self.files.cache / name, written)
        return name

    def _kept(self, name: str) -> list[str] | None:
        kinds = f"{REST}|{_OF_A_PART}|{KEPT}"
        if not re.fullmatch(rf"({kinds})\w+", name):  # so it is no path
            return None
        return cast("list[str] | None", saved_json(self.files.cache / name))

    def triage(self, judgements: Iterable[tuple[str, Triage]]) -> int:
        """Record judgements of papers, by id, one after the other. Returns how many
        papers changed."""
        with self._change() as c:
            judged: set[str] = set()
            for pid, t in judgements:
                r = self._node(c, pid)
                judged.add(r["paperId"])
                if t.grade is not None:
                    c.grade(r["paperId"], t.grade)
                    r["pass"] = max(r.get("pass") or 0, 1)
                if t.reading_pass is not None:
                    r["pass"] = t.reading_pass
                if t.thread is not None:
                    r["thread"] = t.thread
            now = {pid: _as_paper(c.papers[pid]) for pid in judged}
            self._draw(c, {pid for pid, p in now.items() if p.grade is not None})
            return sum(paper != self._papers[pid] for pid, paper in now.items())

    def _draw(self, c: _Contents, graded: Collection[str]) -> None:
        """Note which of these papers were read from the top of the frontier: those up
        to the first that was passed over. What lies below it says nothing of the rest,
        when the rest holds one that looked better. Those that are never set aside may
        be passed over, and are no part of the list that this is about.

        One that no list showed from the top was found in another way, as by a word of
        its title. So it was not drawn blindly, even if it is the next one."""
        rest = {p.id for p in self._rest()}
        if rest.isdisjoint(graded):
            return
        listed = self._listed_from_the_top()
        place = c.last_drawn
        for pid in (p.id for p in self.by_promise(self.frontier) if p.id in rest):
            if pid not in graded:
                break
            if pid in listed:
                place += 1
                c.papers[pid]["drawn"], c.papers[pid]["drawn_for"] = place, c.frame

    def _listed_from_the_top(self) -> set[str]:
        """The papers on any list that `remember_list` was given as from the top."""
        names = (path.name for path in self.files.cache.glob(f"{REST}*"))
        lists = (self._kept(n) or [] for n in names if not n.startswith(_OF_A_PART))
        return {p.id for pids in lists for pid in pids if (p := self.get(pid))}

    @property
    def stretch(self) -> Stretch:
        """How far the reading has come towards leaving the rest of the frontier
        unread. It goes by the papers read from the top of the same list for the same
        question. So those that were read before one of the rest came in do not count,
        and a paper that was judged out of turn is none of them, whatever its grade.

        What the reading must not miss are the papers worth tracing, so a paper that is
        only cited ends no row of these. But a survey with few of them can tell little
        by them, and nearly all would have to be read. There the row without any paper
        of the survey is enough sooner. This gives the row that is closer to its end."""
        c, rest = self._contents, self._rest()
        since = max((c.papers[p.id].get("after_drawn") or 0 for p in rest), default=0)
        drawn: list[tuple[int, Paper]] = []
        for p in self.inside:
            r = c.papers[p.id]
            place = r.get("drawn") or 0
            was_there = (r.get("after_drawn") or 0) <= since < place
            if was_there and c.holds(r.get("drawn_for") or 0):
                drawn.append((place, p))
        drawn.sort(key=lambda draw: -draw[0])
        left = len(rest)

        def since_one_of(lowest: int) -> Stretch:
            found = (n for n, (_, p) in enumerate(drawn) if (p.grade or 0) >= lowest)
            read = next(found, len(drawn))
            needed = enough(len(self.graded(lowest)), unread=read + left)
            return Stretch(lowest, read, needed, left)

        rows = map(since_one_of, (TO_TRACE, IN_SURVEY))
        return min(rows, key=lambda row: row.enough - row.read)

    def _rest(self) -> list[Paper]:
        """What of the frontier may be set aside."""
        named = {p.id for p in self.must_include.values() if p}
        return [p for p in self.frontier if not p.reading_pass and p.id not in named]

    def set_aside(self, *, reviewed: bool = False, early: bool = False) -> SetAside:
        """Give the lowest grade to what is left of the frontier, and put on record what
        that rests on. The papers that the user named stay, and so do those that someone
        has read. `reviewed` says that someone read the titles first, which is pass 1.
        Else the papers stay at pass 0, and it takes a `stretch` that is enough, or it
        raises SurveyError; `early` does not ask for one."""
        with self._change() as c:
            rest, stretch = self._rest(), self.stretch
            if rest and not (reviewed or early or stretch.is_enough):
                lists = next_step("lists them", "show", self.dir, "frontier")
                msg = f"nothing set aside: read on, as {stretch.so_far}\n{lists}"
                raise SurveyError(msg)
            for p in rest:
                c.grade(p.id, _SET_ASIDE)
                c.papers[p.id]["pass"] = int(reviewed)
            rule: _Rule = {
                "date": self._world.today(),
                "count": len(rest),
                "reviewed": reviewed,
                "read_in_a_row": stretch.read,
                "enough_in_a_row": stretch.enough,
                "counted_from": stretch.lowest,
            }
            if rest:
                c.meta.setdefault("auto_rules", []).append(rule)
        return _as_set_aside(rule)

    @property
    def set_asides(self) -> list[SetAside]:
        """What `set_aside` did so far."""
        return [_as_set_aside(r) for r in self._contents.meta.get("auto_rules") or []]

    @property
    def is_cut_short(self) -> bool:
        """Whether papers are unread that were set aside early. Which of several rules
        left a paper unread is not on record, so in doubt it was that one."""
        is_early = any(rule.is_early for rule in self.set_asides)
        return is_early and any(p.is_set_aside_unread for p in self.inside)

    # -- seeding
    @property
    def queries(self) -> Collection[str]:
        """The queries that were made."""
        return self._contents.meta.get("seed_queries") or []

    def add_search(
        self, query: str, found: Sequence[S2Paper], limit: int, years: Years
    ) -> int:
        """Enter the results of a seed query, the best first, for up to `limit` papers
        of these years, as those of the survey may have changed since S2 was asked.
        Returns how many papers are new. A search of the same words, in any order, looks
        only at those past its old limit, unless the papers are judged against something
        else by now, or the years are others. One from before searches were on record
        looks nowhere new unless it is for some years, as nobody knows its limit."""
        with self._change() as c:
            queries = c.meta.setdefault("seed_queries", [])
            searches = c.meta.setdefault("searches", [])
            words, asked_for = _words_of(query), years.text
            looked_at = max(
                (
                    s["limit"]
                    for s in c.queries_made().values()
                    if _words_of(s["query"]) == words
                    and (s.get("years") or "") == asked_for
                    and c.holds(s["made_for"])
                ),
                default=0,
            )
            is_known = words in map(_words_of, queries)
            unrecorded = c.meta["unrecorded_searches"] = c.unrecorded()
            if not asked_for and words in map(_words_of, unrecorded):
                looked_at = limit
            is_again = looked_at >= limit
            made: _Search = {
                "query": query,
                "limit": limit,
                "years": asked_for,
                "made_for": c.frame,
                "after_round": len(c.meta.get("traces") or []),
                "is_again": is_again,
            }
            searches.append(made)
            nodes, new = c.enter(found, self._origin("seed", f"{_BY_QUERY}{query}", 0))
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
        with self._change() as c:
            searches = c.meta.setdefault("searches", [])
            earlier = c.wide_searches()
            last = next((s for s in earlier[-1:] if c.still_proves(s)), None)
            is_again = not papers or any(s["wide"]["total"] for s in earlier)
            by_queries = c.found_by_queries()
            made: _WideSearch = {
                "query": terms.text,
                "limit": len(papers),
                "years": years.text,
                "made_for": c.frame,
                "after_round": len(c.meta.get("traces") or []),
                "is_again": is_again,
                "wide": wide,
            }
            searches.append(made)
            via = f"{_BY_TERMS}{terms.text}"
            nodes, new = c.enter(papers, self._origin("seed", via, 0))
            taken_back = c.give_way(via, nodes, by_queries) if papers else 0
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
        these = map(c.node_of, (*found.most_cited, *found.newest))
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
        return wide if wide.date != self._world.today() else None

    def add_named(self, records: Mapping[str, S2Paper | None]) -> int:
        """Enter papers the user named as must-includes, by what the user called them;
        None for one that S2 does not have. Returns how many papers are new."""
        total = 0
        with self._change() as c:
            named = c.meta.setdefault("must_include", {})
            for ident, found in records.items():
                origin = self._origin("seed", f"id:{ident}", 0)
                nodes, new = c.enter([found] if found else [], origin)
                named[ident] = nodes[0] if nodes else None
                total += new
        return total

    def add_titled(self, title: str, found: S2Paper) -> int:
        """Enter a paper that was looked up by its title, as when another one names it.
        That is no search, and nobody asked for it to be in. Returns how many papers are
        new."""
        with self._change() as c:
            _, new = c.enter([found], self._origin("seed", f"title:{title}", 0))
        return new

    def note_looked_up(self, paper: Paper) -> None:
        """Put on record that someone asked for this paper by its title, whatever
        brought it first. So it stays when other terms take the place of those that
        brought it."""
        if paper.id not in (self._contents.meta.get("looked_up") or []):
            with self._change() as c:
                c.meta.setdefault("looked_up", []).append(paper.id)

    @property
    def undated(self) -> list[str]:
        """The ids of the records that S2 was not asked the date of, as an older version
        entered them. Those folded into a paper are among them."""
        nodes = self._contents.papers.values()
        return [pid for r in nodes for pid in r.get("undated") or []]

    def add_dates(self, dates: Mapping[str, str | None]) -> None:
        """Enter what S2 says of the date of these records, None for nothing."""
        with self._change() as c:
            c.add_dates(dates)

    def _origin(self, role: str, via: str, number: int) -> _Origin:
        """What a node says of how it got here."""
        return {
            "role": role,
            "discovered_via": via,
            "round": number,
            "after_round": len(self._contents.meta.get("traces") or []),
            "after_search": len(self._contents.meta.get("searches") or []),
            "added": self._world.today(),
        }

    @property
    def must_include(self) -> dict[str, Paper | None]:
        """The papers the user named, by the id given; None for one S2 lacks."""
        named = self._contents.meta.get("must_include") or {}
        return {ident: self.get(pid) if pid else None for ident, pid in named.items()}

    # -- tracing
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
            number=len(self._contents.meta.get("traces") or []) + 1,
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
        with self._change() as c:
            for answer in answers:
                self._add_trace(c, answer, picked=picked)

    def _add_trace(self, c: _Contents, answer: Answer, *, picked: bool) -> None:
        r = self._node(c, answer.source)
        node = r["paperId"]
        direction = answer.direction
        again = bool(r.get(_TRACED_KEY[direction]))
        via = "ref_of" if direction == "backward" else "cited_by"
        if answer.reference_list != "S2":
            via = f"{answer.reference_list.lower()}_{via}"
        origin = self._origin(direction, f"{via}:{node}", self.open_round.number)
        others, new = c.enter(answer.found, origin)
        r = self._node(c, node)  # among them may be a better record of it
        node = r["paperId"]
        if node == answer.source:  # and S2 was asked about this record
            r[_TRACED_KEY[direction]] = True
        held = (self._node(c, pid)["paperId"] for pid in answer.held)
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
        c.meta["trace_partial"] = progress

    @staticmethod
    def _note_list(c: _Contents, r: _Record, answer: Answer, *, again: bool) -> None:
        """Let a paper say what came of its reference list. One that turned up stays,
        whatever a later trace gives."""
        was = _list_note(r)
        now: _ListNote = answer.reference_list, answer.left_out
        if again and was[0] is None and now[0] != "S2" and c.meta.get("unlisted"):
            # Then it is one of these, as S2 gives the answer that it gave before.
            c.meta["unlisted"] = c.meta.get("unlisted", 0) - 1
        if was[0] and answer.source != r["paperId"]:
            # It was asked for as a paper of its own, and folded into this one since.
            now = _of_one_work([was, now])
        if was[0] not in _LISTS or now[0] in _LISTS:
            _put_list_note(r, now)

    def skip_hubs(self, sources: Iterable[str]) -> None:
        """Mark papers too widely cited to trace from, so that they do not count as
        waiting to be traced."""
        with self._change() as c:
            for source in sources:
                r = self._node(c, source)
                r["hub_skipped"] = r.get("citationCount") or 0

    def close_round(self, *, skipped: int, hubs: int) -> OpenRound:
        """End the round and return what it came to. It goes on record if it is news.
        The counts are of the papers passed over, as already traced or as hubs."""
        with self._change() as c:
            done = self.open_round
            _ = c.meta.pop("trace_partial", None)
            if done.is_news:
                row = _as_trace(done, skipped, hubs)
                c.meta.setdefault("traces", []).append(row)
        return done

    @property
    def steps(self) -> list[Step]:
        """What the search for papers did so far, in order: the first searches, each
        round on record, and what was searched for or named between two of them.

        What came in before its step was on record counts as from before the rounds."""
        meta = self._contents.meta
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
    def unlisted(self) -> int:
        """How many of the traced papers S2 had no reference list for when an older
        version traced them, which did not ask Crossref. They are among those whose
        `reference_list` is None."""
        silent = sum(
            "backward" in p.traced and p.reference_list is None
            for p in self._papers.values()
        )
        return min(self._contents.meta.get("unlisted", 0), silent)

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
            if c.holds(made_for) and _words_of(query) not in done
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
        searches = self._contents.meta.get("searches") or []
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

    # -- duplicates
    #
    # Entering a paper folds the duplicates it can prove. These are for the rest:
    # nodes older than that check, and records whose titles or ids differ.
    def duplicates(self) -> list[Duplicates]:
        """The works that the survey holds as several papers, which share an arXiv id, a
        DOI, or a title and its first author, or its year and any author: each two, or
        each with a third. The reason is what the first of them share. Papers that are
        known to be apart share nothing."""
        holders: dict[str, dict[Paper, None]] = {}
        for p in self._papers.values():
            for key in _identity(p):
                holders.setdefault(key, {})[p] = None
        apart = self._apart()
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
        groups.update(self._apart())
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
        for p in self._papers.values():
            if own := _own_name(p):
                named.setdefault(own, []).append(p)
        for same in named.values():
            add("one name and first author", same)
        titles = {
            pid: title
            for pid, p in self._papers.items()
            if len(title := normal_title(p.title)) >= TELLING_TITLE
        }
        words: dict[str, set[str]] = {
            pid: set(re.findall(r"[^\W_]+", self._papers[pid].title.lower()))
            for pid in titles
        }
        having: dict[str, list[str]] = {}
        for pid in titles:
            for word in words[pid]:
                having.setdefault(word, []).append(pid)
        years = {pid: years_in(self._papers[pid].dates) for pid in titles}
        authors = {pid: _first_author(self._papers[pid]) for pid in titles}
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
            pair = self._papers[a], self._papers[b]
            ours, theirs = map(_surnames, pair)
            is_other = ours and theirs and set(ours).isdisjoint(theirs)
            others = ", but no author in common" if is_other else ""
            add(f"titles {ratio:.3f} alike{others}", pair)
        for a, b in inside:
            add("one title is in the other", (self._papers[a], self._papers[b]))
        return out

    def _apart(self) -> list[frozenset[Paper]]:
        return [
            frozenset(p for pid in ids if (p := self.get(pid)))
            for ids in self._contents.meta.get("apart") or []
        ]

    def keep_apart(self, papers: Iterable[Paper]) -> None:
        """Note that these are works of their own, however alike. With a record that
        comes later they may be a group again."""
        with self._change() as c:
            c.meta.setdefault("apart", []).append([p.id for p in papers])

    def merge(self, keep: str, drops: Iterable[str]) -> None:
        """Fold papers into `keep`, by id: their ids become its aliases, and it
        takes over the highest grade, the deepest reading and every citation. The grade
        of a rule does not count once someone has read one of them, and one in doubt not
        when another holds. Notes of the dropped papers are left alone."""
        with self._change() as c:
            into = self._node(c, keep)["paperId"]
            gone = dict.fromkeys(self._node(c, pid)["paperId"] for pid in drops)
            _ = gone.pop(into, None)
            c.fold(into, gone)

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
        records = cast("Iterator[_Record]", _rows(text.get(_PAPERS, "")))
        edges = cast("Iterator[_Edge]", _rows(text.get(_EDGES, "")))
        self._contents = _Contents(
            papers={r["paperId"]: _dated(_graded(r)) for r in records},
            citations={(e["src"], e["dst"]): e for e in edges},
            meta=cast("_Meta", json.loads(text.get(_META, "{}"))),
        )
        meta = self._contents.meta
        if "unlisted" not in meta and (unlisted := _count_unlisted(meta)):
            meta["unlisted"] = unlisted
        self._show()
        # A folder may still cite a work under an id since folded into another.
        self._contents.move_citations(self._owner)
        return text

    def _show(self) -> None:
        """Let readers see the contents."""
        self._papers = {pid: _as_paper(r) for pid, r in self._contents.papers.items()}
        self._owner = self._contents.owner()
        years = self.config.years
        named = {p.id for p in self.must_include.values() if p}
        self._outside = frozenset(
            pid
            for pid, p in self._papers.items()
            if pid not in named and not years.take(p.dates)
        )
        self._starts = Counter(pid[:_SHORT] for pid in self._owner)

    def _node(self, c: _Contents, pid: str) -> _Record:
        """The record to change for a paper that goes by this id."""
        node = c.holder_of(pid)
        if node is None:
            msg = f"no paper of the survey has the id {pid!r}"
            raise SurveyError(msg)
        return c.papers[node]

    @contextmanager
    def _change(self) -> Generator[_Contents]:
        """The one way to write: change the contents given, and they are saved at
        the end of the block, unless it raised. Inside the block `papers` and what
        builds on it show the folder as it was at the start."""
        with self._lock():
            self._move_staged()
            before = self._load()
            rest = {pid for p in self._rest() for pid in (p.id, *p.aliases)}
            try:
                yield self._contents
                self._show()
                if last_drawn := self._contents.last_drawn:
                    for p in self._rest():
                        # A work may go by another of its records now.
                        if rest.isdisjoint((p.id, *p.aliases)):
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
