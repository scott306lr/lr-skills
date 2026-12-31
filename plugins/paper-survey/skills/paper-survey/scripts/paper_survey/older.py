"""Brings papers.jsonl and meta.json of an older folder to the form of today, and the
next change writes it so.

When no older folder is left this file can go, and so can all that is marked "older
folders"."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.papers import GRADES, IN_SURVEY, Record

if TYPE_CHECKING:
    from collections.abc import Iterable


class _OldRecord(Record, total=False):
    relevance: int | None
    decision: str | None
    triage_rule: str
    other_years: list[int] | None  # of the records folded into this one


class _Meta(TypedDict, total=False):
    traces: list[dict[str, int | None]]
    trace_partial: dict[str, dict[str, dict[str, bool]]]
    unlisted: int


_LOWEST = GRADES[0]
_BY_TITLE = "(title-reviewed)"  # ended a rule whose papers had their titles read


def bring_up_to_date(
    lines: Iterable[dict[str, object]], meta: dict[str, object]
) -> list[Record]:
    """The papers in lines of papers.jsonl, in the form of today. Changes `meta`, what
    meta.json holds, to that form too."""
    records = [cast("_OldRecord", cast("object", line)) for line in lines]
    for r in records:
        _put_grade(r)
        _put_dates(r)
    counted = cast("_Meta", cast("object", meta))
    if "unlisted" not in counted and (unlisted := _count_unlisted(counted)):
        counted["unlisted"] = unlisted
    return [*records]


def _put_grade(r: _OldRecord) -> None:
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
    # A paper that a rule set aside unread is at pass 1 too, and one that was judged by
    # a reader after that still names the rule.
    reading = r.get("pass") or 0
    is_by_rule = (decision, relevance, reading) == ("discard", _LOWEST, 1)
    is_unread = is_by_rule and not rule.endswith(_BY_TITLE)
    r["pass"] = 0 if is_unread else max(reading, 1)


def _put_dates(r: _OldRecord) -> None:
    if years := r.pop("other_years", None):
        r["dates"] = [str(year) for year in years]
    if "publicationDate" not in r and "undated" not in r:
        r["undated"] = [r["paperId"], *(r.get("aliases") or [])]


def _count_unlisted(meta: _Meta) -> int:
    open_round = (meta.get("trace_partial") or {}).get("finished") or {}
    return sum(row.get("no_refs") or 0 for row in meta.get("traces") or []) + sum(
        bool(line.get("no_refs")) for line in open_round.values()
    )
