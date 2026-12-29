"""Trace the citation graph out from the keep-pile: the survey's expansion step.

  backward: papers the sources CITE      (their references → foundations)
  forward:  papers that CITE the sources (who built on them → latest progress)

  python3 trace.py DIR --direction both            # from all keep-pile papers
  python3 trace.py DIR --direction forward --from ID1 ID2
  python3 trace.py DIR --direction backward --limit 200

Prints a SATURATION metric: of the papers this trace surfaced, the fraction
already in the graph. High saturation (new traces keep pointing back to papers
you've already seen) is the signal to stop expanding: you've found the core.

New candidates land as pass 0 (untriaged) for the next Pass-1 sweep. Edges are
recorded both ways so worksheet.py can rank candidates by how many keep-pile
papers connect to them (co-citation).

S2 often has no references yet for a fresh arXiv preprint (referenceCount 0).
For such a source, backward tracing falls back to the bibliography of its
arXiv HTML page (cached in DIR/.cache): arXiv ids found there resolve through
/paper/batch, the other entries through a title match that must be >= 0.9
similar. The summary counts the sources that had no references either way.

A source that arXiv did not answer for is marked as traced too, so that the survey
can converge on a machine that arXiv never answers; the summary ends with the
command that asks again. It is no evidence of saturation, though: a run that got
no other answer records no round.
"""

from __future__ import annotations

import argparse
import html
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, TypedDict, cast
from urllib.error import HTTPError

import store
from s2 import NOT_FOUND, S2, S2Error, S2Paper
from world import NO_ANSWER, World, save_text, say, warn

_BIBITEM = re.compile(
    r'<li id="bib\.bib\d+" class="ltx_bibitem[^"]*">(.*?)</li>', re.DOTALL
)
_END_OF_PAGE = "</html>"
_BIBBLOCK = re.compile(r'<span class="ltx_bibblock[^"]*">')
_ARXIV_ID = re.compile(
    r"(?:arxiv[:.]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", re.IGNORECASE
)
# arXiv asks automated clients for at most one request per 3 s.
_ARXIV_PAUSE = 3
# A title match is S2's guess: it counts from this similarity, and is not asked for
# at all when the title is too short to tell papers apart.
_SAME_TITLE = 0.9
_TELLING_TITLE = 16
_TITLES_SHOWN = 5
# The mark a node carries once a direction was traced from it.
_TRACED: dict[str, Literal["traced_back", "traced_fwd"]] = {
    "backward": "traced_back",
    "forward": "traced_fwd",
}


@dataclass(frozen=True)
class Reference:
    """One entry of a bibliography. What it does not state is ""."""

    title: str
    arxiv: str


def fetch_arxiv_html(world: World, arxiv_id: str, cache: Path) -> str | None:
    """The arXiv HTML rendering of a paper, cached on disk; "" when arXiv has
    none (no LaTeX source, or conversion failed), None when it did not answer."""
    cached = cache / f"arxiv-html-{arxiv_id.replace('/', '_')}.html"
    if cached.is_file():
        page = cached.read_text(encoding="utf-8", errors="replace")
        if _END_OF_PAGE in page:  # else half a page, left by a run that was killed
            return page
    world.wait(_ARXIV_PAUSE)
    agent = {"User-Agent": "paper-survey trace.py (stdlib urllib)"}
    try:
        answer = world.fetch(f"arxiv.org/html/{arxiv_id}", None, agent)
    except HTTPError as e:
        return "" if e.code == NOT_FOUND else None
    except NO_ANSWER:
        return None
    page = answer.decode("utf-8", errors="replace")
    if _BIBITEM.search(page):  # a page without a bibliography may gain one later
        save_text(cached, page)
    return page


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_bibliography(page: str) -> list[Reference]:
    """The entries of a LaTeXML bibliography. The title is the `ltx_bib_title`
    block when the style marks one, else the second block (authors, then title, in
    natbib styles)."""
    out: list[Reference] = []
    for item in _BIBITEM.finditer(page):
        entry = item.group(1)
        blocks = _BIBBLOCK.split(entry)[1:]
        titled = [b for b in blocks if "ltx_bib_title" in b] or blocks[1:]
        title = _text(titled[0]).rstrip(" .,") if titled else ""
        arxiv = _ARXIV_ID.search(entry)
        if title or arxiv:
            out.append(Reference(title, arxiv.group(1) if arxiv else ""))
    return out


def arxiv_references(client: S2, page: str) -> list[S2Paper]:
    """S2 records for the bibliography of an arXiv HTML page. Entries that resolve
    to nothing are dropped."""
    bibliography = parse_bibliography(page)
    found = client.batch([f"ARXIV:{b.arxiv}" for b in bibliography if b.arxiv])
    for b in bibliography:
        if b.arxiv or len(store.norm_title(b.title)) < _TELLING_TITLE:
            continue
        p = client.match(b.title)
        if p and store.title_similarity(p.get("title"), b.title) >= _SAME_TITLE:
            found.append(p)
    return list({p["paperId"]: p for p in found}.values())


Papers = dict[str, "_Node"]


class _Node(TypedDict, total=False):
    title: str | None
    citationCount: int | None
    externalIds: dict[str, str] | None
    decision: str | None
    traced_back: bool
    traced_fwd: bool
    hub_skipped: int


class _Found(TypedDict, total=False):
    """What tracing one direction of one source gave."""

    found: int
    new: int
    no_refs: bool
    recovered: bool
    unanswered: bool  # by arXiv, so nobody knows what there was to find


class _Partial(TypedDict):
    finished: dict[str, _Found]  # "SOURCE:DIRECTION" -> what it gave
    edges: int


class _History(TypedDict, total=False):
    """The part of meta.json that trace.py writes."""

    traces: list[dict[str, object]]
    trace_partial: _Partial  # a round that S2 cut short


class _Args(Protocol):
    dir: str
    direction: str
    sources: list[str]
    limit: int
    force: bool
    max_cite: int


def _source(key: str) -> str:
    return key.rpartition(":")[0]


def say_unanswered(d: Path, nodes: Papers, finished: dict[str, _Found]) -> None:
    """Name the sources arXiv did not answer for, and how to ask again. After the
    round nothing in the survey remembers them."""
    sources = [_source(key) for key, f in finished.items() if f.get("unanswered")]
    if not sources:
        return
    titles = "; ".join((nodes.get(src, {}).get("title") or src)[:50] for src in sources)
    again = ["trace.py", str(d), "--direction", "backward", "--force", "--from"]
    say(
        f"arXiv did not answer for {len(sources)} source(s) without S2 references:",
        f"{titles}. To ask again, once no round is unfinished:",
        f"`{shlex.join([*again, *sources])}`",
    )


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="backward/forward citation trace")
    _ = ap.add_argument("dir")
    _ = ap.add_argument("--direction", choices=[*_TRACED, "both"], default="both")
    _ = ap.add_argument(
        "--from",
        dest="sources",
        nargs="*",
        default=[],
        help="explicit source paperIds; default = all keep-pile papers",
    )
    _ = ap.add_argument(
        "--limit",
        type=int,
        default=1000,
        help="max references/citations to pull per source paper",
    )
    _ = ap.add_argument(
        "--force",
        action="store_true",
        help="re-trace sources already traced (default: skip them)",
    )
    _ = ap.add_argument(
        "--max-cite",
        type=int,
        default=5000,
        help=(
            "skip tracing FROM any source above this citation count (generic canon "
            "explodes the graph with off-topic papers; consume hubs as down-weighted "
            "features instead). 0 disables."
        ),
    )
    args = cast("_Args", cast("object", ap.parse_args(argv)))
    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        warn(f"{d} is not initialised")
        return 1

    papers = store.load_papers(d)
    raw = cast("dict[str, dict[str, object]]", papers)
    nodes = cast("Papers", cast("object", papers))
    if args.sources:
        # Accept a full paperId or any unique id-prefix (convenience).
        named: dict[str, None] = {}
        for s in args.sources:
            pid, err = store.resolve_id(papers, s)
            if pid:
                named[pid] = None
            else:
                warn(f"warning: {err}, skipped")
        sources = list(named)
    else:
        sources = sorted(store.keep_ids(papers))
    if not sources:
        warn(
            "no source papers (keep-pile empty and no --from given).",
            "Triage some papers to decision=keep first.",
        )
        return 1

    meta = store.load_meta(d)
    history = cast("_History", cast("object", meta))
    partial = history.get("trace_partial")
    round_number = len(history.get("traces", [])) + 1
    # A run S2 stops answering saves this ledger, and the next run of the round starts
    # from it, so each source and direction is traced and counted once whatever flags
    # the next run is given.
    finished = partial["finished"] if partial else {}
    new_edges: list[tuple[str, str]] = []

    def take(src: str, direction: str, found: list[S2Paper], via: str) -> _Found:
        """Enter one finished direction of one source. Returns its ledger line."""
        new = 0
        for p in cast("list[dict[str, object]]", cast("object", found)):
            node, is_new = store.upsert(raw, p, direction, f"{via}:{src}", round_number)
            new += is_new
            pid = cast("str", node["paperId"])
            new_edges.append((src, pid) if direction == "backward" else (pid, src))
        nodes[src][_TRACED[direction]] = True
        line = finished[f"{src}:{direction}"] = {"found": len(found), "new": new}
        return line

    def sources_traced() -> int:
        """How many sources got an answer, whatever it was."""
        return len({_source(k) for k, f in finished.items() if not f.get("unanswered")})

    client = S2(world, store.cache_dir(d))
    ways = [w for w in _TRACED if args.direction in (w, "both")]
    skipped = 0  # sources traced in an earlier round, nothing left to do
    hub_skipped = 0  # sources skipped for exceeding --max-cite
    stopped = None  # the S2Error that ended the run early
    warn(
        f"tracing {args.direction} from {len(sources)} source paper(s)"
        + ("…" if args.force else " (skipping already-traced)…")
    )
    for i, src in enumerate(sources, 1):
        # Hub guard: never expand FROM generic canon, whose huge citer pool is
        # off-topic and pollutes the graph. Consume hubs as down-weighted
        # features (worksheet IDF ranking) instead. (Inciteful degree-cap idiom.)
        node = nodes[src]
        cites = node.get("citationCount") or 0
        title = node.get("title") or src
        if args.max_cite and cites > args.max_cite and not args.force:
            hub_skipped += 1
            node["hub_skipped"] = cites  # stats: not a pending source
            warn(
                f"  [{i}/{len(sources)}] SKIP hub ({cites}c > {args.max_cite}):",
                f"{title[:50]}  (--force or --max-cite 0 to override)",
            )
            continue
        # What this round already finished is done; what an earlier round traced
        # is skipped unless --force.
        todo = [
            w
            for w in ways
            if f"{src}:{w}" not in finished and (args.force or not node.get(_TRACED[w]))
        ]
        if not todo:
            skipped += not any(f"{src}:{w}" in finished for w in ways)
            continue
        warn(f"  [{i}/{len(sources)}] {title[:60]}  ({'+'.join(todo)})")
        try:
            if "backward" in todo:
                refs = list(client.references(src, limit=args.limit))
                arxiv = (node.get("externalIds") or {}).get("ArXiv")
                if refs:
                    _ = take(src, "backward", refs, "ref_of")
                else:
                    page: str | None = ""
                    if arxiv:
                        page = fetch_arxiv_html(world, arxiv, store.cache_dir(d))
                        refs = arxiv_references(client, page or "")
                    if refs:
                        warn(
                            f"      no S2 references; {len(refs)}",
                            "from the arXiv HTML bibliography",
                        )
                    line = take(src, "backward", refs, "arxiv_ref_of")
                    line["no_refs"], line["recovered"] = True, bool(refs)
                    line["unanswered"] = page is None
            if "forward" in todo:
                citers = list(client.citations(src, limit=args.limit))
                _ = take(src, "forward", citers, "cited_by")
        except S2Error as e:
            stopped = e
            break

    store.save_papers(d, raw)  # also keeps the hub_skipped marks
    edges_added = store.add_edges(d, new_edges)
    edges_added += partial["edges"] if partial else 0
    # Read again, since `store.py init` may have changed it in the meantime.
    meta = store.load_meta(d)
    history = cast("_History", cast("object", meta))
    if stopped:
        history["trace_partial"] = {"finished": finished, "edges": edges_added}
        store.save_meta(d, meta)
        warn(f"stopped: {stopped}")
        say(
            f"round {round_number} is unfinished: {sources_traced()} source(s)",
            "traced so far. Re-run to resume; the round is recorded when a run gets",
            "through.",
        )
        say_unanswered(d, nodes, finished)
        return 1
    discovered = sum(f.get("found", 0) for f in finished.values())
    new = sum(f.get("new", 0) for f in finished.values())
    no_refs = sum(f.get("no_refs", False) for f in finished.values())
    lost = [
        _source(key)
        for key, f in finished.items()
        if f.get("no_refs") and not f.get("recovered")
    ]
    saturation = round(1 - new / discovered, 3) if discovered else 1.0
    _ = history.pop("trace_partial", None)  # finished now
    if sources_traced():
        history.setdefault("traces", []).append(
            {
                "round": round_number,
                "direction": args.direction,
                "sources": sources_traced(),
                "skipped": skipped,
                "hub_skipped": hub_skipped,
                "discovered": discovered,
                "new": new,
                "edges_added": edges_added,
                "saturation": saturation,
                "no_refs": no_refs,
                "arxiv_recovered": no_refs - len(lost),
            }
        )
    store.save_meta(d, meta)
    if not sources_traced():
        # Nothing was looked at, so this run is no discovery round: recording it
        # would let `stats` count an empty round toward saturation it never tested.
        say(
            f"nothing traced: {skipped} source(s) already traced, {hub_skipped}",
            f"hub-skipped (>{args.max_cite}c). No round recorded. Add new keeps,",
            "or --force / --max-cite 0 to re-expand.",
        )
        say_unanswered(d, nodes, finished)
        return 0

    hub_note = ""
    if hub_skipped:
        hub_note = f", {hub_skipped} hub(s) skipped (>{args.max_cite}c)"
    say(
        f"\ntrace done (round {round_number}): {sources_traced()}",
        f"source(s) traced, {skipped} already-traced{hub_note} — {discovered}",
        f"refs/cites seen, {new} new papers, {edges_added} new edges",
    )
    if no_refs:
        titles = [nodes.get(src, {}).get("title") or src for src in lost]
        names = "; ".join(title[:50] for title in titles[:_TITLES_SHOWN])
        say(
            f"{no_refs} source(s) had no S2 references: {no_refs - len(lost)}",
            "recovered from the arXiv HTML bibliography,",
            f"{len(lost)} still without backward edges"
            + (f": {names}" if lost else "")
            + (" …" if len(lost) > _TITLES_SHOWN else ""),
        )
    say_unanswered(d, nodes, finished)
    # The rule of store.frontier, which worksheet.py --frontier lists. It has no types
    # yet, so basedpyright refuses a call to it from here.
    untriaged = sum(not r.get("pass") for r in raw.values())
    say(
        f"raw-paper saturation = {saturation} (secondary — inflated by",
        "off-topic tails). The real stop signal is NEW KEEPS this round:",
    )
    say(
        f"next: triage → then `store.py stats {d}` shows new-keeps-by-round.",
        "STOP when a traced round adds 0 new keeps (Wohlin).",
        f"`worksheet.py {d} --frontier` to triage the {untriaged} untriaged.",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
