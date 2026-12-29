"""Bring papers into the survey: by searches, by the ids of must-includes, by titles.
And bring the dates into one that an older version made.

Each paper and each query is saved as soon as S2 has answered it, and the answers are
kept. So a run that S2 stops goes on when it is started again: what is done costs
nothing and adds nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from paper_survey.s2 import FEW_TRIES, S2, S2Error
from paper_survey.status import say_search
from paper_survey.titles import normal_title
from paper_survey.world import say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paper_survey.folder import Paper, Survey
    from paper_survey.world import World


def _add_titles(client: S2, survey: Survey, titles: Sequence[str]) -> int:
    """Look papers up by title and enter them. Returns the number of new papers. One
    that was found before is told with its grade, as it may deserve a better one: a
    paper that builds on it was read since."""
    known = {normal_title(p.title): p for p in survey.papers.values()}
    added = 0
    for title in titles:
        held = known.get(normal_title(title))
        is_new = False
        if not held and (match := client.match(title)):
            is_new = survey.add_titled(title, match) > 0
            held = survey.find(match["paperId"])
        added += is_new
        if not held:
            stands = "S2 has none of this title"
        elif is_new:
            stands = f"new, {held.title[:70]}"
        else:
            stands = f"found before, {survey.short_id(held)} {_grade_of(held)}"
        if held and survey.is_outside(held):
            stands += ", from outside the years of the survey"
        warn(f"title {title!r}: {stands}")
    return added


def _grade_of(paper: Paper) -> str:
    if paper.grade is None:
        return "without a grade"
    unread = ", set aside unread" if paper.is_set_aside_unread else ""
    return f"of grade {paper.grade}{unread}"


def _add_must_includes(client: S2, survey: Survey, idents: Sequence[str]) -> int:
    """Look papers up and enter them. Returns the number of new papers."""
    if not idents:
        return 0
    records = dict(zip(idents, client.lookup(idents), strict=True))
    new = survey.add_named(records)
    for ident, p in records.items():
        found = (p.get("title") or "")[:70] if p else "not in S2"
        warn(f"must-include {ident}: {found}")
    return new


def _run_query(client: S2, survey: Survey, query: str, limit: int) -> int:
    """One relevance search into the survey. Returns the number of new papers."""
    years = survey.config.years
    told = f", years {years.text}" if years.text else ""
    warn(f"searching: {query!r} (limit {limit}{told})")
    hits = client.search(query, limit=limit, year=years.text or None)
    new = survey.add_search(query, hits, limit, years)
    warn(f"  {len(hits)} hits, {new} new")
    return new


def complete_dates(survey: Survey, world: World) -> None:
    """Ask S2 for the dates of the papers that an older version entered, which knew only
    their years. For the commands that ask S2 for something anyway: they do not fail
    when it does not answer, and the next one asks for the rest."""
    if not (undated := survey.undated):
        return
    warn(f"asking S2 for the dates of {len(undated)} record(s), once")
    try:
        for dates in S2(world, tries=FEW_TRIES).dates(undated):
            survey.add_dates(dates)
    except S2Error as e:
        left = len(survey.undated)
        warn(f"  {left} still have only a year, until a later run asks again: {e}")


def seed(
    survey: Survey,
    client: S2,
    ids: Sequence[str],
    titles: Sequence[str],
    queries: Sequence[str],
    limit: int,
) -> int:
    """Enter papers. A query S2 refuses is reported and does not keep the others from
    being asked for; when S2 stops answering, its S2Error goes to the caller."""
    new = _add_must_includes(client, survey, ids)
    new += _add_titles(client, survey, titles)
    refused: list[str] = []
    for query in queries:
        try:
            new += _run_query(client, survey, query, limit)
        except S2Error as e:
            if e.code is None:
                raise
            refused.append(f"search {query!r}: {e}")
    say(f"seeded: +{new} new papers, {len(survey.papers)} found so far")
    absent = [i for i in ids if i in survey.must_include and not survey.must_include[i]]
    if absent:
        say(
            f"not in S2: {', '.join(absent)}. Read each by itself, and name it in the",
            "summary.",
        )
    for line in refused:
        warn(f"refused: {line}")
    say_search(survey)
    return 1 if refused else 0
