"""What the papers and meta.json say in another form in folders from before.

A folder is read as if it had been written today, and its next change writes it so. This
file can go on the day that no such folder is left, and with it what other modules do
for them. A folder keeps three forms as they are, so those are read where they are used:
authors as S2 gives them (papers.py), by what rule papers were set aside once
(reading.py), and the queries from before searches were on record (searches.py). And
folder.py moves the citations of an id that was folded. What an old folder only lacks is
read with .get().
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.papers import GRADES, IN_SURVEY, Record

if TYPE_CHECKING:
    from collections.abc import Iterable


class _OldRecord(Record, total=False):
    # In place of the grade.
    relevance: int | None
    decision: str | None
    triage_rule: str  # what set the paper aside
    # In place of `dates`.
    other_years: list[int] | None


class _Meta(TypedDict, total=False):
    traces: list[dict[str, int | None]]
    trace_partial: dict[str, dict[str, dict[str, bool]]]
    unlisted: int


_LOWEST = GRADES[0]
_BY_TITLE = "(title-reviewed)"  # ended a rule whose papers had their titles read


def bring_up_to_date(
    lines: Iterable[dict[str, object]], meta: dict[str, object]
) -> list[Record]:
    """The papers in lines of papers.jsonl as today's program writes them, and meta.json
    changed to be so. Neither changes when today's program wrote it."""
    records = [cast("_OldRecord", cast("object", line)) for line in lines]
    for r in records:
        _put_grade(r)
        _put_dates(r)
    counted = cast("_Meta", cast("object", meta))
    if "unlisted" not in counted and (unlisted := _count_unlisted(counted)):
        counted["unlisted"] = unlisted
    return [*records]


def _put_grade(r: _OldRecord) -> None:
    """A grade in place of the relevance and the decision. A paper that was kept, or was
    a maybe, is in the survey, and one that was discarded is not, whatever its
    relevance. One that was rated and still to be decided is judged anew, and its rating
    goes."""
    if "decision" not in r and "relevance" not in r:
        return
    decision, relevance = r.pop("decision", None), r.pop("relevance", None)
    rule = r.pop("triage_rule", _BY_TITLE)
    match decision:
        case "keep":
            r["grade"] = max(relevance or IN_SURVEY, IN_SURVEY)
        case "maybe":
            r["grade"] = IN_SURVEY
        case "discard":
            r["grade"] = min(relevance or _LOWEST, IN_SURVEY - 1)
        case _:
            r["grade"] = None
            return
    # A paper that a rule had set aside unread was at pass 1, like one that was read.
    # The name of the rule alone does not tell: it stayed when a reader judged a paper.
    reading = r.get("pass") or 0
    is_by_rule = (decision, relevance, reading) == ("discard", _LOWEST, 1)
    is_unread = is_by_rule and not rule.endswith(_BY_TITLE)
    r["pass"] = 0 if is_unread else max(reading, 1)


def _put_dates(r: _OldRecord) -> None:
    """The dates of the records folded into this one, of which only the years were
    known, and with all of them still to be asked for."""
    if years := r.pop("other_years", None):
        r["dates"] = [str(year) for year in years]
    if "publicationDate" not in r and "undated" not in r:
        r["undated"] = [r["paperId"], *(r.get("aliases") or [])]


def _count_unlisted(meta: _Meta) -> int:
    """How many papers the rounds counted that S2 had no reference list for, before
    papers said so themselves. arXiv had some of the lists, and Crossref was asked for
    none."""
    open_round = (meta.get("trace_partial") or {}).get("finished") or {}
    return sum(row.get("no_refs") or 0 for row in meta.get("traces") or []) + sum(
        bool(line.get("no_refs")) for line in open_round.values()
    )
