"""Screening a review again, with the experts' labels as the answers.

A few papers are known at the start. Then the most promising papers of an order are
read, a batch at a time, and each batch is told to the order before it is asked for the
next one."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Protocol, TypedDict

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    # From the id of a paper. The lower lot comes first.
    Lots = Callable[[str], bytes]
    # The folder is empty, and is there for as long as the order is used.
    MakeOrder = Callable[["Corpus", Lots, str], "Order"]

KNOWN = 3  # papers of either label that a run starts from
BATCHES = 100  # a review is read in so many
# Raise this when the way a review is screened changes, here or in `program`, so that
# `compare` does not take that for a change of the order.
SIMULATION = 1


@dataclass(frozen=True)
class Paper:
    id: str
    title: str
    abstract: str  # "" when there is none
    year: int | None
    cites: int


@dataclass(frozen=True)
class Corpus:
    """What an order may know: the labels are not in it, so none can leak."""

    papers: tuple[Paper, ...]
    citations: tuple[tuple[str, str], ...]  # (citing, cited), both among the papers


@dataclass(frozen=True)
class Review:
    name: str
    domain: str  # "" when unknown, as is the field
    field: str
    corpus: Corpus
    included: frozenset[str]

    @property
    def linked(self) -> float:
        """The share of the included papers that cite, or are cited by, another one."""
        tied = {
            pid
            for pair in self.corpus.citations
            if self.included.issuperset(pair)
            for pid in pair
        }
        return len(tied) / len(self.included)

    @property
    def digest(self) -> str:
        """The same for reviews with the same papers, citations and labels."""
        parts = (
            sorted(map(repr, self.corpus.papers)),
            sorted(self.corpus.citations),
            sorted(self.included),
        )
        return hashlib.sha256(repr(parts).encode()).hexdigest()


class Order(Protocol):
    """An order of the unread papers that may learn from what was read. It puts papers
    that it holds for equal in the order of their lots."""

    def judge(self, answers: Mapping[str, bool]) -> None:
        """Take in which of these papers, by id, are included."""
        ...

    def next(self, count: int) -> Sequence[str]:
        """The `count` most promising unread papers, the best first. Fewer when fewer
        are left, and more when some of them are records of one work."""
        ...


class Run(TypedDict):
    unread: int  # at the start, so without the known ones
    found_at: list[int]  # after how many papers read, for each included one


def lots_for(purpose: str, review: Review, start: int) -> Lots:
    """Lots that are the same on every machine and in every run. Each purpose has its
    own, or the papers known would say something about the order of the others."""
    seed = f"{purpose} {review.name} {start} "
    return lambda pid: hashlib.sha256(f"{seed}{pid}".encode()).digest()


def _by_lot(corpus: Corpus, lots: Lots) -> Corpus:
    """The corpus in the order of its lots, so that what an order takes from where
    papers stand, such as the record that names a work or how a sum is rounded, is up to
    chance and not to the file."""
    papers = sorted(corpus.papers, key=lambda p: lots(p.id))
    place = {p.id: n for n, p in enumerate(papers)}
    citations = sorted(corpus.citations, key=lambda c: (place[c[0]], place[c[1]]))
    return Corpus(tuple(papers), tuple(citations))


def _known(review: Review, start: int) -> dict[str, bool]:
    others = {p.id for p in review.corpus.papers} - review.included
    count = min(KNOWN, len(review.included) // 2, len(others))
    if not count:
        msg = f"{review.name}: needs two included papers and one that is not"
        raise ValueError(msg)
    lots = lots_for("known", review, start)
    return {
        pid: group is review.included
        for group in (review.included, others)
        for pid in sorted(group, key=lots)[:count]
    }


def screen(review: Review, make: MakeOrder, start: int) -> Run:
    answers = _known(review, start)
    unread = {p.id for p in review.corpus.papers} - answers.keys()
    to_find = len(review.included - answers.keys())
    run: Run = {"unread": len(unread), "found_at": []}
    batch = -(-len(unread) // BATCHES)
    lots = lots_for("ties", review, start)
    with TemporaryDirectory(prefix="paper-survey-evals-") as folder:
        order = make(_by_lot(review.corpus, lots), lots, folder)
        while len(run["found_at"]) < to_find:
            order.judge(answers)
            turn = order.next(batch)
            if not turn or len(set(turn)) < len(turn) or not unread.issuperset(turn):
                msg = f"{review.name}: want unread papers, each once, got {turn[:9]}"
                raise ValueError(msg)
            answers = {pid: pid in review.included for pid in turn}
            read = run["unread"] - len(unread)
            run["found_at"] += [
                n for n, pid in enumerate(turn, read + 1) if answers[pid]
            ]
            unread.difference_update(turn)
    return run
