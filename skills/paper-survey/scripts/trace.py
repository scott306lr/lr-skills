#!/usr/bin/env python3
"""Trace the citation graph out from the keep-pile — the survey's expansion step.

  backward: papers the sources CITE      (their references → foundations)
  forward:  papers that CITE the sources (who built on them → latest progress)

  python3 trace.py DIR --direction both            # from all keep-pile papers
  python3 trace.py DIR --direction forward --from ID1 ID2
  python3 trace.py DIR --direction backward --limit 200

Prints a SATURATION metric: of the papers this trace surfaced, the fraction
already in the graph. High saturation (new traces keep pointing back to papers
you've already seen) is the signal to stop expanding — you've found the core.

New candidates land as pass 0 (untriaged) for the next Pass-1 sweep. Edges are
recorded both ways so worksheet.py can rank candidates by how many keep-pile
papers connect to them (co-citation).

S2 often has no references yet for a fresh arXiv preprint (referenceCount 0).
For such a source, backward tracing falls back to the bibliography of its
arXiv HTML page (cached in DIR/.cache): arXiv ids found there resolve through
/paper/batch, the other entries through a title match that must be >= 0.9
similar. The summary counts the sources that had no references either way.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2 as s2mod  # noqa: E402
import store  # noqa: E402


ARXIV_HTML = "https://arxiv.org/html/{}"
_BIBITEM = re.compile(r'<li id="bib\.bib\d+" class="ltx_bibitem[^"]*">(.*?)</li>', re.S)
_BIBBLOCK = re.compile(r'<span class="ltx_bibblock[^"]*">')
_ARXIV_ID = re.compile(r"(?:arxiv[:.]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", re.I)


def fetch_arxiv_html(arxiv_id: str, cache: Path) -> str | None:
    """The arXiv HTML rendering of a paper, cached on disk; None when arXiv has
    none (no LaTeX source, or conversion failed) or the fetch fails."""
    cp = cache / f"arxiv-html-{arxiv_id.replace('/', '_')}.html"
    if cp.is_file():
        return cp.read_text()
    time.sleep(3)  # arXiv asks automated clients for at most one request per 3 s
    req = urllib.request.Request(ARXIV_HTML.format(arxiv_id),
                                 headers={"User-Agent": "paper-survey trace.py (stdlib urllib)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            page = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError):
        return None
    if _BIBITEM.search(page):  # only a page with a bibliography; a stub may fill in later
        cache.mkdir(parents=True, exist_ok=True)
        cp.write_text(page)
    return page


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_bibliography(page: str) -> list[dict]:
    """[{"title", "arxiv"}] for each LaTeXML bibliography entry. The title is the
    `ltx_bib_title` block when the style marks one, else the second block
    (authors, then title, in natbib styles); "arxiv" is None when absent."""
    out = []
    for item in _BIBITEM.findall(page):
        blocks = _BIBBLOCK.split(item)[1:]
        titled = [b for b in blocks if "ltx_bib_title" in b]
        raw = titled[0] if titled else (blocks[1] if len(blocks) > 1 else "")
        title = _text(raw).rstrip(" .,")
        ax = _ARXIV_ID.search(item)
        if title or ax:
            out.append({"title": title, "arxiv": ax.group(1) if ax else None})
    return out


def arxiv_references(client, arxiv_id: str, cache: Path) -> list[dict] | None:
    """S2 records for the bibliography of a paper's arXiv HTML page, or None
    when there is no page. Entries that resolve to nothing are dropped."""
    page = fetch_arxiv_html(arxiv_id, cache)
    if page is None:
        return None
    bib = parse_bibliography(page)
    ids = [f"ARXIV:{b['arxiv']}" for b in bib if b["arxiv"]]
    found = list(client.batch(ids)) if ids else []
    for b in bib:
        if b["arxiv"] or len(store.norm_title(b["title"])) < 16:
            continue
        p = client.match(b["title"])
        if p and store.title_similarity(p.get("title"), b["title"]) >= 0.9:
            found.append(p)
    seen, out = set(), []
    for p in found:
        if p.get("paperId") and p["paperId"] not in seen:
            seen.add(p["paperId"])
            out.append(p)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="backward/forward citation trace")
    ap.add_argument("dir")
    ap.add_argument("--direction", choices=["backward", "forward", "both"],
                    default="both")
    ap.add_argument("--from", dest="sources", nargs="*",
                    help="explicit source paperIds; default = all keep-pile papers")
    ap.add_argument("--limit", type=int, default=1000,
                    help="max references/citations to pull per source paper")
    ap.add_argument("--force", action="store_true",
                    help="re-trace sources already traced (default: skip them)")
    ap.add_argument("--max-cite", type=int, default=5000,
                    help="skip tracing FROM any source above this citation count "
                         "(generic canon explodes the graph with off-topic papers; "
                         "consume hubs as down-weighted features instead). 0 disables.")
    args = ap.parse_args(argv)

    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        print(f"{d} is not initialised", file=sys.stderr)
        return 1

    papers = store.load_papers(d)
    client = s2mod.S2(cache_dir=store.cache_dir(d))

    if args.sources:
        # Accept a full paperId or any unique id-prefix (convenience).
        sources = []
        for s in args.sources:
            pid, err = store.resolve_id(papers, s)
            if pid:
                sources.append(pid)
            else:
                print(f"warning: {err}, skipped", file=sys.stderr)
    else:
        sources = sorted(store.keep_ids(papers))
    if not sources:
        print("no source papers (keep-pile empty and no --from given). "
              "Triage some papers to decision=keep first.", file=sys.stderr)
        return 1

    dirs = ["backward", "forward"] if args.direction == "both" else [args.direction]
    flag = {"backward": "traced_back", "forward": "traced_fwd"}
    round_idx = len(store.load_meta(d).get("traces", [])) + 1  # this generation
    print(f"tracing {args.direction} from {len(sources)} source paper(s)"
          f"{'' if args.force else ' (skipping already-traced)'}…", file=sys.stderr)

    # `finished` is this round's ledger: one entry per source and direction
    # traced, with what it found. A run S2 stops answering saves it in meta, and
    # the next run of the round starts from it, so each entry is traced and
    # counted once whatever flags the next run is given.
    meta = store.load_meta(d)
    finished: dict[str, dict] = dict((meta.get("trace_partial") or {}).get("finished", {}))
    edges_added = (meta.get("trace_partial") or {}).get("edges", 0)
    new_edges: list[tuple[str, str]] = []
    skipped = 0           # sources traced in an earlier round, nothing left to do
    hub_skipped = 0       # sources skipped for exceeding --max-cite
    stopped = None        # the S2Error that ended the run early

    def take(src: str, direction: str, found: list[dict], via: str, **facts) -> None:
        """Enter one finished direction of one source: its nodes, edges, ledger line."""
        new = 0
        for p in found:
            node, is_new = store.upsert(papers, p, role=direction, discovered_via=via,
                                        round=round_idx)
            new += is_new
            new_edges.append((src, node["paperId"]) if direction == "backward"
                             else (node["paperId"], src))   # citing paper first
        papers[src][flag[direction]] = True
        finished[f"{src}:{direction}"] = {"found": len(found), "new": new, **facts}

    for i, src in enumerate(sources, 1):
        # Hub guard: never expand FROM generic canon — its huge citer pool is
        # off-topic and pollutes the graph. Consume hubs as down-weighted
        # features (worksheet IDF ranking) instead. (Inciteful degree-cap idiom.)
        cites = papers[src].get("citationCount") or 0
        if args.max_cite and cites > args.max_cite and not args.force:
            hub_skipped += 1
            papers[src]["hub_skipped"] = cites   # stats: not a pending source
            print(f"  [{i}/{len(sources)}] SKIP hub ({cites}c > {args.max_cite}): "
                  f"{(papers[src].get('title') or src)[:50]}  "
                  f"(--force or --max-cite 0 to override)", file=sys.stderr)
            continue
        # Per-direction work list: a direction this round already finished is
        # done; one an earlier round traced is skipped unless --force.
        todo = [dr for dr in dirs if f"{src}:{dr}" not in finished
                and (args.force or not papers[src].get(flag[dr]))]
        if not todo:
            skipped += not any(f"{src}:{dr}" in finished for dr in dirs)
            continue
        title = (papers[src].get("title") or src)[:60]
        print(f"  [{i}/{len(sources)}] {title}  ({'+'.join(todo)})", file=sys.stderr)
        try:
            if "backward" in todo:
                refs = list(client.references(src, limit=args.limit))
                via, facts = "ref_of", {}
                if not refs:
                    ax = (papers[src].get("externalIds") or {}).get("ArXiv")
                    fallback = arxiv_references(client, ax, store.cache_dir(d)) if ax else None
                    facts = {"no_refs": True, "recovered": bool(fallback)}
                    if fallback:
                        refs, via = fallback, "arxiv_ref_of"
                        print(f"      no S2 references; {len(refs)} from the arXiv HTML bibliography",
                              file=sys.stderr)
                take(src, "backward", refs, f"{via}:{src}", **facts)
            if "forward" in todo:
                take(src, "forward", list(client.citations(src, limit=args.limit)),
                     f"cited_by:{src}")
        except s2mod.S2Error as e:
            stopped = e
            break

    store.save_papers(d, papers)   # also keeps the hub_skipped marks
    edges_added += store.add_edges(d, new_edges)
    meta = store.load_meta(d)
    traced = len({k.rsplit(":", 1)[0] for k in finished})
    if stopped:
        meta["trace_partial"] = {"finished": finished, "edges": edges_added}
        store.save_meta(d, meta)
        print(f"stopped: {stopped}", file=sys.stderr)
        print(f"round {round_idx} is unfinished: {traced} source(s) traced so far. Re-run "
              f"to resume; the round is recorded when a run gets through.")
        return 1
    if traced == 0:
        # Nothing was expanded, so this run is no discovery round: recording it
        # would let `stats` count an empty round toward saturation it never tested.
        print(f"nothing traced: {skipped} source(s) already traced, {hub_skipped} "
              f"hub-skipped (>{args.max_cite}c). No round recorded. Add new keeps, "
              f"or --force / --max-cite 0 to re-expand.")
        return 0

    discovered = sum(f["found"] for f in finished.values())
    new_count = sum(f["new"] for f in finished.values())
    no_refs = sum(bool(f.get("no_refs")) for f in finished.values())
    unrecovered = [k.rsplit(":", 1)[0] for k, f in finished.items()
                   if f.get("no_refs") and not f.get("recovered")]
    saturation = round(1 - new_count / discovered, 3) if discovered else 1.0
    meta.pop("trace_partial", None)
    meta.setdefault("traces", []).append({
        "round": round_idx, "direction": args.direction,
        "sources": traced, "skipped": skipped,
        "hub_skipped": hub_skipped, "discovered": discovered, "new": new_count,
        "edges_added": edges_added, "saturation": saturation,
        "no_refs": no_refs, "arxiv_recovered": no_refs - len(unrecovered),
    })
    store.save_meta(d, meta)

    hub_note = f", {hub_skipped} hub(s) skipped (>{args.max_cite}c)" if hub_skipped else ""
    print(f"\ntrace done (round {round_idx}): {traced} "
          f"source(s) traced, {skipped} already-traced{hub_note} — {discovered} "
          f"refs/cites seen, {new_count} new papers, {edges_added} new edges")
    if no_refs:
        print(f"{no_refs} source(s) had no S2 references: {no_refs - len(unrecovered)} recovered "
              f"from the arXiv HTML bibliography, {len(unrecovered)} still without backward edges"
              + (": " + "; ".join((papers.get(s, {}).get("title") or s)[:50] for s in unrecovered[:5])
                 + (" …" if len(unrecovered) > 5 else "") if unrecovered else ""))
    print(f"raw-paper saturation = {saturation} (secondary — inflated by off-topic "
          f"tails). The real stop signal is NEW KEEPS this round:")
    print(f"next: triage → then `store.py stats {d}` shows new-keeps-by-round. "
          f"STOP when a traced round adds 0 new keeps (Wohlin). "
          f"`worksheet.py {d} --frontier` to triage the {len(store.frontier(papers))} untriaged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
