#!/usr/bin/env python3
"""The survey store — the citation graph that plays wayfinder's 'map' role.

Layout of a survey dir:
  papers.jsonl   one node per line, keyed by paperId (metadata + triage fields)
  edges.jsonl    one edge per line: {"src","dst","rel"} — src CITES dst
  meta.json      survey question and target, seed queries, trace history, config
  .cache/        raw S2 responses (never refetched)
  notes/         per-paper @citekey.md notes
  SUMMARY.md     the deliverable

Triage fields on a node (owned by the human, never clobbered by a refetch):
  relevance  1-5 | null      how relevant to MY focus (5 = core)
  decision   keep|maybe|discard|null
  pass       0-3              highest reading pass done (0 = untriaged/unread)
  role       seed|backward|forward   how it entered the graph (first touch)
  thread     str | null       sub-thread id (meta.json "threads"); drives the atlas lanes

Duplicates (same arXiv id, DOI, or normalised title + year) collapse onto the
first node at upsert time; the later paperId is kept in the node's `aliases`.

CLI:
  python3 store.py init        DIR --question "..." [--target "..."] [--query q ...]
                               [--thread ID:NAME[:SUB]] [--thread-keywords ID=kw1,kw2]
                               [--field NAME[:HELP]] [--facet NAME=V1,V2] [--facet-rule NAME=TEXT]
  python3 store.py stats       DIR [--k 2] [--provenance]
  python3 store.py set         DIR PAPERID [--relevance N] [--decision D] [--pass P] [--thread T]
  python3 store.py set-many    DIR < decisions.txt   # lines: ID REL DECISION [THREAD]
  python3 store.py discard-rest DIR (--max-conn 1 | --all --reviewed) [--unless-title REGEX] [--dry-run]
  python3 store.py dupes       DIR [--merge | --fuzzy [--threshold 0.9]]
  python3 store.py merge       DIR KEEP_ID DROP_ID [DROP_ID ...]
  python3 store.py list        DIR [--decision D] [--pass P] [--min-relevance N]
"""
from __future__ import annotations

import difflib
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

TRIAGE_DEFAULTS = {"relevance": None, "decision": None, "pass": 0, "role": None,
                   "thread": None}
# S2 metadata fields we persist on a node.
META_KEYS = ("title", "year", "authors", "venue", "citationCount",
             "referenceCount", "influentialCitationCount", "externalIds",
             "url", "abstract", "tldr")


# -- paths -----------------------------------------------------------------
def papers_path(d: Path) -> Path: return d / "papers.jsonl"
def edges_path(d: Path) -> Path:  return d / "edges.jsonl"
def meta_path(d: Path) -> Path:   return d / "meta.json"
def cache_dir(d: Path) -> Path:   return d / ".cache"
def notes_dir(d: Path) -> Path:   return d / "notes"


# -- authors ---------------------------------------------------------------
def author_names(rec: dict) -> list[str]:
    a = rec.get("authors") or []
    if a and isinstance(a[0], dict):
        return [x.get("name", "") for x in a]
    return list(a)


# -- node normalisation ----------------------------------------------------
def _node_from_s2(p: dict) -> dict:
    node = {"paperId": p["paperId"]}
    for k in META_KEYS:
        if k == "authors":
            node["authors"] = author_names(p)
        elif k in p:
            node[k] = p[k]
    return node


# -- load / save -----------------------------------------------------------
def load_papers(d: Path) -> dict[str, dict]:
    fp = papers_path(d)
    out: dict[str, dict] = {}
    if fp.is_file():
        for line in fp.read_text().splitlines():
            line = line.strip()
            if line:
                r = json.loads(line)
                out[r["paperId"]] = r
    return out


def save_papers(d: Path, papers: dict[str, dict]) -> None:
    fp = papers_path(d)
    tmp = fp.with_suffix(".jsonl.tmp")
    # Stable order: relevance desc, then citationCount desc — keeps diffs sane.
    rows = sorted(papers.values(),
                  key=lambda r: (-(r.get("relevance") or 0),
                                 -(r.get("citationCount") or 0),
                                 r.get("paperId", "")))
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(fp)


def norm_title(t: Optional[str]) -> str:
    """Lower-case alphanumerics only, so punctuation/case variants of one title match."""
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def title_similarity(a: Optional[str], b: Optional[str]) -> float:
    """difflib ratio of two normalised titles (1.0 = same up to case/punctuation)."""
    return difflib.SequenceMatcher(None, norm_title(a), norm_title(b)).ratio()


def dedupe_keys(rec: dict) -> list[str]:
    """Identity keys that mark two S2 records as the same work (S2 sometimes
    issues several paperIds for one arXiv paper, or for a paper and its
    renamed revision)."""
    ext = rec.get("externalIds") or {}
    keys = []
    if ext.get("ArXiv"):
        keys.append("arxiv:" + str(ext["ArXiv"]).lower())
    if ext.get("DOI"):
        keys.append("doi:" + str(ext["DOI"]).lower())
    t = norm_title(rec.get("title"))
    if len(t) >= 24:  # short titles ("Mixture-of-Experts") collide by accident
        keys.append(f"title:{t}:{rec.get('year')}")
    return keys


def find_duplicate(papers: dict[str, dict], rec: dict) -> Optional[dict]:
    want = set(dedupe_keys(rec))
    if not want:
        return None
    for node in papers.values():
        if node.get("paperId") != rec.get("paperId") and want & set(dedupe_keys(node)):
            return node
    return None


def upsert(papers: dict[str, dict], s2rec: dict, role: Optional[str] = None,
           discovered_via: Optional[str] = None,
           round: Optional[int] = None) -> tuple[dict, bool]:
    """Insert or refresh a node. Triage fields are preserved on an existing
    node; only S2 metadata is refreshed. `round` stamps the discovery generation
    (0 = seed) on NEW nodes so saturation can be measured as new-keeps-per-round
    (Wohlin 2014). A record that duplicates an existing node (see dedupe_keys)
    is folded into it as an alias, so callers must use node["paperId"], not
    the record's id. Returns (node, is_new)."""
    pid = s2rec.get("paperId")
    if not pid:
        raise ValueError("record has no paperId")
    fresh = _node_from_s2(s2rec)
    if pid in papers:
        node = papers[pid]
        node.update(fresh)  # refresh metadata only
        return node, False
    dup = next((n for n in papers.values() if pid in (n.get("aliases") or [])), None) \
        or find_duplicate(papers, fresh)
    if dup is not None:
        if pid not in dup.setdefault("aliases", []):
            dup["aliases"].append(pid)
        return dup, False
    node = {**fresh, **TRIAGE_DEFAULTS,
            "role": role, "discovered_via": discovered_via, "round": round,
            "added": time.strftime("%Y-%m-%d")}
    papers[pid] = node
    return node, True


# -- edges -----------------------------------------------------------------
def load_edges(d: Path) -> set[tuple[str, str]]:
    fp = edges_path(d)
    out: set[tuple[str, str]] = set()
    if fp.is_file():
        for line in fp.read_text().splitlines():
            line = line.strip()
            if line:
                e = json.loads(line)
                out.add((e["src"], e["dst"]))
    return out


def add_edges(d: Path, new: Iterable[tuple[str, str]]) -> int:
    """Append (src cites dst) edges, deduped against what's on disk."""
    have = load_edges(d)
    added = 0
    with edges_path(d).open("a") as fh:
        for src, dst in new:
            if src == dst or (src, dst) in have:
                continue
            have.add((src, dst))
            fh.write(json.dumps({"src": src, "dst": dst, "rel": "cites"}) + "\n")
            added += 1
    return added


# -- meta ------------------------------------------------------------------
def load_meta(d: Path) -> dict:
    fp = meta_path(d)
    return json.loads(fp.read_text()) if fp.is_file() else {}


def save_meta(d: Path, meta: dict) -> None:
    meta_path(d).write_text(json.dumps(meta, indent=2, ensure_ascii=False))


# -- convenience -----------------------------------------------------------
def keep_ids(papers: dict[str, dict]) -> set[str]:
    return {pid for pid, r in papers.items() if r.get("decision") == "keep"}


def must_include(papers: dict[str, dict], meta: dict) -> dict[str, Optional[dict]]:
    """The papers the human named (`seed.py --id`), by the id given: the node,
    or None for one S2 does not hold. Follows a node folded into another."""
    out: dict[str, Optional[dict]] = {}
    for ident, pid in (meta.get("must_include") or {}).items():
        if pid is None:
            out[ident] = None
        else:
            out[ident] = papers.get(pid) or next(
                (r for r in papers.values() if pid in (r.get("aliases") or [])), None)
    return out


def frontier(papers: dict[str, dict]) -> list[dict]:
    """Untriaged nodes (pass 0) — the edge of the known."""
    return [r for r in papers.values() if (r.get("pass") or 0) == 0]


def resolve_id(papers: dict[str, dict], token: str) -> tuple[Optional[str], str]:
    """Resolve a full paperId or a unique id-prefix. Returns (pid, error)."""
    if token in papers:
        return token, ""
    matches = [pid for pid in papers if pid.startswith(token)]
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, f"not in graph: {token}"
    return None, f"ambiguous prefix {token!r} ({len(matches)} matches)"


def idf(cites) -> float:
    """Inverse-log citation weight (Adamic/Adar). A reference cited by everyone
    contributes ~nothing; a niche one dominates. Floored so ≤3-cite papers don't
    blow up / divide by zero."""
    return 1.0 / math.log(max(cites or 0, 3))


def keep_connections(papers: dict[str, dict], edges: set[tuple[str, str]],
                     keeps: set[str]) -> tuple[dict[str, set[str]], dict[str, float]]:
    """Return (conn, score):
      conn[pid]  = set of keep-pile papers pid connects to (raw ↔count)
      score[pid] = Σ over those connections of 1/log(citations(shared reference))
    In a (citer→cited) edge the CITED paper is the shared reference, so we always
    discount by the cited endpoint's citation count — which down-weights both
    generic-canon candidates (keeps→canon) and connections through mega-keeps."""
    conn: dict[str, set[str]] = {}
    score: dict[str, float] = {}
    for src, dst in edges:
        w = idf((papers.get(dst) or {}).get("citationCount")) if dst in papers else 0.0
        if src in keeps and dst in papers:                 # keep → dst (backward)
            conn.setdefault(dst, set()).add(src)
            score[dst] = score.get(dst, 0.0) + w
        if dst in keeps and src in papers:                 # src → keep (forward)
            conn.setdefault(src, set()).add(dst)
            score[src] = score.get(src, 0.0) + w
    return conn, score


def _untraced_keeps(papers: dict[str, dict]) -> list[str]:
    """Keeps not yet traced in both directions — the next round's sources."""
    return [pid for pid, r in papers.items() if r.get("decision") == "keep"
            and not r.get("hub_skipped")
            and not (r.get("traced_back") and r.get("traced_fwd"))]


def title_has_any(rec: dict, keywords: Iterable[str]) -> bool:
    """Case-insensitive substring match of any keyword in the title (the same
    test worksheet.py --keyword applies)."""
    title = (rec.get("title") or "").lower()
    return any(k.lower() in title for k in keywords)


def counted_traces(meta: dict) -> list[dict]:
    """Trace records that count as a discovery round: ones that traced at least
    one source. A run where every source was already traced or hub-skipped
    surfaced nothing, so it is no evidence of saturation."""
    return [t for t in meta.get("traces", [])
            if t.get("round") is not None and (t.get("sources") or 0) > 0]


# -- CLI -------------------------------------------------------------------
def _cmd_init(args) -> int:
    d = Path(args.dir)
    d.mkdir(parents=True, exist_ok=True)
    cache_dir(d).mkdir(exist_ok=True)
    notes_dir(d).mkdir(exist_ok=True)
    meta = load_meta(d)
    meta.setdefault("created", time.strftime("%Y-%m-%d"))
    meta["question"] = args.question or meta.get("question", "")
    if args.target:
        meta["target"] = args.target
    if args.query:
        meta.setdefault("seed_queries", [])
        for q in args.query:
            if q not in meta["seed_queries"]:
                meta["seed_queries"].append(q)
    meta.setdefault("traces", [])
    # Survey config read by notes.py (fields, facets) and atlas.py (threads).
    # Re-running init with more flags adds to it; a repeated name replaces.
    for spec in args.field or []:
        name, _, help_ = spec.partition(":")
        fields = [f for f in meta.get("fields", []) if f["name"] != name.strip()]
        meta["fields"] = fields + [{"name": name.strip(), "help": help_.strip()}]
    for spec in args.facet or []:
        name, _, vals = spec.partition("=")
        meta.setdefault("facets", {})[name.strip()] = [v.strip() for v in vals.split(",") if v.strip()]
    for spec in args.thread or []:
        tid, _, rest = spec.partition(":")
        tname, _, sub_ = rest.partition(":")
        old = (meta.get("threads") or {}).get(tid.strip()) or {}
        meta.setdefault("threads", {})[tid.strip()] = {**old, "name": tname.strip() or tid.strip(),
                                                       "sub": sub_.strip()}
    # Validate the specs that name an existing thread/facet before writing anything.
    errors = []
    for spec in args.thread_keywords or []:
        tid, _, kws = spec.partition("=")
        th = (meta.get("threads") or {}).get(tid.strip())
        if th is None:
            errors.append(f"--thread-keywords {spec!r}: no thread {tid.strip()!r} "
                          f"(define it with --thread ID:NAME)")
            continue
        th["keywords"] = [k.strip() for k in kws.split(",") if k.strip()]
    for spec in args.facet_rule or []:
        name, _, rule = spec.partition("=")
        if name.strip() not in (meta.get("facets") or {}):
            errors.append(f"--facet-rule {spec[:40]!r}: no facet {name.strip()!r} "
                          f"(define it with --facet NAME=V1,V2)")
            continue
        meta.setdefault("facet_rules", {})[name.strip()] = rule.strip()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print("nothing written", file=sys.stderr)
        return 1
    save_meta(d, meta)
    if not papers_path(d).is_file():
        papers_path(d).write_text("")
    if not edges_path(d).is_file():
        edges_path(d).write_text("")
    print(f"initialised survey at {d}")
    print(f"  question: {meta['question'] or '(unset)'}")
    if meta.get("target"):
        print(f"  target: {meta['target']}")
    print(f"  seed queries: {meta.get('seed_queries', [])}")
    if meta.get("fields"):
        print(f"  survey fields: {[f['name'] for f in meta['fields']]}")
    if meta.get("facets"):
        print(f"  facets: {meta['facets']}")
    if meta.get("threads"):
        names = ", ".join(f"{k}={v['name']}" + (f" [{','.join(v['keywords'])}]" if v.get("keywords") else "")
                          for k, v in meta["threads"].items())
        print(f"  threads: {names}")
    return 0


def _cmd_stats(args) -> int:
    d = Path(args.dir)
    papers = load_papers(d)
    edges = load_edges(d)
    n = len(papers)
    by_dec: dict[str, int] = {}
    by_pass: dict[int, int] = {}
    for r in papers.values():
        by_dec[r.get("decision") or "—"] = by_dec.get(r.get("decision") or "—", 0) + 1
        p = r.get("pass") or 0
        by_pass[p] = by_pass.get(p, 0) + 1
    print(f"survey: {d}")
    print(f"  papers: {n}   edges: {len(edges)}   frontier (pass 0): {len(frontier(papers))}")
    print(f"  decision: " + ", ".join(f"{k}={v}" for k, v in sorted(by_dec.items())))
    print(f"  pass:     " + ", ".join(f"{k}={v}" for k, v in sorted(by_pass.items())))

    # Wohlin saturation: NEW KEEPS per discovery generation (0 = seed). The stop
    # rule is a generation that adds zero new keeps — measured on keeps, not on
    # raw papers (raw-paper saturation is inflated by off-topic citation tails).
    keeps_by_round: dict = {}
    for r in papers.values():
        if r.get("decision") == "keep":
            rd = r.get("round")
            keeps_by_round[rd if rd is not None else "?"] = \
                keeps_by_round.get(rd if rd is not None else "?", 0) + 1
    if keeps_by_round:
        order = sorted(keeps_by_round, key=lambda k: (k == "?", k))
        print("  new keeps by round: " +
              ", ".join(f"r{k}={keeps_by_round[k]}" for k in order))

    meta = load_meta(d)
    traces = meta.get("traces", [])

    # Convergence recommendation (Wohlin/SYMBALS): count consecutive most-recent
    # TRACED rounds that added 0 new keeps; stop at k consecutive empty rounds.
    k = getattr(args, "k", 2) or 2
    traced_rounds = [t["round"] for t in counted_traces(meta)]
    if traced_rounds:
        empty_streak = 0
        for r in reversed(traced_rounds):
            if keeps_by_round.get(r, 0) == 0:
                empty_streak += 1
            else:
                break
        if empty_streak >= k:
            print(f"  ► SATURATED: {empty_streak} consecutive traced round(s) added "
                  f"0 new keeps (k={k}). Stop looping; move to deep reads.")
        elif empty_streak > 0 and not _untraced_keeps(papers):
            # The last round added no keeps, so there is nothing new to trace:
            # another plain trace records no round and the streak can never reach k.
            print(f"  ► converging, stalled: {empty_streak}/{k} empty traced round(s) and "
                  f"no untraced keeps. Either accept saturation at k={empty_streak} and "
                  f"say so in the provenance footer, or test it: `trace.py --force "
                  f"--from <latest keeps>` (or seed a new phrasing) to run one more round.")
        elif empty_streak > 0:
            print(f"  ► converging: {empty_streak}/{k} empty traced round(s). "
                  f"Loop {k - empty_streak} more; STOP if it stays 0.")
        else:
            print(f"  ► keep looping: last traced round added new keeps. Trace the "
                  f"newly-added keeps, triage, re-check.")
    elif traces:
        print("  ► convergence signal unavailable: traces predate round-stamping. "
              "New rounds will show new-keeps-by-round.")

    if traces:
        last = traces[-1]
        print(f"  last trace: {last.get('direction')} from {last.get('sources')} src "
              f"→ {last.get('discovered')} found, {last.get('new')} new raw papers "
              f"(raw-paper saturation {last.get('saturation')} — secondary signal)")
    # Thread keywords mark what is on-thesis now; discards that match them were
    # judged under an earlier, narrower scope and deserve a second look.
    discards = [r for r in papers.values() if r.get("decision") == "discard"]
    for tid, th in (meta.get("threads") or {}).items():
        kws = th.get("keywords") or []
        hits = sum(title_has_any(r, kws) for r in discards) if kws else 0
        if hits:
            print(f"  ► thread {tid} keywords match {hits} discarded paper(s); review them: "
                  f"`worksheet.py {d} --discarded --keyword {','.join(kws)}`")
    must = must_include(papers, meta)
    absent = [i for i, r in must.items() if r is None]
    dropped = [i for i, r in must.items() if r and r.get("decision") == "discard"]
    if absent:
        print(f"  must-include not in S2: {', '.join(absent)}. Read each outside the "
              f"store and name it in the footer.")
    if dropped:
        print(f"  ► must-include discarded: {', '.join(dropped)}. Re-triage "
              f"(`store.py set`), or say in the footer why it is out.")
    if getattr(args, "provenance", False):
        print()
        print(provenance(d, papers, edges, meta, keeps_by_round, by_dec, k))
    return 0


def provenance(d: Path, papers, edges, meta, keeps_by_round, by_dec, k) -> str:
    """Markdown block for SUMMARY.md's provenance footer, so the coverage
    numbers come from the store rather than from memory."""
    traces = counted_traces(meta)
    order = sorted((r for r in keeps_by_round if r != "?"), key=int)
    passes: dict[int, int] = {}
    for r in papers.values():
        if r.get("decision") == "keep":
            passes[r.get("pass") or 0] = passes.get(r.get("pass") or 0, 0) + 1
    lines = [
        f"- **Store:** `{d}`: {len(papers)} papers, {len(edges)} citation edges.",
        f"- **Seeding:** {len(meta.get('seed_queries', []))} queries.",
        f"- **Tracing:** {len(traces)} counted round(s); new keeps by round: "
        + ", ".join(f"r{x}={keeps_by_round[x]}" for x in order) + f" (stop rule k={k}).",
        "- **Triage:** " + ", ".join(f"{v} {kk}" for kk, v in sorted(by_dec.items())) + ".",
        "- **Keep-pile depth:** " + ", ".join(f"pass {p}: {n}" for p, n in sorted(passes.items())) + ".",
    ]
    unread = [r for r in meta.get("auto_rules", []) if not r.get("reviewed")]
    seen = [r for r in meta.get("auto_rules", []) if r.get("reviewed")]
    for rule in unread:
        lines.append(f"- **Rule-based discard ({rule.get('date')}):** {rule.get('count')} frontier "
                     f"papers with ≤{rule.get('max_conn')} keep connections"
                     + (f" and titles not matching `{rule['unless_title']}`" if rule.get("unless_title") else "")
                     + " were discarded without a per-paper read.")
    if seen:
        lines.append(f"- **Title-reviewed bulk discards:** {sum(r.get('count') or 0 for r in seen)} papers "
                     f"in {len(seen)} batch(es), read in the compact worksheet and judged off-topic.")
    must = must_include(papers, meta)
    if must:
        absent = [i for i, r in must.items() if r is None]
        dropped = [i for i, r in must.items() if r and r.get("decision") == "discard"]
        held = len({r["paperId"] for r in must.values() if r})
        lines.append(f"- **Must-include:** {held + len(absent)} paper(s) named by id"
                     + (f"; not in S2: {', '.join(absent)}" if absent else "")
                     + (f"; discarded: {', '.join(dropped)}" if dropped else "") + ".")
    dup = sum(len(r.get("aliases") or []) for r in papers.values())
    if dup:
        lines.append(f"- **Duplicates folded:** {dup} S2 record(s) merged into existing nodes as aliases.")
    return "\n".join(lines)


def _cmd_set(args) -> int:
    d = Path(args.dir)
    papers = load_papers(d)
    if args.paperid not in papers:
        print(f"no such paper: {args.paperid}", file=sys.stderr)
        return 1
    r = papers[args.paperid]
    if args.relevance is not None:
        r["relevance"] = args.relevance
    if args.decision is not None:
        r["decision"] = args.decision
    if getattr(args, "pass") is not None:
        r["pass"] = getattr(args, "pass")
    if args.thread is not None:
        r["thread"] = args.thread or None
    save_papers(d, papers)
    print(f"updated {args.paperid[:12]}…: relevance={r.get('relevance')} "
          f"decision={r.get('decision')} pass={r.get('pass')} thread={r.get('thread')}")
    return 0


def _cmd_set_many(args) -> int:
    """Apply many Pass-1 decisions in one write. Each stdin line is
    `ID REL DECISION [THREAD]` (ID may be a unique prefix; '#' starts a comment).
    Every line is validated before anything is written, so a typo aborts the
    whole batch instead of leaving it half-applied."""
    d = Path(args.dir)
    papers = load_papers(d)
    rows, errors = [], []
    for n, line in enumerate(sys.stdin, 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) not in (3, 4):
            errors.append(f"line {n}: want 'ID REL DECISION [THREAD]', got {line!r}")
            continue
        pid, err = resolve_id(papers, parts[0])
        if err:
            errors.append(f"line {n}: {err}")
            continue
        if parts[1] not in "12345" or len(parts[1]) != 1:
            errors.append(f"line {n}: relevance must be 1-5, got {parts[1]!r}")
            continue
        if parts[2] not in ("keep", "maybe", "discard"):
            errors.append(f"line {n}: decision must be keep|maybe|discard, got {parts[2]!r}")
            continue
        rows.append((pid, int(parts[1]), parts[2], parts[3] if len(parts) == 4 else None))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print(f"nothing written ({len(errors)} bad line(s))", file=sys.stderr)
        return 1
    for pid, rel, dec, thread in rows:
        r = papers[pid]
        r["relevance"], r["decision"] = rel, dec
        r["pass"] = max(r.get("pass") or 0, args.pass_ or 1)
        if thread:
            r["thread"] = thread
    save_papers(d, papers)
    tally: dict[str, int] = {}
    for _, _, dec, _ in rows:
        tally[dec] = tally.get(dec, 0) + 1
    print(f"set {len(rows)} paper(s): " + ", ".join(f"{k}={v}" for k, v in sorted(tally.items()))
          + f"; frontier now {len(frontier(papers))}")
    return 0


def _cmd_discard_rest(args) -> int:
    """Discard the low-connection tail of the frontier by rule (or, with --all,
    the whole remaining frontier after a title read), and record the rule in
    meta.json so the provenance footer reports it. Papers whose title matches
    --unless-title stay on the frontier for a per-paper look, as does every
    must-include paper: a rule never discards what the human named."""
    if args.all and not args.reviewed:
        print("--all discards the whole frontier, so it needs --reviewed: read every "
              "remaining title first (worksheet.py --frontier --compact)", file=sys.stderr)
        return 1
    if args.all == (args.max_conn is not None):
        print("give exactly one of --max-conn N or --all", file=sys.stderr)
        return 1
    d = Path(args.dir)
    papers = load_papers(d)
    conn, _ = keep_connections(papers, load_edges(d), keep_ids(papers))
    pat = re.compile(args.unless_title, re.I) if args.unless_title else None
    named = {r["paperId"] for r in must_include(papers, load_meta(d)).values() if r}
    hit = [r for r in frontier(papers)
           if (args.all or len(conn.get(r["paperId"], ())) <= args.max_conn)
           and r["paperId"] not in named
           and not (pat and pat.search(r.get("title") or ""))]
    spared = len(frontier(papers)) - len(hit)
    if args.dry_run:
        print(f"would discard {len(hit)}; {spared} stay on the frontier")
        return 0
    rule = {"date": time.strftime("%Y-%m-%d"), "max_conn": args.max_conn, "all": args.all,
            "unless_title": args.unless_title, "count": len(hit), "reviewed": args.reviewed}
    for r in hit:
        r.update(decision="discard", relevance=1)
        r["pass"] = 1
        r["triage_rule"] = ("discard-rest all" if args.all else f"discard-rest max_conn={args.max_conn}") \
            + (" (title-reviewed)" if args.reviewed else "")
    save_papers(d, papers)
    meta = load_meta(d)
    meta.setdefault("auto_rules", []).append(rule)
    save_meta(d, meta)
    print(f"discarded {len(hit)} by rule; {spared} stay on the frontier for a per-paper look")
    return 0


_DECISION_RANK = {"keep": 3, "maybe": 2, "discard": 1, None: 0}


def merge_nodes(d: Path, papers: dict[str, dict], keep: str, drops: list[str]) -> int:
    """Fold `drops` into `keep`: their ids become aliases, the strongest triage
    (decision, relevance, pass) and any thread survive, and every edge is
    rewritten onto `keep` (self-loops and repeats dropped). Returns edges changed."""
    k = papers[keep]
    for pid in drops:
        r = papers.pop(pid)
        if _DECISION_RANK.get(r.get("decision"), 0) > _DECISION_RANK.get(k.get("decision"), 0):
            k["decision"] = r["decision"]
        k["relevance"] = max(k.get("relevance") or 0, r.get("relevance") or 0) or None
        k["pass"] = max(k.get("pass") or 0, r.get("pass") or 0)
        k["thread"] = k.get("thread") or r.get("thread")
        for flag in ("traced_back", "traced_fwd"):
            k[flag] = k.get(flag) or r.get(flag)
        k.setdefault("aliases", [])
        for a in [pid] + (r.get("aliases") or []):
            if a not in k["aliases"] and a != keep:
                k["aliases"].append(a)
    remap = {pid: keep for pid in drops}
    old = load_edges(d)
    new = {(remap.get(a, a), remap.get(b, b)) for a, b in old}
    new = {(a, b) for a, b in new if a != b}
    edges_path(d).write_text("".join(json.dumps({"src": a, "dst": b, "rel": "cites"}) + "\n"
                                     for a, b in sorted(new)))
    return len(old ^ new)


def _canonical(papers: dict[str, dict], pids: list[str]) -> str:
    """The node a duplicate group folds into: best decision, then deepest pass,
    then most cited."""
    return max(pids, key=lambda p: (_DECISION_RANK.get(papers[p].get("decision"), 0),
                                    papers[p].get("pass") or 0,
                                    papers[p].get("citationCount") or 0))


def _cmd_merge(args) -> int:
    d = Path(args.dir)
    papers = load_papers(d)
    ids = []
    for tok in [args.keep] + args.drop:
        pid, err = resolve_id(papers, tok)
        if err:
            print(err, file=sys.stderr)
            return 1
        ids.append(pid)
    keep, drops = ids[0], [p for p in ids[1:] if p != ids[0]]
    changed = merge_nodes(d, papers, keep, drops)
    save_papers(d, papers)
    print(f"merged {len(drops)} node(s) into {keep[:10]} ({papers[keep].get('title')}); "
          f"{changed} edge record(s) rewritten. Merge or delete the dropped papers' notes by hand.")
    return 0


def fuzzy_pairs(papers: dict[str, dict], threshold: float = 0.9) -> list[tuple[float, str, str]]:
    """Node pairs whose normalised titles are at least `threshold` similar and
    whose years are equal or adjacent: the near-duplicates (a one-word title
    change, a record missing its arXiv id) that dedupe_keys cannot see.
    Returns (similarity, pid_a, pid_b), most similar first.

    Candidates must share one of each other's three rarest title words, so a
    4,750-paper store compares thousands of pairs, not millions."""
    rows = {pid: (norm_title(r.get("title")), r.get("year"),
                  set(re.findall(r"[a-z0-9]+", (r.get("title") or "").lower())))
            for pid, r in papers.items()}
    rows = {pid: x for pid, x in rows.items() if len(x[0]) >= 24}  # same floor as dedupe_keys
    postings: dict[str, list[str]] = {}
    for pid, (_, _, words) in rows.items():
        for w in words:
            postings.setdefault(w, []).append(pid)
    out = []
    for pa, (ta, ya, words) in rows.items():
        rare = sorted(words, key=lambda w: (len(postings[w]), w))[:3]
        cands = {pb for w in rare for pb in postings[w] if pb > pa}   # each pair once
        sm = difflib.SequenceMatcher(None)
        sm.set_seq2(ta)                                    # seq2 is the cached side
        for pb in cands:
            tb, yb, _ = rows[pb]
            if ya is not None and yb is not None and abs(ya - yb) > 1:
                continue
            # ratio() <= 2*min/(la+lb): skip pairs whose lengths alone rule them out.
            if 2 * min(len(ta), len(tb)) / (len(ta) + len(tb)) < threshold:
                continue
            sm.set_seq1(tb)
            if sm.quick_ratio() >= threshold:
                r = sm.ratio()
                if r >= threshold:
                    out.append((r, pa, pb))
    return sorted(out, key=lambda x: -x[0])


def _cmd_dupes(args) -> int:
    """Report nodes that share an identity key (arXiv id, DOI, title+year).
    New stores fold these at upsert; this finds ones that predate that.
    --fuzzy reports near-identical titles instead, and never merges."""
    papers = load_papers(Path(args.dir))
    if args.fuzzy:
        if args.merge:
            print("--fuzzy only reports; fold the pairs you confirm with "
                  "`store.py merge DIR KEEP DROP`", file=sys.stderr)
            return 1
        pairs = fuzzy_pairs(papers, args.threshold)
        for sim, a, b in pairs:
            keep = _canonical(papers, [a, b])
            drop = b if keep == a else a
            print(f"{sim:.3f}  merge {keep[:10]} {drop[:10]}?")
            for pid in (keep, drop):
                r = papers[pid]
                print(f"  [{r.get('decision') or '—':7}] p{r.get('pass') or 0} {pid[:10]}  "
                      f"{r.get('year')}  {r.get('title')}")
        print(f"\n{len(pairs)} fuzzy pair(s) at similarity >= {args.threshold}. Check each, then "
              f"`store.py merge {args.dir} KEEP DROP`", file=sys.stderr)
        return 0
    groups: dict[str, list[str]] = {}
    for pid, r in papers.items():
        for k in dedupe_keys(r):
            groups.setdefault(k, []).append(pid)
    seen: set[frozenset] = set()
    n = 0
    for k, pids in sorted(groups.items()):
        fs = frozenset(pids)
        if len(pids) < 2 or fs in seen:
            continue
        seen.add(fs)
        n += 1
        if args.merge:
            if not all(p in papers for p in pids):
                continue  # already folded by an earlier group this run
            keep = _canonical(papers, pids)
            merge_nodes(Path(args.dir), papers, keep, [p for p in pids if p != keep])
            print(f"merged {k}: kept {keep[:10]} ({papers[keep].get('title')})")
            continue
        print(f"{k}")
        for pid in pids:
            r = papers[pid]
            print(f"  [{r.get('decision') or '—':7}] p{r.get('pass') or 0} {pid[:10]}  "
                  f"{r.get('year')}  {r.get('title')}")
    if args.merge:
        save_papers(Path(args.dir), papers)
    print(f"\n{n} duplicate group(s){' merged' if args.merge else ''}", file=sys.stderr)
    return 0


def _cmd_list(args) -> int:
    d = Path(args.dir)
    papers = load_papers(d)
    rows = list(papers.values())
    if args.decision:
        rows = [r for r in rows if r.get("decision") == args.decision]
    if getattr(args, "pass") is not None:
        rows = [r for r in rows if (r.get("pass") or 0) == getattr(args, "pass")]
    if args.min_relevance is not None:
        rows = [r for r in rows if (r.get("relevance") or 0) >= args.min_relevance]
    rows.sort(key=lambda r: (-(r.get("relevance") or 0), -(r.get("citationCount") or 0)))
    for r in rows:
        rel = r.get("relevance")
        print(f"[{r.get('decision') or '—':7}] rel={rel if rel is not None else '-'} "
              f"p{r.get('pass') or 0} {r.get('citationCount'):>6}c  "
              f"{r.get('year')}  {r['paperId'][:10]}  {r.get('title')}")
    print(f"\n{len(rows)} paper(s)", file=sys.stderr)
    return 0


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="paper-survey store")
    sub = ap.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init"); i.add_argument("dir")
    i.add_argument("--question", default=""); i.add_argument("--query", action="append")
    i.add_argument("--target", help="what the survey serves (the system, architecture or "
                   "experiment); worksheet.py prints it atop every triage view")
    i.add_argument("--field", action="append", metavar="NAME[:HELP]",
                   help="a Survey-fields bullet every deep-read note answers (repeatable)")
    i.add_argument("--facet", action="append", metavar="NAME=V1,V2,...",
                   help="a frontmatter enum every deep-read note sets (repeatable)")
    i.add_argument("--thread", action="append", metavar="ID:NAME[:SUBTITLE]",
                   help="a sub-thread; papers get it via set/set-many, it becomes an atlas lane")
    i.add_argument("--thread-keywords", action="append", metavar="ID=KW1,KW2",
                   help="title keywords that mark a thread's papers (repeatable; replaces "
                        "that thread's list); stats then counts discards that match them")
    i.add_argument("--facet-rule", action="append", metavar="NAME=TEXT",
                   help="how readers choose a facet's value; note scaffolds and "
                        "`notes.py brief` show it (repeatable)")
    i.set_defaults(fn=_cmd_init)

    s = sub.add_parser("stats"); s.add_argument("dir")
    s.add_argument("--k", type=int, default=2,
                   help="consecutive empty traced rounds required to call saturation")
    s.add_argument("--provenance", action="store_true",
                   help="also print the markdown provenance block for SUMMARY.md")
    s.set_defaults(fn=_cmd_stats)

    st = sub.add_parser("set"); st.add_argument("dir"); st.add_argument("paperid")
    st.add_argument("--relevance", type=int, choices=range(1, 6))
    st.add_argument("--decision", choices=["keep", "maybe", "discard"])
    st.add_argument("--pass", type=int, choices=range(0, 4))
    st.add_argument("--thread", help="sub-thread id (meta.json 'threads'); '' clears it")
    st.set_defaults(fn=_cmd_set)

    sm = sub.add_parser("set-many", help="apply 'ID REL DECISION [THREAD]' lines from stdin")
    sm.add_argument("dir")
    sm.add_argument("--pass", dest="pass_", type=int, default=1, choices=range(1, 4),
                    help="pass to stamp (never lowers an existing pass)")
    sm.set_defaults(fn=_cmd_set_many)

    dr = sub.add_parser("discard-rest", help="rule-based discard of the low-connection frontier tail")
    dr.add_argument("dir")
    dr.add_argument("--max-conn", type=int,
                    help="discard frontier papers with at most this many connected keeps")
    dr.add_argument("--all", action="store_true",
                    help="discard the whole remaining frontier (needs --reviewed)")
    dr.add_argument("--unless-title", help="regex; matching titles stay on the frontier")
    dr.add_argument("--dry-run", action="store_true")
    dr.add_argument("--reviewed", action="store_true",
                    help="you read these titles (e.g. in --compact) and judged them off-topic; "
                         "the provenance footer says so instead of 'without a per-paper read'")
    dr.set_defaults(fn=_cmd_discard_rest)

    du = sub.add_parser("dupes", help="report nodes sharing an arXiv id, DOI or title")
    du.add_argument("dir")
    du.add_argument("--merge", action="store_true",
                    help="fold each group into its best-triaged node (see merge)")
    du.add_argument("--fuzzy", action="store_true",
                    help="report pairs with near-identical titles, same or adjacent year "
                         "(report only; fold confirmed pairs with merge)")
    du.add_argument("--threshold", type=float, default=0.9,
                    help="--fuzzy: minimum normalised-title similarity (difflib ratio)")
    du.set_defaults(fn=_cmd_dupes)

    mg = sub.add_parser("merge", help="fold duplicate nodes the heuristics missed into one")
    mg.add_argument("dir"); mg.add_argument("keep"); mg.add_argument("drop", nargs="+")
    mg.set_defaults(fn=_cmd_merge)

    ls = sub.add_parser("list"); ls.add_argument("dir")
    ls.add_argument("--decision", choices=["keep", "maybe", "discard"])
    ls.add_argument("--pass", type=int, choices=range(0, 4))
    ls.add_argument("--min-relevance", type=int, choices=range(1, 6))
    ls.set_defaults(fn=_cmd_list)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
