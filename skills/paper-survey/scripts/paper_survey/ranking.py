"""In what order to list papers: by how much they matter, for those with a grade, and by
how likely they belong, for the others.
"""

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


def by_importance(
    survey: Survey, papers: Iterable[Paper], order: Order = DEFAULT_ORDER
) -> list[Paper]:
    """These papers, the one that matters most first, by what ORDERS says of this
    one. A new paper goes by its date before its grade, as who graded it could not
    see yet what comes of it. What is left equal goes by links, then by date."""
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
    """These papers, the one that most likely belongs in the survey first.

    Two orders make this one, and a place near the top of either counts: the ties to
    the papers in the survey (Connection.weight), and how the title and abstract
    read, by `_examples`. While grades are in doubt (`to_regrade`) the ties do not
    count, as they lead to what belonged before the frame changed."""
    like, unlike = _examples(survey)
    reads = likeness([_text(p) for p in papers], like, unlike)
    orders = [_places({p.id: r for p, r in zip(papers, reads, strict=True)})]
    if not survey.to_regrade:
        ties = survey.connections()
        orders.append(_places({p.id: ties[p.id].weight for p in papers}))

    def key(p: Paper) -> tuple[float, float, str]:
        fused = sum(1 / (_FUSION + places[p.id]) for places in orders)
        return -fused, -_recency(p), p.id

    return sorted(papers, key=key)


def _examples(survey: Survey) -> tuple[list[str], list[str]]:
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
    doubted = {p.id for p in survey.to_regrade}
    read = [p for p in survey.left_out if not p.is_set_aside_unread]
    like = [_text(p) for p in survey.graded(IN_SURVEY) if p.id not in doubted]
    unlike = [_text(p) for p in read if p.id not in doubted]
    config = survey.config
    asked = [config.question, config.target, *config.criteria]
    if doubted:
        return [*like, *asked], unlike
    named = {p.id: p for p in survey.must_include.values() if p and p.grade is None}
    like += map(_text, named.values())
    if wide := wide_search(survey):
        asked += [*wide.terms.thing, *wide.terms.narrow]
    return [*like, " ".join([*asked, *queries(survey)])], unlike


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
