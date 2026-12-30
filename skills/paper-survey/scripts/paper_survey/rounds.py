"""The rounds of citation tracing.

The round in progress is part of the folder. So a run that stops is resumed by the next
one, with whatever options, and each source and direction is traced and counted once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.one_work import Nodes
from paper_survey.papers import TRACED, Direction, note_list

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from paper_survey.folder import Contents, Survey
    from paper_survey.papers import ListState, Paper, Record
    from paper_survey.s2 import S2Paper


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


# -- as meta.json has them -----------------------------------------------------------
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


class _Meta(TypedDict, total=False):
    traces: list[_Trace]
    trace_partial: _Partial  # the round in progress
    # How many traced papers do not say that S2 had no reference list for them, as a
    # version traced them that only counted them, and did not ask Crossref. Missing when
    # there were none.
    unlisted: int


def _meta(c: Contents) -> _Meta:
    return cast("_Meta", cast("object", c.meta))


def _progress(c: Contents) -> _Partial:
    """The ledger of the round in progress."""
    return _meta(c).get("trace_partial") or {"finished": {}, "edges": 0}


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


# -- what is on record ---------------------------------------------------------------
def rounds(survey: Survey) -> list[Round]:
    """Every round so far, the one in progress too."""
    c = survey.contents
    done = [
        _as_round(n, t, is_open=False)
        for n, t in enumerate(_meta(c).get("traces") or [], 1)
    ]
    if _meta(c).get("trace_partial"):
        now = open_round(survey)
        done.append(_as_round(now.number, _as_trace(now), is_open=True))
    return done


def open_round(survey: Survey) -> OpenRound:
    """The round that traces now belong to, until `close_round`."""
    c = survey.contents
    progress = _progress(c)
    lines = progress["finished"].values()
    # Two sources may have become one paper since they were traced.
    ledger: list[tuple[str, Direction, _Traced]] = []
    for key, line in progress["finished"].items():
        source, _, way = key.rpartition(":")
        paper = survey.get(source)
        node = paper.id if paper else source
        ledger.append((node, cast("Direction", way), line))

    backward = dict.fromkeys(s for s, way, _ in ledger if way == "backward")
    sources = frozenset(
        s for s, _, t in ledger if not t.get("again") or t.get("cited", 1)
    )
    return OpenRound(
        number=c.rounds_made + 1,
        picked=len({s for s, _, t in ledger if t.get("picked")} & sources),
        traced=frozenset((source, way) for source, way, _ in ledger),
        sources=sources,
        found=sum(t.get("found", 0) for t in lines),
        new=sum(t.get("new", 0) for t in lines),
        new_citations=progress["edges"],
        backward=tuple(p for pid in backward if (p := survey.get(pid))),
    )


def unasked(survey: Survey, papers: Iterable[Paper]) -> int:
    """For how many of these papers S2 had no reference list when an older version
    traced them, which did not ask Crossref. They are among those that were traced and
    whose `reference_list` is None, and nobody knows which."""
    silent = sum("backward" in p.traced and p.reference_list is None for p in papers)
    return min(silent, _meta(survey.contents).get("unlisted", 0))


def to_trace(
    survey: Survey, sources: Iterable[Paper], ways: Sequence[Direction], *, again: bool
) -> dict[str, list[Direction]]:
    """Which of these ways to go from each source, by its id. What this round has
    finished is done. What an earlier round traced is passed over unless it is to be
    traced `again`, or its reference list may turn up now: someone who may have it did
    not answer, or an older version did not ask everyone."""
    done = open_round(survey).traced
    is_open: list[ListState | None] = ["unanswered"]
    if _meta(survey.contents).get("unlisted"):
        is_open.append(None)
    return {
        p.id: [
            way
            for way in ways
            if (p.id, way) not in done
            and (
                again
                or way not in p.traced
                or (way == "backward" and p.reference_list in is_open)
            )
        ]
        for p in sources
    }


# -- tracing -------------------------------------------------------------------------
def add_traces(
    survey: Survey, answers: Iterable[Answer], *, picked: bool = False
) -> None:
    """Enter what tracing gave; `picked` says that its sources were named. It is one
    change, whose cost goes by the size of the survey: so give many answers at once,
    when many are there."""
    with survey.change() as c:
        nodes = Nodes(c, survey.today)
        for answer in answers:
            _add_trace(c, nodes, answer, picked=picked)


def _add_trace(c: Contents, nodes: Nodes, answer: Answer, *, picked: bool) -> None:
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
        _note_list(c, r, answer, again=again)
    progress = _progress(c)
    # By the id asked for: if it was merged into another source of this round
    # meanwhile, that one has a line of its own.
    progress["finished"][f"{answer.source}:{direction}"] = line
    progress["edges"] += line["cited"]
    _meta(c)["trace_partial"] = progress


def _note_list(c: Contents, r: Record, answer: Answer, *, again: bool) -> None:
    state, meta = answer.reference_list, _meta(c)
    if again and not r.get("reference_list") and state != "S2" and meta.get("unlisted"):
        # Then it is one of these, as S2 gives the answer that it gave before.
        meta["unlisted"] = meta.get("unlisted", 0) - 1
    note_list(r, answer.source, state, answer.left_out)


def skip_hubs(survey: Survey, sources: Iterable[str]) -> None:
    """Mark papers too widely cited to trace from, so that they do not count as
    waiting to be traced."""
    with survey.change() as c:
        for source in sources:
            r = c.record(source)
            r["hub_skipped"] = r.get("citationCount") or 0


def close_round(survey: Survey, *, skipped: int, hubs: int) -> OpenRound:
    """End the round and return what it came to. It goes on record if it is news.
    The counts are of the papers passed over, as already traced or as hubs."""
    with survey.change() as c:
        done = open_round(survey)
        _ = _meta(c).pop("trace_partial", None)
        if done.is_news:
            row = _as_trace(done, skipped, hubs)
            _meta(c).setdefault("traces", []).append(row)
    return done
