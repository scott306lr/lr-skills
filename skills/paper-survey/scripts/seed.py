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
When S2 stops answering, the run saves what it has and prints the command for
the rest.
"""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path
from typing import Protocol, cast

import store
from s2 import S2, S2Error, S2Paper
from world import World, say, warn

Papers = dict[str, dict[str, object]]


def _enter(papers: Papers, p: S2Paper, via: str) -> tuple[str, bool]:
    """Add a paper to the store. Returns the id of the node it became, and whether
    that is new."""
    record = cast("dict[str, object]", cast("object", p))
    node, is_new = store.upsert(
        papers, record, role="seed", discovered_via=via, round=0
    )
    return cast("str", node["paperId"]), is_new


def add_must_include(
    client: S2, papers: Papers, named: dict[str, str | None], ident: str
) -> int:
    """Look `ident` up, enter the paper and bind the id to it (None when S2
    has no such paper). Returns the number of new nodes."""
    p = client.lookup(ident)
    if p is None:
        named[ident] = None
        warn(f"must-include {ident}: not in S2")
        return 0
    named[ident], new = _enter(papers, p, f"id:{ident}")
    warn(f"must-include {ident}: {(p.get('title') or '')[:70]}")
    return int(new)


def run_query(
    client: S2, papers: Papers, query: str, limit: int, year: str | None
) -> int:
    """One relevance search into the store. Returns the number of new nodes."""
    warn(f"searching: {query!r} (limit {limit}{f', year {year}' if year else ''})")
    hits = client.search(query, limit=limit, year=year)
    new = sum(_enter(papers, p, f"search:{query}")[1] for p in hits)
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

    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        warn(f"{d} is not initialised — run: store.py init {d} --question ...")
        return 1

    client = S2(world, store.cache_dir(d))
    loaded = store.load_papers(d)
    papers = cast("Papers", loaded)
    meta = store.load_meta(d)
    meta.setdefault("seed_queries", [])
    meta.setdefault("must_include", {})
    queries = cast("list[str]", meta["seed_queries"])
    named = cast("dict[str, str | None]", meta["must_include"])
    work = [("--id", i) for i in args.ids] + [("--query", q) for q in args.query]
    total_new = 0
    refused: list[str] = []
    left: list[tuple[str, str]] = []
    for n, (flag, arg) in enumerate(work):
        try:
            if flag == "--id":
                total_new += add_must_include(client, papers, named, arg)
            else:
                total_new += run_query(client, papers, arg, args.limit, args.year)
                if arg not in queries:
                    queries.append(arg)
        except S2Error as e:
            if e.code is None:  # S2 stopped answering: the rest would wait as long
                warn(f"stopped: {e}")
                left = work[n:]
                break
            refused.append(f"{flag} {arg!r}: {e}")  # S2 said no to this one only

    store.save_papers(d, papers)
    store.save_meta(d, meta)
    say(f"\nseeded: +{total_new} new papers, {len(papers)} total in graph")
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
