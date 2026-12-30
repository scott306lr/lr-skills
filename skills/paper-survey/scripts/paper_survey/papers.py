"""A paper of a survey, and the line of papers.jsonl that holds it.

Callers read a `Paper`, which is frozen. A module that changes a survey also reads and
writes the line itself, a `Record`. All that a line may say is told here, whichever
module goes by it, because of `join`: S2 may have several records of one work, so for
each of these fields it has to be settled what holds when two papers turn out to be one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypedDict, cast

from paper_survey.dates import in_order

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

    from paper_survey.s2 import S2Author, S2Paper

# A grade says how much a paper matters to the question: 5 answers it, 1 is off topic.
GRADES = range(1, 6)
IN_SURVEY = 3  # the grade from which a paper is in the survey
TO_TRACE = 4  # and the one from which its citations are followed
LISTED = 50  # how many papers a list shows unless told otherwise
PASSES = range(4)
DEEP_READ = 2  # the reading pass from which a paper counts as deep-read
Direction = Literal["backward", "forward"]
DIRECTIONS: tuple[Direction, ...] = ("backward", "forward")
# What came of looking for the reference list of a paper: who had it, or that nobody
# has, or that S2 has none and one who may have it did not answer.
ListState = Literal["S2", "Crossref", "arXiv", "unanswered", "none"]
# Who is asked for the lists that S2 lacks.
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
    # Triage: set by whoever judges the paper, never by a refetch.
    grade: int | None  # one of GRADES, or None until someone judges it
    graded_for: int  # a place in `Frames`: ask `Survey.to_regrade`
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


# -- the line of a paper -------------------------------------------------------------
# Not a class, since `pass` is a keyword.
_Node = TypedDict(
    "_Node",
    {
        "paperId": str,
        "title": "str | None",
        "authors": "list[str] | list[S2Author] | None",  # names, but in old folders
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
        "by_query": "bool | None",  # whether any query returned it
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
    undated: list[str]  # the ids, of all these records, that S2 was not asked it for


class Origin(TypedDict, total=False):
    """What a node says of how it got here."""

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
    """A line of papers.jsonl. Old ones lack some fields, so read any but paperId with
    .get()."""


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
# What a node says before anyone judged it.
UNTRIAGED = {"grade": None, "pass": 0, "thread": None}
TRACED: dict[Direction, Literal["traced_back", "traced_fwd"]] = {
    "backward": "traced_back",
    "forward": "traced_fwd",
}
# The DOI that arXiv gives to every paper it has, which holds the arXiv id.
_ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(.+)", re.IGNORECASE)


def _author_names(authors: Sequence[S2Author | str] | None) -> list[str]:
    return [a if isinstance(a, str) else a.get("name") or "" for a in authors or []]


def from_s2(p: S2Paper) -> Record:
    """The part of a node that comes from S2."""
    sent = cast("dict[str, object]", cast("object", p))
    kept = {k: sent[k] for k in _S2_KEYS if k in sent}
    kept["authors"] = _author_names(p.get("authors"))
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
        traced=frozenset(d for d, key in TRACED.items() if r.get(key)),
        reference_list=r.get("reference_list"),
        left_out=r.get("references_left_out") or 0,
        is_hub=bool(r.get("hub_skipped")),
        aliases=tuple(r.get("aliases") or ()),
    )


# -- its dates -----------------------------------------------------------------------
def _own_date(r: _Dates) -> str:
    """The date of the record itself, "" when nobody knows."""
    return r.get("publicationDate") or str(r.get("year") or "")


def _dates(r: _Dates) -> tuple[str, ...]:
    """`Paper.dates`."""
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
    """Note that S2 was asked for the date of this record of a work."""
    left = [other for other in r.get("undated") or [] if other != pid]
    _ = r.pop("undated", None)
    if left:
        r["undated"] = left


# -- its reference list --------------------------------------------------------------
_LISTS: tuple[ListState, ...] = ("S2", *BESIDE_S2)  # what is a list
# What a paper says of its reference list: `Paper.reference_list` and `Paper.left_out`.
_ListNote = tuple["ListState | None", int]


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
    best_first = (*_LISTS, None, "unanswered", "none")
    return min(notes, key=lambda note: best_first.index(note[0]), default=(None, 0))


def note_list(r: Record, asked_as: str, state: ListState, left_out: int) -> None:
    """Let a paper say what came of its reference list, which was asked for by this id.
    One that turned up stays, whatever a later trace gives."""
    was = _list_note(r)
    now: _ListNote = state, left_out
    if was[0] and asked_as != r["paperId"]:
        # It was asked for as a paper of its own, and folded into this one since.
        now = _of_one_work([was, now])
    if was[0] not in _LISTS or now[0] in _LISTS:
        _put_list_note(r, now)


# -- several records of one work -----------------------------------------------------
def join(keep: Record, others: Sequence[Record], holds: Callable[[int], bool]) -> None:
    """Let `keep` say what holds for the work that these nodes turned out to be. It
    takes over the highest grade, the deepest reading and the ids of the others. The
    grade that a rule gave to a paper nobody had read does not count once someone has
    read a record of the work, and one in doubt not when another `holds`, by its
    `graded_for`. Only what `keep` was traced for itself counts as traced, as S2 was
    asked for the citations of the others alone."""

    def standing(r: Record) -> tuple[bool, bool, int, int]:
        """What makes the grade of one record count and not that of another: that there
        is one, that it still holds, and that it is higher. Last what goes with it."""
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
    # The work came in with its first record, and any may have been found since. Of two
    # of one step that is the one which was dropped, as a better record may take over
    # the moment it is found.
    first = min([*others, keep], key=_came_in)
    _put_part(keep, Origin.__annotations__, first)
    # The last draw of it, so that the row since then is never too long. The place of
    # the one before stays empty. If there is none, it came with the last one.
    draw = max(records, key=lambda r: (r.get("drawn") or 0, r.get("after_drawn") or 0))
    _put_part(keep, _Draw.__annotations__, draw)
    if any(r.get("by_query") for r in records):
        keep["by_query"] = True
    if last := max(r.get("last_search") or 0 for r in records):
        keep["last_search"] = last
    keep["aliases"] = [pid for pid in aliases if pid != keep["paperId"]]


def _came_in(r: Record) -> tuple[int, bool, int]:
    """When this record came in, against others: the searches after a round come before
    the next one."""
    number, after = r.get("round") or 0, r.get("after_round")
    before = max(number - 1, 0) if after is None else after
    return before, number > 0, r.get("after_search") or 0


def _put_part(r: Record, part: Collection[str], other: Record) -> None:
    """Let a node say in these fields what the other one does, and no more."""
    if other is not r:
        node = cast("dict[str, object]", cast("object", r))
        for name in part:
            _ = node.pop(name, None)
        node |= {name: said for name, said in other.items() if name in part}
