#!/usr/bin/env python3
"""Seed the survey — run search queries and add must-include papers by id.

  python3 seed.py DIR --query "speculative decoding" --query "draft model llm" \
      --limit 40 --year 2019-
  python3 seed.py DIR --id 2606.13705 --id 10.18653/v1/2024.acl-long.1

`--id` takes an arXiv id, a DOI (or the URL of either) or an S2 paperId and
records the paper as a **must-include**: `store.py stats` names any that S2
does not hold or that triage discarded, and `store.py discard-rest` never
discards one.

Idempotent: re-running the same query refreshes metadata and adds only papers
not already present. Nothing is refetched (S2 responses are cached in DIR/.cache).
When S2 stops answering, the run saves what it has and prints the command for
the rest.
"""
from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2 as s2mod  # noqa: E402
import store  # noqa: E402


def add_must_include(client, papers: dict, meta: dict, ident: str) -> int:
    """Look `ident` up, enter the paper and bind the id to it (None when S2
    has no such paper). Returns the number of new nodes."""
    p = client.lookup(ident)
    if p is None:
        meta["must_include"][ident] = None
        print(f"must-include {ident}: not in S2", file=sys.stderr)
        return 0
    node, is_new = store.upsert(papers, p, role="seed", discovered_via=f"id:{ident}", round=0)
    meta["must_include"][ident] = node["paperId"]
    print(f"must-include {ident}: {(node.get('title') or '')[:70]}", file=sys.stderr)
    return int(is_new)


def run_query(client, papers: dict, meta: dict, query: str, limit: int, year) -> int:
    """One relevance search into the store. Returns the number of new nodes."""
    print(f"searching: {query!r} (limit {limit}{', year ' + year if year else ''})",
          file=sys.stderr)
    hits = client.search(query, limit=limit, year=year)
    if query not in meta["seed_queries"]:
        meta["seed_queries"].append(query)
    new = sum(store.upsert(papers, p, role="seed", discovered_via=f"search:{query}",
                           round=0)[1] for p in hits)
    print(f"  {len(hits)} hits, {new} new", file=sys.stderr)
    return new


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="seed a paper survey via S2 search and paper ids")
    ap.add_argument("dir")
    ap.add_argument("--query", action="append", default=[],
                    help="repeatable; each is one S2 relevance search")
    ap.add_argument("--id", action="append", default=[], dest="ids", metavar="ID",
                    help="repeatable; a must-include paper by arXiv id, DOI or S2 paperId")
    ap.add_argument("--limit", type=int, default=40, help="results per query")
    ap.add_argument("--year", help="S2 year range, e.g. '2019-' or '2018-2022'")
    args = ap.parse_args(argv)
    if not args.query and not args.ids:
        ap.error("give at least one --query or --id")

    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        print(f"{d} is not initialised — run: store.py init {d} --question ...",
              file=sys.stderr)
        return 1

    client = s2mod.S2(cache_dir=store.cache_dir(d))
    papers = store.load_papers(d)
    meta = store.load_meta(d)
    meta.setdefault("seed_queries", [])
    meta.setdefault("must_include", {})

    work = [("--id", i) for i in args.ids] + [("--query", q) for q in args.query]
    total_new, refused, left = 0, [], []
    for n, (flag, arg) in enumerate(work):
        try:
            if flag == "--id":
                total_new += add_must_include(client, papers, meta, arg)
            else:
                total_new += run_query(client, papers, meta, arg, args.limit, args.year)
        except s2mod.S2Error as e:
            if e.code is None:      # S2 stopped answering: the rest would wait as long
                print(f"stopped: {e}", file=sys.stderr)
                left = work[n:]
                break
            refused.append(f"{flag} {arg!r}: {e}")   # S2 answered, and said no to this one

    store.save_papers(d, papers)
    store.save_meta(d, meta)
    print(f"\nseeded: +{total_new} new papers, {len(papers)} total in graph")
    absent = [i for i in args.ids if meta["must_include"].get(i, "") is None]
    if absent:
        print(f"not in S2: {', '.join(absent)}. Read each outside the store and name it "
              f"in the footer.")
    for line in refused:
        print(f"refused: {line}", file=sys.stderr)
    if left:
        rest = [x for pair in left for x in pair] + ["--limit", str(args.limit)] \
            + (["--year", args.year] if args.year else [])
        print(f"not done; run: seed.py {shlex.quote(str(d))} {shlex.join(rest)}", file=sys.stderr)
    if left or refused:
        return 1
    print(f"next: worksheet.py {d} --frontier   # Pass-1 triage the new candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
