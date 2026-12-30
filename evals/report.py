"""What was measured, as a file that can be compared with another one, and as tables."""

from __future__ import annotations

from collections import Counter
from statistics import fmean, median, quantiles
from typing import TYPE_CHECKING, TypedDict

from evals.measures import ATD, MEASURES, READ, Measure, median_interval, stopped
from evals.program import STOP_RULE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from evals.simulation import Review, Run


# The key of the runs. Up to 2cf5fbf other orders were measured too, each under its
# name, and the files of older versions are there to be compared with.
_PROGRAM = "program"


class Screened(TypedDict):
    """One review, and a run of it from each start."""

    name: str
    domain: str
    field: str
    papers: int
    included: int
    linked: float
    digest: str  # of its papers, citations and labels
    runs: dict[str, list[Run]]


class Results(TypedDict):
    program: str  # the version that was measured
    data: str
    protocol: dict[str, int]  # how it was simulated
    reviews: list[Screened]


def screened(review: Review, runs: list[Run]) -> Screened:
    return {
        "name": review.name,
        "domain": review.domain,
        "field": review.field,
        "papers": len(review.corpus.papers),
        "included": len(review.included),
        "linked": review.linked,
        "digest": review.digest,
        "runs": {_PROGRAM: runs},
    }


def _value(review: Screened, measure: Measure) -> float:
    """The mean of a measure over the starts."""
    return fmean(measure.of(run) for run in review["runs"][_PROGRAM])


# Links can only find an included paper that has one, so results are split by that.
_LINKS: tuple[tuple[str, Callable[[float], bool]], ...] = (
    ("no included paper linked to another", lambda linked: linked == 0),
    ("less than half of them linked", lambda linked: 0 < linked < _HALF),
    ("half or more linked", lambda linked: linked >= _HALF),
)
_HALF = 0.5


def _groups(reviews: Sequence[Screened]) -> list[tuple[str, list[Screened]]]:
    """All reviews, then by the links between included papers, then by subject."""
    groups = [("all reviews", list(reviews))]
    groups += [(name, [r for r in reviews if of(r["linked"])]) for name, of in _LINKS]
    domains = Counter(r["domain"] for r in reviews if r["domain"])
    for domain, _ in domains.most_common():
        groups.append((domain, [r for r in reviews if r["domain"] == domain]))
    computing = [r for r in reviews if r["field"] == "Computer Science"]
    return [*groups, ("field Computer Science", computing)]


def table(title: str, head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Rows of cells under a title, in Markdown."""
    lines = [head, ["---", *("---:" for _ in head[1:])], *rows]
    return "\n".join([f"{title}\n", *(f"| {' | '.join(line)} |" for line in lines)])


def _middle(values: Sequence[float]) -> str:
    """The median, and how sure it is when there are several values."""
    if not values:
        return "-"
    if len(values) == 1:
        return f"{values[0]:.1f}"
    low, high = median_interval(values)
    return f"{median(values):.1f} [{low:.1f}, {high:.1f}]"


def _paired(ours: Sequence[float], theirs: Sequence[float], measure: Measure) -> str:
    """The median of the differences, and which was better how often."""
    gains = [a - b for a, b in zip(ours, theirs, strict=True)]
    up, down = sum(g > 0 for g in gains), sum(g < 0 for g in gains)
    better, worse = (down, up) if measure.less_is_better else (up, down)
    return f"{_middle(gains)} {better}:{worse}"


_INTERVAL = "median over reviews [95% interval of it]"
_CHANGE = f"{_INTERVAL} better:worse"

# When to stop: after a fixed number in a row, as is common, or as the program does.
_STOPS: dict[str, Callable[[int, int], int]] = {
    "50 in a row": lambda _found, _left: 50,
    "100 in a row": lambda _found, _left: 100,
    "200 in a row": lambda _found, _left: 200,
    "the program's rule": STOP_RULE,
}


def _stopping(reviews: Sequence[Screened]) -> str:
    """What reading in this order comes to when it stops early. Each review counts with
    the mean over its starts, and what matters is those where much is missed."""
    rows: list[list[str]] = []
    for name, rule in _STOPS.items():
        ends = [
            [
                stopped(run, r["included"] - len(run["found_at"]), rule)
                for run in r["runs"][_PROGRAM]
            ]
            for r in reviews
        ]
        read = [fmean(share for share, _ in runs) for runs in ends]
        found = [fmean(share for _, share in runs) for runs in ends]
        tenth = quantiles(found, n=10, method="inclusive")[0]
        cells = [_middle(read), _middle(found), f"{tenth:.1f}", f"{min(found):.1f}"]
        rows.append([name, *cells])
    head = ["stop after", "read", "found", "a tenth find less than", "the worst finds"]
    return table(f"When it stops early, {_INTERVAL}:", head, rows)


def report(results: Results) -> str:
    """What was measured, in Markdown."""
    reviews = results["reviews"]

    def of(some: Sequence[Screened], measure: Measure) -> str:
        return _middle([_value(r, measure) for r in some])

    protocol = ", ".join(f"{what} {n}" for what, n in results["protocol"].items())
    papers, included = (
        sum(r[what] for r in reviews) for what in ("papers", "included")
    )
    about = (
        f"Program {results['program']} on {results['data']}. {len(reviews)} review(s)"
    )
    return "\n\n".join(
        [
            f"{about} of {papers} papers, {included} of them included. {protocol}.",
            table(
                f"In % of the papers to read, {_INTERVAL}:",
                ["reviews", "n", *(m.name for m in MEASURES)],
                [
                    [name, str(len(some)), *(of(some, m) for m in MEASURES)]
                    for name, some in _groups(reviews)
                ],
            ),
            _stopping(reviews),
        ]
    )


def compare(old: Results, new: Results) -> str:
    """What `new` changed, review by review, in Markdown."""
    for what in ("data", "protocol"):
        if old[what] != new[what]:
            msg = f"not the same {what}, so no pairs: {old[what]} and {new[what]}"
            raise ValueError(msg)
    was = {r["name"]: r for r in old["reviews"]}
    now = {r["name"]: r["digest"] for r in new["reviews"]}
    if now != {name: r["digest"] for name, r in was.items()}:
        msg = "not the same papers and labels in both"
        raise ValueError(msg)

    def row(name: str, some: Sequence[Screened], measure: Measure) -> list[str]:
        ours = [_value(r, measure) for r in some]
        theirs = [_value(was[r["name"]], measure) for r in some]
        change = _paired(ours, theirs, measure)
        return [name, str(len(some)), _middle(theirs), _middle(ours), change]

    head = ["n", old["program"], new["program"], "change"]
    return "\n\n".join(
        [
            table(
                f"{new['data']}, {_CHANGE}, in reviews:",
                ["measure", *head],
                [row(m.name, new["reviews"], m) for m in MEASURES],
            ),
            *(
                table(
                    f"{measure.name}:",
                    ["reviews", *head],
                    [
                        row(name, some, measure)
                        for name, some in _groups(new["reviews"])
                    ],
                )
                for measure in (READ, ATD)
            ),
        ]
    )
