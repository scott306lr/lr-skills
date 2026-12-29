#!/usr/bin/env python3
"""Emit a Pass-1 triage worksheet + graph stats for the human/agent to judge.

  python3 worksheet.py DIR --frontier          # untriaged (pass 0), markdown
  python3 worksheet.py DIR --frontier --top 30 # cap the list
  python3 worksheet.py DIR --frontier --compact  # one line per paper, for large frontiers
  python3 worksheet.py DIR --discarded --keyword hybrid,deltanet  # revisit discards after a scope change
  python3 worksheet.py DIR --graph             # foundational/hub papers by co-citation
  python3 worksheet.py DIR --keeps             # the current keep-pile

Every view starts with the survey's target (`store.py init --target`), so a
triage call weighs a paper against what the survey serves, not just its topic.

The frontier is RANKED by an IDF-weighted connection score to the keep-pile
(Adamic/Adar): a candidate connected to your keeps scores higher when the
*shared reference* is rare, and near-zero when it's generic canon (ReAct,
Chain-of-Thought). This stops ubiquitous hubs from dominating the ranking —
the standard bibliometric fix (van Eck & Waltman; Inciteful). `↔N` is the raw
count of connected keeps (shown alongside), `w=` is the IDF-weighted score.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import store  # noqa: E402


_conn_and_score = store.keep_connections  # shared with store.py discard-rest


def _authors_short(rec) -> str:
    names = store.author_names(rec)
    if not names:
        return "?"
    first = names[0].split()[-1] if names[0] else "?"
    return first + (" et al." if len(names) > 1 else "")


def _snippet(rec, n=240) -> str:
    tldr = (rec.get("tldr") or {})
    text = tldr.get("text") if isinstance(tldr, dict) else None
    text = text or rec.get("abstract") or ""
    text = " ".join(text.split())
    return (text[:n] + "…") if len(text) > n else text


def _row_block(rec, rank, conn_n, w) -> str:
    ext = rec.get("externalIds") or {}
    arxiv = ext.get("ArXiv")
    doi = ext.get("DOI")
    link = f"https://arxiv.org/abs/{arxiv}" if arxiv else (
        f"https://doi.org/{doi}" if doi else rec.get("url", ""))
    tag = f"w={w:.2f} · ↔{conn_n} keeps · " if conn_n else ""
    return (
        f"### {rank}. {rec.get('title')}\n"
        f"- {_authors_short(rec)}, {rec.get('year')} · {rec.get('venue') or 'preprint'} · "
        f"{tag}{rec.get('citationCount')} cites (infl {rec.get('influentialCitationCount', '?')})\n"
        f"- id `{rec['paperId']}` · via {rec.get('discovered_via', '?')} · {link}\n"
        f"- {_snippet(rec) or '(no abstract/tldr)'}\n"
    )


def target_header(d: Path) -> str:
    """'# target: …' line for the top of every view, or '' when no target is set."""
    t = store.load_meta(d).get("target")
    return f"# target: {t}" if t else ""


def _matches(rec, kw_inc, kw_exc) -> bool:
    """Title keyword filter: keep if it matches any include term (or none given)
    and no exclude term. Case-insensitive substring."""
    title = (rec.get("title") or "").lower()
    if kw_exc and any(x in title for x in kw_exc):
        return False
    if kw_inc and not any(x in title for x in kw_inc):
        return False
    return True


def _row_compact(rec, conn_n) -> str:
    """`id8|conn|year|cites|title` — the line format store.py set-many reads back
    by id prefix, so a large frontier fits in one screen of output."""
    return (f"{rec['paperId'][:8]}|{conn_n}|{rec.get('year')}|"
            f"{rec.get('citationCount')}|{(rec.get('title') or '')[:110]}")


def cmd_frontier(d: Path, top, kw_inc, kw_exc, min_conn, compact=False) -> int:
    papers = store.load_papers(d)
    edges = store.load_edges(d)
    keeps = store.keep_ids(papers)
    conn, score = _conn_and_score(papers, edges, keeps)
    front = store.frontier(papers)
    if kw_inc or kw_exc:
        front = [r for r in front if _matches(r, kw_inc, kw_exc)]
    if min_conn:
        front = [r for r in front if len(conn.get(r["paperId"], ())) >= min_conn]
    # Rank: IDF-weighted connection score (hub-robust), then raw citation count.
    front.sort(key=lambda r: (-score.get(r["paperId"], 0.0),
                              -(r.get("citationCount") or 0)))
    shown = front[:top] if top else front
    if compact:
        print(f"# {len(front)} untriaged (showing {len(shown)}) — id8|conn|year|cites|title. "
              f"Decide with: store.py set-many {d} <<< 'id8 REL DECISION [THREAD]'")
        for rec in shown:
            print(_row_compact(rec, len(conn.get(rec["paperId"], ()))))
        return 0
    filt = []
    if kw_inc: filt.append(f"keyword={','.join(kw_inc)}")
    if kw_exc: filt.append(f"exclude={','.join(kw_exc)}")
    if min_conn: filt.append(f"min-conn={min_conn}")
    print(f"# Pass-1 triage worksheet — {len(front)} untriaged"
          f"{' [' + '; '.join(filt) + ']' if filt else ''} (showing {len(shown)})\n")
    print("Ranked by IDF-weighted connection to keeps (w=); generic hubs discounted.\n"
          "For each: skim title/abstract, set relevance (1-5) + decision. Apply with:\n"
          "`store.py set DIR <id> --relevance N --decision D --pass 1`\n")
    for i, rec in enumerate(shown, 1):
        print(_row_block(rec, i, len(conn.get(rec["paperId"], ())),
                         score.get(rec["paperId"], 0.0)))
    return 0


def cmd_discarded(d: Path, top, kw_inc, kw_exc) -> int:
    """Discarded papers matching a title filter, in --compact form, so a scope
    change (a new thread, a newly relevant architecture) can recover what an
    earlier round judged off-topic. Re-decide with store.py set-many."""
    papers = store.load_papers(d)
    conn, score = _conn_and_score(papers, store.load_edges(d), store.keep_ids(papers))
    rows = [r for r in papers.values() if r.get("decision") == "discard" and _matches(r, kw_inc, kw_exc)]
    rows.sort(key=lambda r: (-score.get(r["paperId"], 0.0), -(r.get("citationCount") or 0)))
    shown = rows[:top] if top else rows
    print(f"# {len(rows)} discarded paper(s) matching the filter (showing {len(shown)}) — "
          f"id8|conn|year|cites|title. Re-decide with: store.py set-many {d}")
    for rec in shown:
        print(_row_compact(rec, len(conn.get(rec["paperId"], ()))))
    return 0


def cmd_graph(d: Path, top: int | None) -> int:
    papers = store.load_papers(d)
    edges = store.load_edges(d)
    keeps = store.keep_ids(papers)
    conn, score = _conn_and_score(papers, edges, keeps)
    ranked = [r for r in papers.values() if conn.get(r["paperId"])]
    # Rank by IDF-weighted score, not raw count — topical hubs rise, canon sinks.
    ranked.sort(key=lambda r: -score.get(r["paperId"], 0.0))
    shown = ranked[:top] if top else ranked
    print(f"# Graph hubs — IDF-weighted connection to the {len(keeps)}-paper keep-pile\n")
    print("High weighted score = shared with a TIGHT cluster of keeps (likely "
          "on-topic foundational). Generic canon (ReAct, CoT) is down-weighted "
          "even when many keeps cite it.\n")
    for r in shown:
        n = len(conn.get(r["paperId"], ()))
        flag = "keep" if r["paperId"] in keeps else (r.get("decision") or "untriaged")
        print(f"- w={score.get(r['paperId'], 0.0):>4.2f} ↔{n:>2} · [{flag:9}] "
              f"{r.get('year')} · {r.get('citationCount'):>6}c · "
              f"{r.get('title')}  `{r['paperId'][:10]}`")
    return 0


def cmd_core(d: Path, budget: int) -> int:
    """Suggest the deep-read (Pass-2) shortlist: keeps not yet at pass 2, ranked by
    centrality × relevance. Centrality = IDF-weighted connection to the keep-pile
    (load-bearing in THIS map, not globally famous). The human still sets the final
    set — see the judgment reminders below."""
    papers = store.load_papers(d)
    edges = store.load_edges(d)
    keeps = store.keep_ids(papers)
    _, score = _conn_and_score(papers, edges, keeps)
    queue = [r for r in papers.values()
             if r.get("decision") == "keep" and (r.get("pass") or 0) < 2]
    # blended core score: relevance dominates, centrality lifts/breaks ties; the
    # 0.2 floor keeps a high-relevance but graph-isolated keep from vanishing.
    def core(r):
        rel = r.get("relevance") or 3
        return rel * (0.2 + score.get(r["paperId"], 0.0))
    queue.sort(key=core, reverse=True)
    shown = queue[:budget]
    print(f"# Deep-read (Pass-2) shortlist — top {len(shown)} of {len(queue)} "
          f"keeps below pass 2, by centrality × relevance\n")
    for i, r in enumerate(shown, 1):
        print(f"{i:>2}. rel={r.get('relevance') or '-'} · w={score.get(r['paperId'], 0.0):>4.2f} · "
              f"{r.get('year')} · {r.get('title')}  `{r['paperId'][:10]}`")
    print("\n**Before you fan out readers — judgment the ranking can't do:**")
    print("- **Cover each sub-thread**, not just the top of the list "
          "(one central paper per cluster).")
    print("- **Include the strongest COUNTER-papers**, even if lower-ranked — a "
          "deep-read set of only supporters is confirmation bias.")
    print("- Budget is yours; role sets depth. Then: one reader per sub-thread "
          "(6-10 papers each, reader-prompt.md), full text via arxiv.org/html.")
    return 0


def cmd_keeps(d: Path) -> int:
    papers = store.load_papers(d)
    keeps = [r for r in papers.values() if r.get("decision") == "keep"]
    keeps.sort(key=lambda r: (-(r.get("relevance") or 0), r.get("pass") or 0))
    print(f"# Keep-pile — {len(keeps)} papers\n")
    for r in keeps:
        print(f"- rel={r.get('relevance') or '-'} pass {r.get('pass') or 0} · "
              f"{r.get('year')} · {r.get('title')}  `{r['paperId'][:10]}`")
    action = [r for r in keeps if (r.get("pass") or 0) < 2]
    if action:
        print(f"\n## Action queue — {len(action)} keep(s) not yet deep-read (pass < 2)")
        for r in action:
            print(f"- {r.get('title')}  `{r['paperId'][:10]}`")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="triage worksheet + graph stats")
    ap.add_argument("dir")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--frontier", action="store_true", help="untriaged worksheet (default)")
    g.add_argument("--graph", action="store_true", help="hub/foundational papers")
    g.add_argument("--keeps", action="store_true", help="current keep-pile + action queue")
    g.add_argument("--core", action="store_true",
                   help="deep-read (Pass-2) shortlist by centrality × relevance")
    g.add_argument("--discarded", action="store_true",
                   help="discarded papers matching --keyword/--exclude, compact rows")
    ap.add_argument("--top", type=int, help="cap the number shown")
    ap.add_argument("--budget", type=int, default=10, help="--core: shortlist size")
    ap.add_argument("--keyword", help="--frontier/--discarded: comma-separated title include "
                    "terms (any-match), e.g. 'repl,kernel,stateful'")
    ap.add_argument("--exclude", help="--frontier/--discarded: comma-separated title exclude "
                    "terms, e.g. 'SWE-,benchmark,survey'")
    ap.add_argument("--min-conn", type=int, help="frontier only: require ≥N connected keeps")
    ap.add_argument("--compact", action="store_true",
                    help="frontier only: one 'id8|conn|year|cites|title' line per paper")
    args = ap.parse_args(argv)
    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        print(f"{d} is not initialised", file=sys.stderr)
        return 1
    if target_header(d):
        print(target_header(d))
    if args.graph:
        return cmd_graph(d, args.top)
    if args.keeps:
        return cmd_keeps(d)
    if args.core:
        return cmd_core(d, args.budget)
    kw_inc = [x.strip().lower() for x in args.keyword.split(",")] if args.keyword else None
    kw_exc = [x.strip().lower() for x in args.exclude.split(",")] if args.exclude else None
    if args.discarded:
        return cmd_discarded(d, args.top, kw_inc, kw_exc)
    return cmd_frontier(d, args.top, kw_inc, kw_exc, args.min_conn, args.compact)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
