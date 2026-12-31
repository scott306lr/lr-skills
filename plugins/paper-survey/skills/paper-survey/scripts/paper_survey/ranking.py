from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from paper_survey.dates import in_years
from paper_survey.papers import IN_SURVEY
from paper_survey.searches import queries, wide_search
from paper_survey.words import likeness

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from paper_survey.folder import Survey
    from paper_survey.papers import Paper

Order = Literal["links", "foundations", "recent"]
ORDERS: Mapping[Order, str] = {
    "links": "grade, then the closest ties to the survey",
    "foundations": "grade, then most cited by the survey",
    "recent": "date, the latest first",
}
DEFAULT_ORDER: Order = next(iter(ORDERS))
# Reciprocal rank fusion, with its constant from Cormack et al. 2009 (doi
# 10.1145/1571941.1572114).
_FUSION = 60


def by_importance(
    survey: Survey, papers: Iterable[Paper], order: Order = DEFAULT_ORDER
) -> list[Paper]:
    ties = survey.connections()

    def key(p: Paper) -> tuple[tuple[float, float], float, float, str]:
        grade, tie, date = -(p.grade or 0), ties[p.id], -_recency(p)
        first: Mapping[Order, tuple[float, float]] = {
            "links": (grade, -tie.weight),
            "foundations": (grade, -tie.citing),
            "recent": (date, grade),
        }
        return first[order], -tie.weight, date, p.id

    return sorted(papers, key=key)


def by_promise(survey: Survey, papers: Collection[Paper]) -> list[Paper]:
    """The paper that most likely belongs in the survey first. A place near the top of
    either of two orders counts: by the ties to the papers in the survey, and by how the
    title and abstract read."""
    like, unlike = _examples(survey)
    reads = likeness([_text(p) for p in papers], like, unlike)
    orders = [_places({p.id: r for p, r in zip(papers, reads, strict=True)})]
    # While grades are in doubt, ties lead to what belonged before the frame changed.
    if not survey.to_regrade:
        ties = survey.connections()
        orders.append(_places({p.id: ties[p.id].weight for p in papers}))

    def key(p: Paper) -> tuple[float, float, str]:
        fused = sum(1 / (_FUSION + places[p.id]) for places in orders)
        return -fused, -_recency(p), p.id

    return sorted(papers, key=key)


def _examples(survey: Survey) -> tuple[list[str], list[str]]:
    """Texts like that of a paper that belongs in the survey, and unlike it. What the
    user asked for counts as one that belongs, so there is an order before the first
    grade. The scope does not count, as it names what is out as well as what is in."""
    doubted = {p.id for p in survey.to_regrade}
    read = [p for p in survey.left_out if not p.is_set_aside_unread]
    like = [_text(p) for p in survey.graded(IN_SURVEY) if p.id not in doubted]
    unlike = [_text(p) for p in read if p.id not in doubted]
    config = survey.config
    asked = [config.question, config.target, *config.criteria]
    # While grades are in doubt what is asked for now has to lead, so each part of it is
    # a text of its own. The searches and the named papers are from before.
    if doubted:
        return [*like, *asked], unlike
    named = {p.id: p for p in survey.must_include.values() if p and p.grade is None}
    like += map(_text, named.values())
    if wide := wide_search(survey):
        asked += [*wide.terms.thing, *wide.terms.narrow]
    return [*like, " ".join([*asked, *queries(survey)])], unlike


def _recency(p: Paper) -> float:
    return in_years(p.date) if p.date else 0


def _text(p: Paper) -> str:
    return f"{p.title} {p.about}"


def _places(scores: Mapping[str, float]) -> dict[str, int]:
    """The place of each by its score, the highest first. Equal ones share the last of
    their places, so that a score of 0, which most may have, lifts none of them."""
    highest_first = sorted(scores.values(), reverse=True)
    last = {score: place for place, score in enumerate(highest_first, 1)}
    return {pid: last[score] for pid, score in scores.items()}
