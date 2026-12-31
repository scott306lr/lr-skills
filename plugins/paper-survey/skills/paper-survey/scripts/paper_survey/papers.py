"""A paper of a survey, and the line of papers.jsonl that holds it.

Callers read a `Paper`. A module that changes a survey also reads and writes the line
itself, a `Record`. All that a line may say is told here, whichever module goes by it,
as `join` has to settle for each field what holds when two papers turn out to be one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypedDict, cast

from paper_survey.dates import in_order

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

    from paper_survey.s2 import S2Paper

# How much a paper matters to the question: 5 answers it, 1 is off topic. From IN_SURVEY
# a paper is in the survey, and from TO_TRACE its citations are followed.
GRADES = range(1, 6)
IN_SURVEY = 3
TO_TRACE = 4
LISTED = 50  # how many papers a list shows unless told otherwise
PASSES = range(4)  # 0 is unread, and 1 has its title or abstract read
DEEP_READ = 2
Direction = Literal["backward", "forward"]
DIRECTIONS: tuple[Direction, ...] = ("backward", "forward")
# Who had the reference list of a paper, or "none" when nobody has it, or "unanswered"
# when S2 has none and one who may have it did not answer.
ListState = Literal["S2", "Crossref", "arXiv", "unanswered", "none"]
BESIDE_S2: tuple[ListState, ...] = ("Crossref", "arXiv")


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
    grade: int | None  # one of GRADES, or None until someone judges it
    graded_for: int  # a place in `Frames`: ask `Survey.to_regrade`
    reading_pass: int  # the deepest so far, one of PASSES
    thread: str  # id of a sub-thread in Config.threads
    # How it got here: "search:QUERY", "terms:TERMS", "id:ID", "title:TITLE",
    # "ref_of:PAPER", "cited_by:PAPER"...
    found_via: str
    round: int | None  # the trace round that found it (0 = seeded)
    traced: frozenset[Direction]
    # None when it was not traced backward, or when that is not on record. It is of
    # the work: another of its records may have been traced, and not this one.
    reference_list: ListState | None
    left_out: int  # entries of that list that led to no paper
    is_hub: bool  # a trace passed over it because too many papers cite it
    aliases: tuple[str, ...]  # other S2 ids of the same work, folded into this node

    @property
    def date(self) -> str:
        """When the work first came out, "" when nobody knows. What could be read as a
        preprint before is not new when it is in print."""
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
        return next(iter(self.addresses.values()), "")

    @property
    def is_set_aside_unread(self) -> bool:
        """Whether a rule gave it its grade, the lowest, and nobody has read even its
        title. Such a grade says what became of the paper, not what it is about."""
        return self.grade is not None and self.reading_pass == 0

    @property
    def about(self) -> str:
        return " ".join((self.abstract or self.tldr).split())

    def title_has(self, words: Iterable[str]) -> bool:
        title = self.title.lower()
        return any(word.lower() in title for word in words)


# Not a class, since `pass` is a keyword.
_Node = TypedDict(
    "_Node",
    {
        "paperId": str,
        "title": "str | None",
        "authors": "list[str] | None",
        "venue": "str | None",
        "citationCount": "int | None",
        "referenceCount": "int | None",
        "influentialCitationCount": "int | None",
        "externalIds": "dict[str, str] | None",
        "url": "str | None",
        "abstract": "str | None",
        "tldr": "dict[str, str] | None",
        "grade": "int | None",
        "graded_for": int,  # the place in `Frames`, or the first when it is not there
        "pass": "int | None",
        "thread": "str | None",
        "last_search": "int | None",  # the last search on record that returned it
        "by_query": "bool | None",
        "traced_back": "bool | None",
        "traced_fwd": "bool | None",
        "reference_list": "ListState | None",
        "references_left_out": "int | None",
        "hub_skipped": "int | None",
        "aliases": "list[str] | None",
    },
)


class _Dates(TypedDict, total=False):
    year: int | None
    publicationDate: str | None
    dates: list[str]  # all that are known, when that is not just this one
    undated: list[str]  # the ids, own or alias, that S2 was not asked the date of


class Origin(TypedDict, total=False):
    role: str
    discovered_via: str
    round: int
    after_round: int  # how many rounds were on record
    after_search: int  # and how many searches
    added: str


class _Draw(TypedDict, total=False):
    """What a node says of being read from the top of the frontier, for reading.py. All
    three go together: the draw says something of the papers that came on it no later.
    """

    drawn: int  # its place, from 1, among the papers read so
    drawn_for: int  # the place in `Frames`, as in `graded_for`, of what for
    after_drawn: int  # the last `drawn` when it came on the frontier, if there was one


class Record(_Node, _Dates, Origin, _Draw):
    """A line of papers.jsonl. Some lack fields, so read any but paperId with .get()."""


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
UNTRIAGED = {"grade": None, "pass": 0, "thread": None}
TRACED: dict[Direction, Literal["traced_back", "traced_fwd"]] = {
    "backward": "traced_back",
    "forward": "traced_fwd",
}
# The DOI that arXiv gives to every paper it has, which holds the arXiv id.
_ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(.+)", re.IGNORECASE)


def from_s2(p: S2Paper) -> Record:
    sent = cast("dict[str, object]", cast("object", p))
    kept = {k: sent[k] for k in _S2_KEYS if k in sent}
    kept["authors"] = [a.get("name") or "" for a in p.get("authors") or []]
    return cast("Record", cast("object", {"paperId": p["paperId"], **kept}))


def as_paper(r: Record) -> Paper:
    ids = r.get("externalIds") or {}
    doi = str(ids.get("DOI") or "")
    # Some records of S2 have the arXiv id in their DOI alone.
    by_doi = _ARXIV_DOI.fullmatch(doi)
    return Paper(
        id=r["paperId"],
        title=r.get("title") or "",
        dates=_dates(r),
        authors=tuple(r.get("authors") or ()),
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
        traced=frozenset(d for d, key in TRACED.items() if r.get(key)),
        reference_list=r.get("reference_list"),
        left_out=r.get("references_left_out") or 0,
        is_hub=bool(r.get("hub_skipped")),
        aliases=tuple(r.get("aliases") or ()),
    )


def _own_date(r: _Dates) -> str:
    return r.get("publicationDate") or str(r.get("year") or "")


def _dates(r: _Dates) -> tuple[str, ...]:
    return in_order([_own_date(r), *(r.get("dates") or [])])


def refresh(r: Record, pid: str, sent: _Dates) -> None:
    """Take in what a record of the work says, by its id: all of it when the node goes
    by that, and else only its date. A date that was known before stays known: the work
    was out by then, though S2 may give the day of the print now."""
    known = in_order([*_dates(r), *_dates(sent)])
    if r["paperId"] == pid:
        r.update(cast("Record", sent))
    if any(date != _own_date(r) for date in known):
        r["dates"] = list(known)


def note_dated(r: Record, pid: str) -> None:
    left = [other for other in r.get("undated") or [] if other != pid]
    _ = r.pop("undated", None)
    if left:
        r["undated"] = left


_HAD_LIST: tuple[ListState, ...] = ("S2", *BESIDE_S2)
_ListNote = tuple["ListState | None", int]  # `Paper.reference_list`, `Paper.left_out`


def _list_note(r: Record) -> _ListNote:
    return r.get("reference_list"), r.get("references_left_out") or 0


def _put_list_note(r: Record, note: _ListNote) -> None:
    _ = r.pop("reference_list", None), r.pop("references_left_out", None)
    state, left_out = note
    if state:
        r["reference_list"] = state
    if left_out:
        r["references_left_out"] = left_out


def _of_one_work(notes: Iterable[_ListNote]) -> _ListNote:
    """What holds for a paper that was traced as several records. One list is enough to
    have looked at what it cites, and one that may turn up leaves it open."""
    best_first = (*_HAD_LIST, None, "unanswered", "none")
    return min(notes, key=lambda note: best_first.index(note[0]), default=(None, 0))


def note_list(r: Record, asked_as: str, state: ListState, left_out: int) -> None:
    """Let a paper say what came of its reference list, which was asked for by this id.
    One that turned up stays, whatever a later trace gives."""
    was = _list_note(r)
    now: _ListNote = state, left_out
    if was[0] and asked_as != r["paperId"]:
        # It was asked for as a paper of its own, and folded into this one since.
        now = _of_one_work([was, now])
    if was[0] not in _HAD_LIST or now[0] in _HAD_LIST:
        _put_list_note(r, now)


def join(keep: Record, others: Sequence[Record], holds: Callable[[int], bool]) -> None:
    """Let `keep` say what holds for the work that these nodes turned out to be. The
    grade that a rule gave to a paper nobody had read does not count once someone has
    read a record of the work, and one in doubt not when another `holds`, by its
    `graded_for`. Only what `keep` was traced for itself counts as traced, as S2 was
    asked for the citations of the others alone."""

    def standing(r: Record) -> tuple[bool, bool, int, int]:
        grade, place = r.get("grade") or 0, r.get("graded_for") or 0
        return grade > 0, holds(place), grade, place

    records = [keep, *others]
    read = [r for r in records if r.get("pass")]
    *_, grade, place = max(map(standing, read or records))
    keep["grade"], keep["graded_for"] = grade or None, place
    aliases = dict.fromkeys(keep.get("aliases") or [])
    for r in others:
        refresh(keep, r["paperId"], r)
        keep["pass"] = max(keep.get("pass") or 0, r.get("pass") or 0)
        keep["thread"] = keep.get("thread") or r.get("thread")
        aliases |= dict.fromkeys([r["paperId"], *(r.get("aliases") or [])])
    if undated := [pid for r in records for pid in r.get("undated") or []]:
        keep["undated"] = undated
    # A list may have come through a record that was folded into one of these.
    lists = [
        _list_note(r)
        for r in records
        if r.get("traced_back") or r.get("reference_list")
    ]
    _put_list_note(keep, _of_one_work(lists))
    # Of two that came in by one step the dropped one is the first, as a better record
    # may take over the moment it is found.
    first = min([*others, keep], key=_came_in)
    _put_part(keep, Origin.__annotations__, first)
    # The last draw, so that the row since then is never too long. If there is none, the
    # work came on the frontier with the last of them.
    draw = max(records, key=lambda r: (r.get("drawn") or 0, r.get("after_drawn") or 0))
    _put_part(keep, _Draw.__annotations__, draw)
    if any(r.get("by_query") for r in records):
        keep["by_query"] = True
    if last := max(r.get("last_search") or 0 for r in records):
        keep["last_search"] = last
    keep["aliases"] = [pid for pid in aliases if pid != keep["paperId"]]


def _came_in(r: Record) -> tuple[int, bool, int]:
    """What sorts records by when they came in: the searches after a round come before
    the next one."""
    number, after = r.get("round") or 0, r.get("after_round")
    before = max(number - 1, 0) if after is None else after
    return before, number > 0, r.get("after_search") or 0


def _put_part(r: Record, part: Collection[str], other: Record) -> None:
    if other is not r:
        node = cast("dict[str, object]", cast("object", r))
        for name in part:
            _ = node.pop(name, None)
        node |= {name: said for name, said in other.items() if name in part}
