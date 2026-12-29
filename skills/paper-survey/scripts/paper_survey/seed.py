"""Bring papers into the survey: by searches, and by the ids of must-includes.

Each paper and each query is saved as soon as S2 has answered it, and the answers are
kept. So a run that S2 stops goes on when it is started again: what is done costs
nothing and adds nothing.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from paper_survey.s2 import S2, S2Error
from paper_survey.status import say_search
from paper_survey.world import say, warn

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paper_survey.folder import Survey


def _add_must_include(client: S2, survey: Survey, ident: str) -> int:
    """Look a paper up and enter it. Returns the number of new papers."""
    p = client.lookup(ident)
    new = survey.add_named(ident, p)
    found = (p.get("title") or "")[:70] if p else "not in S2"
    warn(f"must-include {ident}: {found}")
    return new


def _run_query(
    client: S2, survey: Survey, query: str, limit: int, year: str | None
) -> int:
    """One relevance search into the survey. Returns the number of new papers."""
    warn(f"searching: {query!r} (limit {limit}{f', year {year}' if year else ''})")
    hits = client.search(query, limit=limit, year=year)
    new = survey.add_search(query, hits)
    warn(f"  {len(hits)} hits, {new} new")
    return new


def seed(
    survey: Survey,
    client: S2,
    ids: Sequence[str],
    queries: Sequence[str],
    limit: int,
    year: str | None,
) -> int:
    """Enter papers. An id or query S2 refuses is reported and does not keep the others
    from being asked for; when S2 stops answering, its S2Error goes to the caller."""
    new = 0
    refused: list[str] = []
    asked = [(f"id {i!r}", partial(_add_must_include, client, survey, i)) for i in ids]
    for query in queries:
        run = partial(_run_query, client, survey, query, limit, year)
        asked.append((f"search {query!r}", run))
    for what, ask in asked:
        try:
            new += ask()
        except S2Error as e:
            if e.code is None:
                raise
            refused.append(f"{what}: {e}")
    say(f"seeded: +{new} new papers, {len(survey.papers)} in the survey")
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
