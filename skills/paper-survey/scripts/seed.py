"""Seed the survey: run search queries and add must-include papers by id.

  python3 seed.py DIR --query "speculative decoding" --query "draft model llm" \
      --limit 40 --year 2019-
  python3 seed.py DIR --id 2606.13705 --id 10.18653/v1/2024.acl-long.1

`--id` takes an arXiv id, a DOI (or the URL of either) or an S2 paperId and
records the paper as a **must-include**: `store.py stats` names any that S2
does not hold or that triage discarded, and `store.py discard-rest` never
discards one.

Idempotent: re-running the same query refreshes metadata and adds only papers
not already present. Nothing is refetched (S2 responses are cached in the folder).
Each paper named and each query is saved as soon as S2 has answered it. When S2
stops answering, the run prints the command for the rest.
"""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path
from typing import Protocol, cast

from folder import Survey, SurveyError
from s2 import S2, S2Error
from world import World, say, warn


def add_must_include(client: S2, survey: Survey, ident: str) -> int:
    """Look a paper up and enter it. Returns the number of new papers."""
    p = client.lookup(ident)
    new = survey.add_named(ident, p)
    found = (p.get("title") or "")[:70] if p else "not in S2"
    warn(f"must-include {ident}: {found}")
    return new


def run_query(
    client: S2, survey: Survey, query: str, limit: int, year: str | None
) -> int:
    """One relevance search into the survey. Returns the number of new papers."""
    warn(f"searching: {query!r} (limit {limit}{f', year {year}' if year else ''})")
    hits = client.search(query, limit=limit, year=year)
    new = survey.add_search(query, hits)
    warn(f"  {len(hits)} hits, {new} new")
    return new


class _Args(Protocol):
    dir: str
    query: list[str]
    ids: list[str]
    limit: int
    year: str | None


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(
        description="seed a paper survey via S2 search and paper ids"
    )
    _ = ap.add_argument("dir")
    _ = ap.add_argument(
        "--query",
        action="append",
        default=[],
        help="repeatable; each is one S2 relevance search",
    )
    _ = ap.add_argument(
        "--id",
        action="append",
        default=[],
        dest="ids",
        metavar="ID",
        help="repeatable; a must-include paper by arXiv id, DOI or S2 paperId",
    )
    _ = ap.add_argument("--limit", type=int, default=40, help="results per query")
    _ = ap.add_argument("--year", help="S2 year range, e.g. '2019-' or '2018-2022'")
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    if not args.query and not args.ids:
        ap.error("give at least one --query or --id")

    try:
        survey = Survey.open(Path(args.dir), world)
    except SurveyError as e:
        warn(f"{e} — run: store.py init {args.dir} --question ...")
        return 1

    client = S2(world, survey.files.cache)
    work = [("--id", i) for i in args.ids] + [("--query", q) for q in args.query]
    total_new = 0
    refused: list[str] = []
    left: list[tuple[str, str]] = []
    for n, (flag, arg) in enumerate(work):
        try:
            if flag == "--id":
                total_new += add_must_include(client, survey, arg)
            else:
                total_new += run_query(client, survey, arg, args.limit, args.year)
        except S2Error as e:
            if e.code is None:  # S2 stopped answering: the rest would wait as long
                warn(f"stopped: {e}")
                left = work[n:]
                break
            refused.append(f"{flag} {arg!r}: {e}")  # S2 said no to this one only

    say(f"\nseeded: +{total_new} new papers, {len(survey.papers)} total in graph")
    named = survey.must_include
    absent = [i for i in args.ids if i in named and named[i] is None]
    if absent:
        say(
            f"not in S2: {', '.join(absent)}. Read each outside the store and name it",
            "in the footer.",
        )
    for line in refused:
        warn(f"refused: {line}")
    if left:
        rest = [x for pair in left for x in pair] + ["--limit", str(args.limit)]
        if args.year:
            rest += ["--year", args.year]
        warn(f"not done; run: seed.py {shlex.quote(args.dir)} {shlex.join(rest)}")
    if left or refused:
        return 1
    say(
        f"next: worksheet.py {args.dir} --frontier   # Pass-1 triage the new candidates"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
