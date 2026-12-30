"""How much of what experts included does a finished survey on their question have?"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from evals.program import BEST, FOLLOWED, KEPT, Held, telling_title
from evals.report import table

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

    from evals.synergy import Experts, Listed


def _is_in(paper: Held | None, lowest: int) -> bool:
    if paper is None or paper.is_outside:
        return False
    return (paper.grade or 0) >= lowest


# How many of the most cited papers that the experts included stand for the core.
_CORE = 10

# What can become of a paper that is not in the survey.
_LOWER = f"read, and graded below {KEPT}"
_UNREAD = "set aside unread"
_WAITING = "found, and not judged yet"
_OUTSIDE = "found, and outside the years of the survey"
_NEVER = "never seen"
_MISSED = (_LOWER, _UNREAD, _WAITING, _OUTSIDE, _NEVER)


def _fate(paper: Held | None) -> str:
    """Which of these became of a paper, or "" when it is in the survey."""
    if paper is None:
        return _NEVER
    if paper.is_outside:
        return _OUTSIDE
    if paper.grade is None:
        return _WAITING
    if _is_in(paper, KEPT):
        return ""
    return _UNREAD if paper.is_unread else _LOWER


class _Index:
    """The papers of a survey, by what a list of references says of them."""

    def __init__(self, papers: Sequence[Held]) -> None:
        self._by_doi: defaultdict[str, set[Held]] = defaultdict(set)
        self._by_title: defaultdict[str, set[Held]] = defaultdict(set)
        for paper in papers:
            self._by_doi[paper.doi.lower()].add(paper)
            self._by_title[telling_title(paper.title)].add(paper)
        # That two papers lack a DOI, or have a title that says little, is nothing they
        # have in common.
        for index in (self._by_doi, self._by_title):
            _ = index.pop("", None)

    def records(self, listed: Listed) -> set[Held]:
        """All that the survey has of this work: what has its DOI, and what has its
        title, when that tells works apart. A title counts too when the DOIs differ, as
        a preprint and the paper that came of it have one each."""
        by_doi = self._by_doi.get(listed.doi.lower(), set[Held]())
        return by_doi | self._by_title.get(telling_title(listed.title), set())


def _furthest(records: Iterable[Held]) -> Held | None:
    """Of the records of one work, the one that says what became of it."""
    return max(
        records,
        key=lambda p: (not p.is_outside, p.grade or 0, not p.is_unread),
        default=None,
    )


def report(experts: Experts, papers: Sequence[Held]) -> str:
    """What became of the papers that the experts included, how large the survey is,
    and which papers it lacks, in Markdown."""
    index, review = _Index(papers), experts.review
    itself = index.records(review)
    works = [(listed, index.records(listed)) for listed in experts.included]
    places = [(listed, _furthest(records)) for listed, records in works]
    found = [held for _, held in places]
    known = {record for _, records in works for record in records}

    def is_later(paper: Held) -> bool:
        """Whether the experts came too early for it. The two sources may differ on the
        year of a paper that the experts did have."""
        after = bool(paper.year and review.year and paper.year > review.year)
        return after and paper not in known

    others = [paper for paper in papers if paper not in itself]
    size = [paper for paper in others if not is_later(paper)]
    later = f"Papers from after {review.year}, which do not count"

    def row(name: str, belongs: Callable[[Held | None], bool]) -> list[str]:
        count = sum(map(belongs, found))
        share = f"{count} of {len(found)} ({count / len(found):.0%})"
        return [name, share, str(sum(map(belongs, size)))]

    rows = [
        row(
            f"grade {cut}" + ("" if cut == BEST else " and up"),
            lambda paper, cut=cut: _is_in(paper, cut),
        )
        for cut in (BEST, FOLLOWED, KEPT)
    ]
    rows += [
        row(fate, lambda paper, fate=fate: _fate(paper) == fate) for fate in _MISSED
    ]
    head = ["", "of what the experts included", "papers of the survey"]
    parts = [
        table(f"{review.title} ({review.year}):", head, rows),
        _on_core(found[:_CORE]),
        f"{later}: {len(others) - len(size)}. {_about(itself)}",
    ]
    missed = [
        f"- {_detail(held)}: {listed.title} ({listed.year}) {listed.doi}".rstrip()
        for fate in _MISSED
        for listed, held in places
        if _fate(held) == fate
    ]
    if missed:
        parts.append("Included by the experts, and not in the survey:")
        parts.append("\n".join(missed))
    return "\n\n".join(parts)


def _on_core(places: Sequence[Held | None]) -> str:
    """What the survey has of the core, given what became of each paper of it."""
    seen = sum(paper is not None for paper in places)
    kept = sum(_is_in(paper, KEPT) for paper in places)
    return (
        f"Of the {len(places)} most cited that the experts included, {seen} were found"
        f" and {kept} are at grade {KEPT} and up."
    )


def _detail(paper: Held | None) -> str:
    """The grade that someone gave it, else what became of it."""
    fate = _fate(paper)
    return f"grade {paper.grade}" if paper and fate in {"", _LOWER} else fate


def _about(review: Collection[Held]) -> str:
    """Whether the survey has the review itself, which lists what is looked for, given
    all records of it."""
    if not review:
        return "The review itself was not found."
    fate = _detail(_furthest(review))
    said = f"The review itself was found, and does not count: {fate}."
    if any(record.is_followed for record in review):
        said += (
            " Its references were followed, so the survey had the list of the experts:"
            " this run says nothing of how well it searches."
        )
    return said
