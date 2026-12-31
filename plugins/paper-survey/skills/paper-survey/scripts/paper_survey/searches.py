"""What was searched for, and what that says of the papers that are still missing."""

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
    what: Searches | Named | Round
    brought: int  # new papers that have grade TO_TRACE and up by now


@dataclass(frozen=True)
class Repeat:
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
    # The oldest date among the newest, or "" when none has one. How new they are cannot
    # be told, as some papers have a date to come.
    back_to: str


class Haul(NamedTuple):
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
    are still missing."""

    searches: int
    again: int  # how many papers worth tracing these returned, each counted once
    known: int  # how many such papers the survey has
    # How many of them, found again, show that the search is done. None when `known` are
    # too few to show it.
    enough: int | None

    @property
    def is_enough(self) -> bool:
        return self.enough is not None and self.again >= self.enough


class _Wide(TypedDict):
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
    years: str  # missing in older folders, and then nobody knows them
    made_for: int  # the place in `Frames`, as in `graded_for`
    after_round: int  # how many rounds were on record
    # It looked nowhere new, and is here for the papers that it brought all the same.
    is_again: bool


class _WideSearch(_Search):
    wide: _Wide


class _Meta(TypedDict, total=False):
    seed_queries: list[str]
    searches: list[_Search]
    unrecorded_searches: list[str]  # queries of older folders that are in no search
    must_include: dict[str, str | None]  # as `Contents.named`
    looked_up: list[str]  # ids of papers that someone asked for by title


_BY_NAME = ("id:", "title:")
_BY_QUERY, _BY_TERMS = "search:", "terms:"


def _meta(c: Contents) -> _Meta:
    return cast("_Meta", cast("object", c.meta))


def _searches(c: Contents) -> list[_Search]:
    return _meta(c).get("searches") or []


def _queries_made(c: Contents) -> dict[int, _Search]:
    return {n: s for n, s in enumerate(_searches(c), 1) if "wide" not in s}


def _wide_searches(c: Contents) -> list[_WideSearch]:
    return [cast("_WideSearch", s) for s in _searches(c) if "wide" in s]


def _unrecorded(c: Contents) -> list[str]:
    """The queries that `searches` lacks, so that nobody knows their limit. They count
    as made for papers of any year, before the first round."""
    kept = _meta(c).get("unrecorded_searches")
    if kept is not None:
        return kept
    made = {s["query"] for s in _queries_made(c).values() if not s["is_again"]}
    return [q for q in _meta(c).get("seed_queries") or [] if q not in made]


def _is_for_now(survey: Survey, search: _Search) -> bool:
    is_for_these = (search.get("years") or "") == survey.config.years.text
    return is_for_these and survey.contents.frames.holds(search["made_for"])


def _found_by_queries(c: Contents) -> set[str]:
    """The papers that a query returned. Where lines lack `by_query`, one that came in
    another way first may be missing."""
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
        is_for_now=_is_for_now(survey, s),
        date=wide["date"],
        total=wide["total"],
        is_all=wide["is_all"],
        back_to=wide["back_to"],
    )


def add_search(
    survey: Survey, query: str, found: Sequence[S2Paper], limit: int, years: Years
) -> int:
    """Enter the results of a query, the best first. `limit` and `years` are those that
    S2 was asked for. Returns how many papers are new. S2 gives the same papers again
    for the same words. So when these were searched before, in any order, for the same
    years and question, only what is past the old limit counts for `last_check`."""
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
            looked_at = limit  # nobody knows its old one, so nothing is surely new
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
    take no place, as they may be a slip.

    For `last_check` only the first such search that found any counts. A later one
    returns by design what that one brought, which says nothing of what is missing."""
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
        last = next((s for s in earlier[-1:] if _is_for_now(survey, s)), None)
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
    those before. What only they brought goes, unless it was `found` some other way,
    someone judged, sorted or asked for it, or it has a citation. Returns how many
    went."""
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
    """Enter a paper that was looked up by its title. Unlike one of `add_named` it is no
    must-include. Returns how many papers are new."""
    with survey.change() as c:
        _, new = Nodes(c, survey.today).enter([found], "seed", f"title:{title}")
    return new


def note_looked_up(survey: Survey, paper: Paper) -> None:
    """Put on record that someone asked for this paper, whatever brought it first, so
    that it stays when other terms take the place of those that brought it."""
    if paper.id not in (_meta(survey.contents).get("looked_up") or []):
        with survey.change() as c:
            _meta(c).setdefault("looked_up", []).append(paper.id)


def queries(survey: Survey) -> Collection[str]:
    return _meta(survey.contents).get("seed_queries") or []


def wide_search(survey: Survey) -> WideSearch | None:
    """The last one, which counts alone, as it took the place of the others."""
    made = _wide_searches(survey.contents)
    return _as_wide_search(survey, made[-1]) if made else None


def steps(survey: Survey) -> list[Step]:
    """In order. A paper that does not say after which round it came in counts as from
    before the first."""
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
    """The queries that still fit the question, and were made for other years only."""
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
    """It goes by the searches since the last paper of grade TO_TRACE and up came in,
    whatever brought it, and since the question and the years are what they are now."""
    c = survey.contents
    searches = _searches(c)
    known = [c.papers[p.id] for p in survey.graded(TO_TRACE)]
    for_another = [
        number for number, s in enumerate(searches, 1) if not _is_for_now(survey, s)
    ]
    came_in = (r.get("after_search") or 0 for r in known)
    since = max([0, *came_in, *for_another])
    return Check(
        searches=sum(not s["is_again"] for s in searches[since:]),
        again=sum((r.get("last_search") or 0) > since for r in known),
        known=len(known),
        enough=enough_again(len(known)),
    )
