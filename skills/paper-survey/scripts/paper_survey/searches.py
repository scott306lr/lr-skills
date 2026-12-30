"""What was searched for, and what that says of the papers that are still missing.

Every request for papers is on record with the question and the years that it was made
for. So the survey can say what to search again when these change, and when it has what
there is to find: `last_check` counts how many of the known papers new searches return.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple, TypedDict, cast

from paper_survey.one_work import Nodes
from paper_survey.papers import TO_TRACE, UNTRIAGED
from paper_survey.rounds import Round, rounds
from paper_survey.stopping import enough_again
from paper_survey.terms import Terms

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from paper_survey.folder import Contents, Survey
    from paper_survey.frame import Years
    from paper_survey.papers import Paper
    from paper_survey.s2 import Holding, S2Paper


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
    is_for_now: bool  # whether these and the question are what they are now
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


# -- as meta.json has them -----------------------------------------------------------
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


class _Meta(TypedDict, total=False):
    seed_queries: list[str]
    searches: list[_Search]
    # The queries from before these were on record, once there is one that is.
    unrecorded_searches: list[str]
    must_include: dict[str, str | None]  # as `Contents.named`
    looked_up: list[str]  # ids of papers that someone asked for by title


# What `Paper.found_via` begins with when no search found it.
_BY_NAME = ("id:", "title:")
_BY_QUERY, _BY_TERMS = "search:", "terms:"  # and when a query or a wide one did


def _meta(c: Contents) -> _Meta:
    return cast("_Meta", cast("object", c.meta))


def _searches(c: Contents) -> list[_Search]:
    return _meta(c).get("searches") or []


def _queries_made(c: Contents) -> dict[int, _Search]:
    """The searches on record that were for a query, by their numbers."""
    return {n: s for n, s in enumerate(_searches(c), 1) if "wide" not in s}


def _wide_searches(c: Contents) -> list[_WideSearch]:
    """Those for the key terms. What the survey looked for is what the last one
    did, as it took the place of the others."""
    return [cast("_WideSearch", s) for s in _searches(c) if "wide" in s]


def _unrecorded(c: Contents) -> list[str]:
    """The queries from before these were on record. They count as made for papers of
    any year, and at the start."""
    kept = _meta(c).get("unrecorded_searches")
    if kept is not None:
        return kept
    made = {s["query"] for s in _queries_made(c).values() if not s["is_again"]}
    return [q for q in _meta(c).get("seed_queries") or [] if q not in made]


def _still_proves(survey: Survey, search: _Search) -> bool:
    """Whether this search looked for what the survey is about now."""
    is_for_these = (search.get("years") or "") == survey.config.years.text
    return is_for_these and survey.contents.frames.holds(search["made_for"])


def _found_by_queries(c: Contents) -> set[str]:
    """The papers that a query returned. In a survey from before that was on record this
    lacks some that came in another way first and that a wide search found since."""
    queries = _queries_made(c)
    return {
        pid
        for pid, r in c.papers.items()
        if r.get("by_query")
        or (r.get("discovered_via") or "").startswith(_BY_QUERY)
        or r.get("last_search") in queries
    }


def _words_of(query: str) -> set[str]:
    """What a search looks for. The signs in "C++" and "C#" are a part of it."""
    words = unicodedata.normalize("NFKC", query).lower().split()
    return {word.strip(",.;:?!'\"()") for word in words}


def _as_wide_search(survey: Survey, s: _WideSearch) -> WideSearch:
    wide = s["wide"]
    return WideSearch(
        terms=Terms(*map(tuple, wide["terms"])),
        years=s["years"],
        is_for_now=_still_proves(survey, s),
        date=wide["date"],
        total=wide["total"],
        is_all=wide["is_all"],
        back_to=wide["back_to"],
    )


# -- searching -----------------------------------------------------------------------
def add_search(
    survey: Survey, query: str, found: Sequence[S2Paper], limit: int, years: Years
) -> int:
    """Enter the results of a seed query, the best first, for up to `limit` papers
    of these years, as those of the survey may have changed since S2 was asked.
    Returns how many papers are new. A search of the same words, in any order, looks
    only at those past its old limit, unless the papers are judged against something
    else by now, or the years are others. One from before searches were on record
    looks nowhere new unless it is for some years, as nobody knows its limit."""
    with survey.change() as c:
        meta = _meta(c)
        queries = meta.setdefault("seed_queries", [])
        searches = meta.setdefault("searches", [])
        words, asked_for = _words_of(query), years.text
        looked_at = max(
            (
                s["limit"]
                for s in _queries_made(c).values()
                if _words_of(s["query"]) == words
                and (s.get("years") or "") == asked_for
                and c.frames.holds(s["made_for"])
            ),
            default=0,
        )
        is_known = words in map(_words_of, queries)
        unrecorded = meta["unrecorded_searches"] = _unrecorded(c)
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
        nodes, new = Nodes(c, survey.today).enter(found, "seed", f"{_BY_QUERY}{query}")
        if not is_known:
            queries.append(query)
        for node in nodes:
            c.papers[node]["by_query"] = True
        for node in nodes[looked_at:]:
            c.papers[node]["last_search"] = len(searches)
        if is_again and not new:
            _ = searches.pop()
    return new


def add_wide_search(survey: Survey, terms: Terms, found: Holding, years: Years) -> Haul:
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
    with survey.change() as c:
        searches = _meta(c).setdefault("searches", [])
        earlier = _wide_searches(c)
        last = next((s for s in earlier[-1:] if _still_proves(survey, s)), None)
        is_again = not papers or any(s["wide"]["total"] for s in earlier)
        by_queries = _found_by_queries(c)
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
        known = Nodes(c, survey.today)
        nodes, new = known.enter(papers, "seed", via)
        taken_back = _give_way(c, known, via, nodes, by_queries) if papers else 0
        if not is_again:
            for node in nodes:
                c.papers[node]["last_search"] = len(searches)
        is_slip = not papers and last and last["wide"]["total"]
        is_told = not new and last and last["wide"] == wide
        if is_slip or is_told:
            _ = searches.pop()
    return Haul(_as_wide_search(survey, made), new, taken_back)


def _give_way(
    c: Contents, known: Nodes, via: str, nodes: Iterable[str], found: Collection[str]
) -> int:
    """Let the wide search of `via`, which returned these nodes, take the place of
    those before. What they share is its own from now on, so that it stays when the
    same search leaves it out later. What only they brought goes, but for papers
    `found` some other way, that someone judged, sorted, named or looked up, or that
    have a citation. Returns how many went."""
    for node in nodes:
        r = c.papers[node]
        if (r.get("discovered_via") or "").startswith(_BY_TERMS):
            r["discovered_via"] = via
    owner, named = c.owner, c.named
    asked_for = [*named.values(), *(_meta(c).get("looked_up") or [])]
    kept = {*found, *(owner.get(pid) for pid in asked_for if pid)}
    kept |= {pid for citation in c.citations for pid in citation}
    gone = [
        pid
        for pid, r in c.papers.items()
        if (r.get("discovered_via") or "").startswith(_BY_TERMS)
        and r.get("discovered_via") != via
        and not any(r.get(told) for told in UNTRIAGED)
        and pid not in kept
    ]
    known.remove(gone)
    return len(gone)


def found_again(survey: Survey, found: Holding) -> Again:
    """How many of the papers that the queries found these are, which shows whether
    the terms fit. Papers from outside the years do not count, as S2 was not asked
    for any."""
    c, years = survey.contents, survey.config.years
    found_before = _found_by_queries(c)
    theirs = {pid for pid in found_before if years.take(survey.papers[pid].dates)}
    these = map(Nodes(c, survey.today).node_of, (*found.most_cited, *found.newest))
    return Again(len(theirs.intersection(these)), len(theirs))


def add_named(survey: Survey, records: Mapping[str, S2Paper | None]) -> int:
    """Enter papers the user named as must-includes, by what the user called them;
    None for one that S2 does not have. Returns how many papers are new."""
    total = 0
    with survey.change() as c:
        named = _meta(c).setdefault("must_include", {})
        known = Nodes(c, survey.today)
        for ident, found in records.items():
            via = f"id:{ident}"
            nodes, new = known.enter([found] if found else [], "seed", via)
            named[ident] = nodes[0] if nodes else None
            total += new
    return total


def add_titled(survey: Survey, title: str, found: S2Paper) -> int:
    """Enter a paper that was looked up by its title, as when another one names it.
    That is no search, and nobody asked for it to be in. Returns how many papers are
    new."""
    with survey.change() as c:
        _, new = Nodes(c, survey.today).enter([found], "seed", f"title:{title}")
    return new


def note_looked_up(survey: Survey, paper: Paper) -> None:
    """Put on record that someone asked for this paper by its title, whatever
    brought it first. So it stays when other terms take the place of those that
    brought it."""
    if paper.id not in (_meta(survey.contents).get("looked_up") or []):
        with survey.change() as c:
            _meta(c).setdefault("looked_up", []).append(paper.id)


# -- what is on record ---------------------------------------------------------------
def queries(survey: Survey) -> Collection[str]:
    """The queries that were made."""
    return _meta(survey.contents).get("seed_queries") or []


def wide_search(survey: Survey) -> WideSearch | None:
    """The last one, which counts alone, as it took the place of the others."""
    made = _wide_searches(survey.contents)
    return _as_wide_search(survey, made[-1]) if made else None


def steps(survey: Survey) -> list[Step]:
    """What the search for papers did so far, in order: the first searches, each
    round on record, and what was searched for or named between two of them.

    What came in before its step was on record counts as from before the rounds."""
    c = survey.contents
    traced = rounds(survey)
    made = Counter(s["after_round"] for s in _searches(c))
    made[0] += len(_unrecorded(c))
    came, brought = Counter[tuple[type, int]](), Counter[tuple[type, int]]()
    worth_tracing = {p.id for p in survey.graded(TO_TRACE)}
    for p in survey.papers.values():
        if p.round:
            step = Round, p.round
        else:
            kind = Named if p.found_via.startswith(_BY_NAME) else Searches
            step = kind, c.papers[p.id].get("after_round") or 0
        came[step] += 1
        brought[step] += p.id in worth_tracing
    found: list[Step] = []
    for place in range(len(traced) + 1):
        if place:
            found.append(Step(traced[place - 1], brought[Round, place]))
        if made[place] or came[Searches, place]:
            found.append(Step(Searches(made[place]), brought[Searches, place]))
        if named := came[Named, place]:
            found.append(Step(Named(named), brought[Named, place]))
    return found


def to_repeat(survey: Survey) -> Repeat:
    """The queries for what the survey is about that were made for other years and
    not for the present ones."""
    c, years = survey.contents, survey.config.years.text
    made = [
        *((q, 0, "", 0) for q in _unrecorded(c)),
        *(
            (s["query"], s["limit"], s.get("years") or "", s["made_for"])
            for s in _queries_made(c).values()
        ),
    ]
    done = [_words_of(query) for query, _, asked, _ in made if asked == years]
    missing = [
        (query, limit)
        for query, limit, _, made_for in made
        if c.frames.holds(made_for) and _words_of(query) not in done
    ]
    again = {frozenset(_words_of(query)): query for query, _ in missing}
    limit = max((limit for _, limit in missing), default=0)
    return Repeat(tuple(again.values()), limit)


def last_check(survey: Survey) -> Check:
    """What was searched for since the last paper of grade TO_TRACE and up came in,
    whatever brought it, and since the question and the years are what they are now.
    When earlier ones come back, only searches in new words count for them.
    Searches that are not on record were made before that, for all that is known."""
    c = survey.contents
    searches = _searches(c)
    known = [c.papers[p.id] for p in survey.graded(TO_TRACE)]
    for_another = [
        number for number, s in enumerate(searches, 1) if not _still_proves(survey, s)
    ]
    came_in = (r.get("after_search") or 0 for r in known)
    since = max([0, *came_in, *for_another])
    return Check(
        searches=sum(not s["is_again"] for s in searches[since:]),
        again=sum((r.get("last_search") or 0) > since for r in known),
        known=len(known),
        enough=enough_again(len(known)),
    )
