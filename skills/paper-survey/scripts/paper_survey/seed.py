"""Bring papers into the survey: by queries, by a wide search for the key terms, by the
ids of must-includes, by titles.
And bring the dates into one that an older version made.

Each paper and each query is saved as soon as S2 has answered it, and the answers are
kept. So a run that S2 stops goes on when it is started again: what is done costs
nothing and adds nothing.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from paper_survey import searches
from paper_survey.one_work import add_dates, undated
from paper_survey.s2 import FEW_TRIES, S2, S2Error
from paper_survey.status import came_in, say_search
from paper_survey.terms import Terms
from paper_survey.titles import normal_title
from paper_survey.world import say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paper_survey.folder import Survey
    from paper_survey.frame import Years
    from paper_survey.papers import Paper
    from paper_survey.s2 import Holding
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
            is_new = searches.add_titled(survey, title, match) > 0
            held = survey.find(match["paperId"])
        added += is_new
        if held:
            searches.note_looked_up(survey, held)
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
    new = searches.add_named(survey, records)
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
    new = searches.add_search(survey, query, hits, limit, years)
    warn(f"  {len(hits)} hits, {new} new")
    return new


def _in_years(years: Years) -> str:
    return f" (years {years.text})" if years.text else ""


def _holding(client: S2, terms: Terms, years: Years) -> Holding:
    warn(f"searching for every paper with {terms.text}{_in_years(years)}")
    return client.holding(terms, year=years.text or None)


def _narrow(
    client: S2, survey: Survey, terms: Terms, years: Years
) -> tuple[Terms, Holding]:
    """The better one of two searches: for these terms, and for them without `narrow`.

    That keeps papers out, which helps when a name is common in other fields and harms
    when it is only one side of the question. How many papers match does not tell these
    apart. How many of the papers that the queries found each search returns does, for
    all eight questions on which it was measured (evals/README.md)."""
    alone = Terms(terms.thing)
    wide = _holding(client, alone, years)
    if wide.is_all:
        say("--narrow is left out, as all papers with the terms alone come in")
        return alone, wide
    without = searches.found_again(survey, wide)
    if not without.of:
        say("--narrow is left out, as it takes some --query to show whether it helps")
        return alone, wide
    narrowed = _holding(client, terms, years)
    with_it = searches.found_again(survey, narrowed)
    brings = (
        f"it brings {with_it.held} of the {with_it.of} papers that the queries found, "
        f"and the terms alone {without.held}"
    )
    if with_it.held > without.held:
        say(f"--narrow is used: {brings}")
        return terms, narrowed
    say(f"--narrow is left out: {brings}")
    return alone, wide


def _run_wide_search(client: S2, survey: Survey, terms: Terms) -> int:
    """One search for all that holds the key terms. Returns the number of new papers."""
    years = survey.config.years
    # Also when it is made again: an older version took a second thing without a look.
    if asked_to_narrow := bool(terms.narrow):
        terms, found = _narrow(client, survey, terms, years)
    else:
        found = _holding(client, terms, years)
    haul = searches.add_wide_search(survey, terms, found, years)
    if found.total:
        held = f"{found.total} paper(s) have them on {found.date}"
        say(f"key terms: {held}, {came_in(haul.search)}")
    else:
        say(
            f"key terms: no paper has {terms.text}{_in_years(years)}. Each is looked",
            "for as a phrase. If some should have them, search again with shorter or",
            "more common ones, and with a comma and a space between two.",
        )
    if not found.is_all:
        papers = {p["paperId"]: p for p in (*found.most_cited, *found.newest)}
        texts = [
            f"{p.get('title') or ''} {p.get('abstract') or ''}".lower()
            for p in papers.values()
        ]
        counts = ", ".join(f'"{name}" {n}' for name, n in terms.in_texts(texts))
        say(f"  how many of these show each name: {counts}")
    if haul.taken_back:
        say(f"  {haul.taken_back} papers that only other terms had brought are out")
    again = searches.found_again(survey, found)
    if again.of and found.total:
        say(
            f"  {again.held} of the {again.of} papers that the queries found",
            "are among these",
        )
        if not found.is_all:
            say(
                "  if that is next to none, the terms are too wide: leave out the name",
                "that most have and that means other things too, and search again,",
                "which takes these back out",
            )
            if not asked_to_narrow:
                say(
                    "  or, if every paper on the question has to have a second thing",
                    "too, add its names with --narrow, which is used only if it helps",
                )
    return haul.new


def complete_dates(survey: Survey, world: World) -> None:
    """Ask S2 for the dates of the papers that an older version entered, which knew only
    their years. For the commands that ask S2 for something anyway: they do not fail
    when it does not answer, and the next one asks for the rest."""
    if not (to_ask := undated(survey)):
        return
    warn(f"asking S2 for the dates of {len(to_ask)} record(s), once")
    try:
        for dates in S2(world, tries=FEW_TRIES).dates(to_ask):
            add_dates(survey, dates)
    except S2Error as e:
        left = len(undated(survey))
        warn(f"  {left} still have only a year, until a later run asks again: {e}")


def seed(
    survey: Survey,
    client: S2,
    ids: Sequence[str],
    titles: Sequence[str],
    queries: Sequence[str],
    limit: int,
    terms: Terms | None,
) -> int:
    """Enter papers. The wide search comes after the queries, as what these found shows
    whether its terms fit. A search S2 refuses is reported and does not keep the others
    from being asked for; when S2 stops answering, its S2Error goes to the caller."""
    new = _add_must_includes(client, survey, ids)
    new += _add_titles(client, survey, titles)
    refused: list[str] = []
    asked_for = [
        (repr(query), partial(_run_query, client, survey, query, limit))
        for query in queries
    ]
    if terms:
        asked_for.append((terms.text, partial(_run_wide_search, client, survey, terms)))
    for sought, search in asked_for:
        try:
            new += search()
        except S2Error as e:
            if e.code is None:
                raise
            refused.append(f"search {sought}: {e}")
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
