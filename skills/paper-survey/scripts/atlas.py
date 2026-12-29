#!/usr/bin/env python3
"""Render the survey as an interactive atlas: one timeline lane per sub-thread,
citation links between the mapped works, a per-paper detail panel, and tabs
for progression / insights / open questions / possibilities / methods / a
free-form table / research groups.

  python3 atlas.py DIR                       # DIR/atlas.json → DIR/atlas.html
  python3 atlas.py DIR --out page.html --initial <notekey>
  python3 atlas.py DIR --import-summary      # SUMMARY.md lists → empty card sections
  python3 atlas.py --diff OLD.html NEW.html  # what changed between two built pages

The standard atlas has every view in STANDARD_VIEWS; the build lists the ones
missing so a survey's deliverable is complete. Research groups come from
DIR/authors.json (`authors.py DIR`).

The page is assembled from assets/atlas/: page.html (markup), *.css, and the
JS modules in MODULES order, sharing one scope. To add a view, write a module
that calls addTab() (see core.js), add it to MODULES, and feed it from build().

What lands on the map: every note whose frontmatter `thread:` names a thread
in meta.json "threads" (set them with `store.py init --thread ID:NAME:SUB`,
and per paper with `store.py set-many` or the note itself). Detail fields come
from the note's `## Survey fields` and `## Interrogation` bullets.

DIR/atlas.json is optional; every key in it is optional:
  title, eyebrow, lede, footer, initial      page text; initial = note key selected first
  shape  {"facet": NAME, "label": TEXT, "map": {VALUE: circle|diamond|half|square|dot}}
  ring   {"facet": NAME, "label": TEXT, "solid": [VALUES], "dashed": [VALUES]}
  filters [{"facet": NAME, "label": TEXT}]    extra facet filters, also shown as detail pills
  badge  {"facet": NAME, "map": {VALUE: TEXT}}  short marker after a work's timeline label
  background_threads [IDS]                   lanes of context works (no "not deep-read" flag)
  detail [FIELD NAMES]                       detail-panel order (default: Problem, the
                                             meta.json fields, Claim, Limitations)
  shorts {KEY: LABEL}, roles {KEY: TEXT}, dates {KEY: "YYYY-MM"}   per-paper overrides
  cards  {"progression": {THREAD: [[KEY, TEXT], ...]},
          "insights": [{"title", "body", "thread", "refs": [KEYS]}],
          "open":     [{"title", "body", "refs"}],
          "possibilities": [{"title", "body", "refs"}],   untested directions; body may use **bold** / `code`
          "methods":  [{"title", "body"}],             body may use **bold** / `code`
          "table":    {"title", "columns": [...], "rows": [{"cells": [...], "refs": [...]}]}}

Every KEY is a note key (the filename without '@' and '.md'). Unknown keys,
threads or facet values fail the build with a list, so a renamed note cannot
silently drop a card's link. The output is a single self-contained page (the
template loads only Google Fonts) that the Artifact tool can publish as-is.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notes as notesmod  # noqa: E402
import store  # noqa: E402

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "atlas"
STYLES = ["base.css", "groups.css"]
MODULES = ["core.js", "timeline.js", "detail.js", "cards.js", "groups.js", "boot.js"]
# (cards section, tab title, how to fill it). "groups" is authors.json, not a card.
STANDARD_VIEWS = [
    ("progression", "How the state of the art moved", "write cards.progression per thread"),
    ("insights", "Insights", "write cards.insights from SUMMARY.md findings"),
    ("open", "Open questions", "--import-summary, or write cards.open"),
    ("possibilities", "Possibilities", "--import-summary, or write cards.possibilities"),
    ("methods", "Methods & benchmarks", "write cards.methods"),
    ("table", "Your ideas vs. evidence (any table)", "write cards.table"),
    ("groups", "Research groups", "run `authors.py DIR`"),
]
# SUMMARY.md headings whose numbered lists --import-summary turns into cards.
SUMMARY_SECTIONS = {"open": r"open questions", "possibilities": r"possibilit"}
SHAPES = {"circle", "diamond", "half", "square", "dot"}
THREAD_COLOURS = 10   # --c0..--c9 in assets/atlas/base.css
_STOPWORDS = {"a", "an", "the", "of", "for", "on", "in", "and", "to", "with", "via"}


def short_label(title: str) -> str:
    """A title's name part ('EAGLE-3: Scaling…' → 'EAGLE-3'), else its first words."""
    head = title.split(":")[0].strip()
    if ":" in title and len(head) <= 24:
        return head
    words = [w for w in re.findall(r"[\w'.+-]+", title)]
    out = []
    for w in words:
        if len(" ".join(out + [w])) > 22:
            break
        out.append(w)
    while out and out[-1].lower() in _STOPWORDS:
        out.pop()
    return " ".join(out) or title[:22]


def arxiv_month(arxiv: str) -> int | None:
    m = re.match(r"^(\d{2})(\d{2})\.\d{4,5}", arxiv or "")
    if m and 1 <= int(m.group(2)) <= 12:
        return int(m.group(2))
    return None


def alias_map(papers: dict[str, dict]) -> dict[str, str]:
    """Every paperId and alias → the node's canonical paperId."""
    return {a: pid for pid, r in papers.items() for a in [pid] + (r.get("aliases") or [])}


def mapped_notes(d: Path, threads: dict, papers: dict[str, dict]):
    """Yield (note, canonical paperId or None) for each note on a thread lane:
    the works the atlas maps (authors.py groups the same set)."""
    alias = alias_map(papers)
    for fp in sorted(store.notes_dir(d).glob("@*.md")):
        n = notesmod.parse_note(fp)
        if (n["fm"].get("thread") or "") in threads:
            yield n, alias.get(n["fm"].get("s2id", ""))


def build(d: Path, cfg: dict, initial: str | None) -> tuple[dict, list[str], list[str]]:
    """Return (data, errors, warnings)."""
    meta = store.load_meta(d)
    papers = store.load_papers(d)
    threads = meta.get("threads") or {}
    facets = meta.get("facets") or {}
    errors: list[str] = []
    warnings: list[str] = []
    if not threads:
        errors.append("meta.json has no threads: add them with "
                      "`store.py init DIR --thread ID:NAME[:SUBTITLE]`")
        return {}, errors, warnings

    alias = alias_map(papers)
    field_names = [f["name"] for f in notesmod.survey_fields(meta)]
    detail = cfg.get("detail") or (["Problem"] + field_names + ["Claim", "Limitations"])
    background = set(cfg.get("background_threads") or [])
    shorts, roles, dates = cfg.get("shorts") or {}, cfg.get("roles") or {}, cfg.get("dates") or {}

    out, key_of = [], {}
    for n, pid in mapped_notes(d, threads, papers):
        fm, key = n["fm"], n["key"]
        th = fm["thread"]
        rec = papers.get(pid, {}) if pid else {}
        if not rec:
            warnings.append(f"@{key}: s2id not in papers.jsonl; using note frontmatter only")
        title = rec.get("title") or fm.get("title") or key
        ext = rec.get("externalIds") or {}
        ax = ext.get("ArXiv") or ""
        year = rec.get("year") or int(fm.get("date") or 0) or None
        month, approx = arxiv_month(ax), False
        if key in dates:
            y, _, mo = dates[key].partition("-")
            year, month = int(y), int(mo or 6)
        if not year:
            errors.append(f"@{key}: no year (add dates.{key} = 'YYYY-MM' to atlas.json)")
            continue
        if month is None:
            month, approx = 6, True
        names = store.author_names(rec) or [fm.get("authors", "").split(",")[0]]
        fields = {}
        allf = notesmod.answers(n)
        for name in detail:
            v = notesmod.lookup(allf, name)
            if v:
                fields[name] = v[:600]
        pass_ = int(fm.get("pass") or rec.get("pass") or 0)
        role = roles.get(key) or ""
        if not role and pass_ < 2:
            ab = " ".join((rec.get("abstract") or "").split())
            role = (ab[:320] + "…") if len(ab) > 320 else ab
        out.append({
            "key": key, "thread": th, "title": title,
            "short": shorts.get(key) or fm.get("short") or short_label(title),
            "year": int(year), "month": int(month), "approx": approx,
            "authors": (names[0] + (" et al." if len(names) > 1 else "")) if names and names[0] else "",
            "venue": rec.get("venue") or fm.get("venue") or "",
            "cites": rec.get("citationCount") or 0, "arxiv": ax, "url": rec.get("url") or "",
            "pass": pass_, "counter": (fm.get("counter") or "").lower() == "true",
            "background": th in background, "role": role,
            "facets": {f: fm.get(f, "") for f in facets}, "fields": fields,
        })
        if pid:
            key_of[pid] = key

    edges = sorted({(key_of[alias[s]], key_of[alias[t]])
                    for s, t in store.load_edges(d)
                    if alias.get(s) in key_of and alias.get(t) in key_of
                    and alias[s] != alias[t]})

    keys = {p["key"] for p in out}
    cards = cfg.get("cards") or {}

    def need(k, where):
        if k not in keys:
            errors.append(f"{where}: unknown note key {k!r}")
    for t, steps in (cards.get("progression") or {}).items():
        if t not in threads:
            errors.append(f"cards.progression: unknown thread {t!r}")
        for k, _ in steps:
            need(k, f"cards.progression.{t}")
    groups = load_groups(d, {p["key"] for p in out})
    for p in out:
        p["people"] = (groups or {}).get("team", {}).get(p["key"], [])
    for sec in ("insights", "open", "possibilities"):
        for i, c in enumerate(cards.get(sec) or []):
            for k in c.get("refs") or []:
                need(k, f"cards.{sec}[{i}]")
            if c.get("thread") and c["thread"] not in threads:
                errors.append(f"cards.{sec}[{i}]: unknown thread {c['thread']!r}")
    for i, r in enumerate((cards.get("table") or {}).get("rows") or []):
        for k in r.get("refs") or []:
            need(k, f"cards.table.rows[{i}]")
    for name, kind in (("shape", "map"), ("ring", None)):
        spec = cfg.get(name)
        if not spec:
            continue
        if spec.get("facet") not in facets:
            errors.append(f"{name}.facet {spec.get('facet')!r} is not a meta.json facet {list(facets)}")
            continue
        allowed = set(facets[spec["facet"]])
        used = set(spec.get("map") or {}) if kind else set(spec.get("solid", []) + spec.get("dashed", []))
        for v in sorted(used - allowed):
            errors.append(f"{name}: value {v!r} is not in facet {spec['facet']} {sorted(allowed)}")
        for v in (spec.get("map") or {}).values():
            if v not in SHAPES:
                errors.append(f"shape.map: unknown shape {v!r} (use {sorted(SHAPES)})")
    filters = []
    for i, f in enumerate(cfg.get("filters") or []):
        if f.get("facet") not in facets:
            errors.append(f"filters[{i}].facet {f.get('facet')!r} is not a meta.json facet {list(facets)}")
        else:
            filters.append({**f, "values": list(facets[f["facet"]])})
    badge = cfg.get("badge")
    if badge:
        if badge.get("facet") not in facets:
            errors.append(f"badge.facet {badge.get('facet')!r} is not a meta.json facet {list(facets)}")
        else:
            for v in sorted(set(badge.get("map") or {}) - set(facets[badge["facet"]])):
                errors.append(f"badge: value {v!r} is not in facet {badge['facet']} {facets[badge['facet']]}")
    shape = cfg.get("shape")
    if shape:
        shape = {**shape, "values": [v for v in facets[shape["facet"]]]} if shape.get("facet") in facets else None
    ring = cfg.get("ring")
    if ring:
        ring = {"solid": [], "dashed": [], **ring}
    init = initial or cfg.get("initial")
    if init and init not in keys:
        errors.append(f"initial: unknown note key {init!r}")
    blank = [p["key"] for p in out if not p["fields"] and not p["role"]]
    if blank:
        warnings.append(f"{len(blank)} mapped work(s) have no detail fields: "
                        + ", ".join("@" + k for k in blank[:8]) + (" …" if len(blank) > 8 else ""))

    now = time.localtime()
    data = {
        "id": re.sub(r"[^a-z0-9]+", "-", d.resolve().name.lower()).strip("-"),
        "title": cfg.get("title") or "Survey atlas",
        "eyebrow": cfg.get("eyebrow") or meta.get("question", "")[:160],
        "lede": cfg.get("lede") or "",
        "footer": cfg.get("footer") or "",
        "initial": init or (out[0]["key"] if out else None),
        "today": now.tm_year + (now.tm_mon - 0.5) / 12,
        "threads": [{"id": t, **v} for t, v in threads.items()
                    if any(p["thread"] == t for p in out)],
        "shape": shape, "ring": ring, "filters": filters, "badge": badge,
        "detail": detail, "cards": cards,
        "papers": out, "edges": edges,
        "groups": (groups or {}).get("groups"), "people": (groups or {}).get("people"),
    }
    return data, errors, warnings


def load_groups(d: Path, keys: set[str]) -> dict | None:
    """authors.json trimmed to the works on this map, or None when absent."""
    fp = d / "authors.json"
    if not fp.is_file():
        return None
    a = json.loads(fp.read_text())
    team = {k: v for k, v in a.get("team", {}).items() if k in keys}
    on_map = {x for v in team.values() for x in v}
    keep = ("name", "works", "papers", "group", "core", "affiliations", "hIndex",
            "paperCount", "url", "merge", "split")
    # One-paper co-authors only need a name and a group; full records for the rest.
    people = {i: {k: p.get(k) for k in (keep if p.get("core") else ("name", "works", "group"))
                  if p.get(k) not in (None, [], "")}
              for i, p in a.get("people", {}).items() if i in on_map}
    groups = []
    for g in a.get("groups", []):
        g = {**g, "works": [k for k in g["works"] if k in keys]}
        groups.append(g)
    return {"team": team, "people": people, "groups": groups}


def missing_views(data: dict) -> list[str]:
    """STANDARD_VIEWS this build lacks, as 'title: how to fill it' lines."""
    cards = data.get("cards") or {}
    out = []
    for sec, title, how in STANDARD_VIEWS:
        have = bool(data.get("groups")) if sec == "groups" else bool(cards.get(sec))
        if not have:
            out.append(f"{title}: {how}")
    return out


def summary_lists(text: str) -> dict[str, list[dict]]:
    """Numbered lists under the SUMMARY_SECTIONS headings → [{title, body, refs}].
    `N. **Title.** body` keeps the bold title; a plain item splits at its first
    sentence. `@key` mentions become refs."""
    out: dict[str, list[dict]] = {}
    parts = re.split(r"^## +(.+)$", text, flags=re.M)
    for head, body in zip(parts[1::2], parts[2::2]):
        sec = next((k for k, pat in SUMMARY_SECTIONS.items() if re.search(pat, head, re.I)), None)
        if not sec or sec in out:
            continue
        items, cur = [], None
        for line in body.splitlines():
            m = re.match(r"^\d+\.\s+(.*)$", line)
            if m:
                cur = [m.group(1)]
                items.append(cur)
            elif cur is not None and line.startswith((" ", "\t")) and line.strip():
                cur.append(line.strip())
            elif not line.strip() and cur is not None:
                cur = None
        cards = []
        for it in items:
            txt = " ".join(it)
            m = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", txt)
            if m:
                title, rest = m.group(1).rstrip(". "), m.group(2)
            else:
                m = re.match(r"^(.+?[.:?])\s+(.*)$", txt)
                title, rest = (m.group(1).rstrip(".: "), m.group(2)) if m else (txt, "")
            refs = list(dict.fromkeys(re.findall(r"@([a-z][\w-]*\d{4}[\w-]*)", txt)))
            cards.append({"title": title, "body": rest, "refs": refs})
        out[sec] = cards
    return out


def import_summary(d: Path, cfg_path: Path, force: bool) -> int:
    sp = d / "SUMMARY.md"
    if not sp.is_file():
        print(f"no {sp}", file=sys.stderr)
        return 1
    cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
    cards = cfg.setdefault("cards", {})
    for sec, items in summary_lists(sp.read_text()).items():
        if cards.get(sec) and not force:
            print(f"  kept cards.{sec} ({len(cards[sec])} written already; --force replaces it)")
            continue
        old = {c.get("title"): c for c in cards.get(sec) or []}
        for c in items:                      # a re-import keeps refs added by hand
            if not c["refs"] and old.get(c["title"], {}).get("refs"):
                c["refs"] = old[c["title"]]["refs"]
        cards[sec] = items
        print(f"  cards.{sec}: {len(items)} item(s) from SUMMARY.md"
              + ("" if all(c["refs"] for c in items) else
                 " (some without refs: add note keys; `notes.py find DIR TEXT` looks them up)"))
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {cfg_path}; rebuild with `atlas.py {d}`")
    return 0


def page_data(fp: Path) -> dict:
    """The DATA object of a built atlas page (a raw build or a saved published copy)."""
    t = fp.read_text()
    return json.loads(t.split("const DATA = ", 1)[1].split(";\n</script>", 1)[0].replace("<\\/", "</"))


def diff(old: Path, new: Path) -> int:
    """Print which parts of DATA differ between two built pages."""
    a, b = page_data(old), page_data(new)
    same = True
    for k in sorted(set(a) | set(b)):
        if a.get(k) == b.get(k):
            continue
        same = False
        if k == "cards":
            ca, cb = a.get(k) or {}, b.get(k) or {}
            for s in sorted(set(ca) | set(cb)):
                if ca.get(s) != cb.get(s):
                    print(f"cards.{s}: {len(ca.get(s) or [])} → {len(cb.get(s) or [])} item(s)")
        elif k == "papers":
            pa = {p["key"]: p for p in a.get(k) or []}
            pb = {p["key"]: p for p in b.get(k) or []}
            changed = [x for x in set(pa) & set(pb) if pa[x] != pb[x]]
            print(f"papers: +{len(set(pb) - set(pa))} −{len(set(pa) - set(pb))} ~{len(changed)}"
                  + (f" (e.g. {', '.join(sorted(changed)[:5])})" if changed else ""))
        else:
            na = len(a[k]) if isinstance(a.get(k), (list, dict)) else a.get(k)
            nb = len(b[k]) if isinstance(b.get(k), (list, dict)) else b.get(k)
            print(f"{k}: changed ({na!r} → {nb!r})" if isinstance(b.get(k), (list, dict)) or isinstance(a.get(k), (list, dict))
                  else f"{k}: {str(a.get(k))[:60]!r} → {str(b.get(k))[:60]!r}")
    if same:
        print("no data changes")
    return 0


def assemble() -> str:
    """The page template: page.html with the styles and modules inlined."""
    page = (ASSETS / "page.html").read_text()
    css = "".join((ASSETS / f).read_text() for f in STYLES)
    js = "".join((ASSETS / f).read_text() for f in MODULES)
    return page.replace("/*ATLAS_CSS*/\n", css).replace("/*ATLAS_JS*/\n", js)


def render(data: dict) -> str:
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    js = js.replace("</", "<\\/")  # a '</script>' inside any field would end the block
    return (assemble().replace("{{TITLE}}", html.escape(data["title"]))
                      .replace("/*ATLAS_DATA*/", "const DATA = " + js + ";"))


def main(argv: list[str]) -> int:
    if argv[:1] == ["--diff"]:
        if len(argv) != 3:
            print("usage: atlas.py --diff OLD.html NEW.html", file=sys.stderr)
            return 2
        return diff(Path(argv[1]), Path(argv[2]))
    ap = argparse.ArgumentParser(description="render the survey atlas page",
                                 epilog="atlas.py --diff OLD.html NEW.html compares two built pages")
    ap.add_argument("dir")
    ap.add_argument("--import-summary", action="store_true",
                    help="fill empty cards.open / cards.possibilities in atlas.json from "
                         "SUMMARY.md's numbered lists, then stop")
    ap.add_argument("--force", action="store_true",
                    help="--import-summary: replace those sections even when written")
    ap.add_argument("--config", help="atlas config JSON (default DIR/atlas.json)")
    ap.add_argument("--out", help="output HTML (default DIR/atlas.html)")
    ap.add_argument("--initial", help="note key selected when the page opens")
    args = ap.parse_args(argv)
    d = Path(args.dir)
    if not store.papers_path(d).is_file():
        print(f"{d} is not initialised", file=sys.stderr)
        return 1
    cp = Path(args.config) if args.config else d / "atlas.json"
    if args.import_summary:
        return import_summary(d, cp, args.force)
    cfg = json.loads(cp.read_text()) if cp.is_file() else {}
    data, errors, warnings = build(d, cfg, args.initial)
    if data and len(data["threads"]) > THREAD_COLOURS:
        warnings.append(f"{len(data['threads'])} threads but {THREAD_COLOURS} thread colours: lanes past "
                        f"the {THREAD_COLOURS}th reuse colours; merge threads, or tell them apart by name")
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if errors:
        print("\n".join(f"error: {e}" for e in errors), file=sys.stderr)
        print(f"atlas not written ({len(errors)} error(s))", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else d / "atlas.html"
    out.write_text(render(data))
    print(f"wrote {out}: {len(data['papers'])} works in {len(data['threads'])} lanes, "
          f"{len(data['edges'])} citation links, {len(data.get('groups') or [])} research groups, "
          f"{out.stat().st_size // 1024} KB")
    gaps = missing_views(data)
    print("standard views: all present" if not gaps else
          "standard views missing:\n" + "\n".join(f"  - {g}" for g in gaps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
