#!/usr/bin/env python3
"""Generate, check and sync per-paper deep-read notes.

  python3 notes.py DIR                 # one note per keep-pile paper (skips existing)
  python3 notes.py DIR --decision maybe
  python3 notes.py DIR --id PAPERID    # a specific paper
  python3 notes.py DIR --check         # lint notes at pass >= 2 (exit 1 on problems)
  python3 notes.py DIR --sync          # copy pass/thread from notes into papers.jsonl
  python3 notes.py set DIR KEY field=value ...    # edit one note's frontmatter
  python3 notes.py set DIR < edits.txt            # lines: KEY field=value ...
  python3 notes.py brief DIR --thread T [--focus "..."]   # a reader's filled brief
  python3 notes.py find DIR TEXT [TEXT ...]       # note keys for a method name or title words

Writes DIR/notes/@<citekey>.md, mirroring the Obsidian pile note (Pass 1/2/3 +
Interrogation) plus a `## Survey fields` block whose bullets come from
meta.json "fields" and whose frontmatter facets come from meta.json "facets".
Never overwrites an existing note. Readers write into the note; --sync carries
their pass/thread back to the store so stats and the provenance footer agree.
Each facet's hint comment carries its rule from meta.json "facet_rules".

`set` validates every edit first (facet values, thread ids, pass, decision,
relevance) and writes nothing if any is bad. It touches only the frontmatter:
a field's line is replaced, or appended when the note lacks it.

`brief` renders the reader brief from reader-prompt.md for one sub-thread:
the survey question and target, that thread's notes below pass 2, the thread
ids, the facets with their rules, and the skill and survey paths.
"""
from __future__ import annotations

import argparse
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import store  # noqa: E402

DEFAULT_FIELDS = [
    {"name": "Setting", "help": "models, hardware, batch size / scale"},
    {"name": "Mechanism", "help": "one line"},
    {"name": "Main result", "help": "numbers from the body or tables, with baseline"},
    {"name": "Benchmarks", "help": "exactly which datasets / metrics"},
    {"name": "Code", "help": "repo URL, or none"},
    {"name": "Relevance", "help": "one line, to the survey question"},
]


def survey_fields(meta: dict) -> list[dict]:
    return meta.get("fields") or DEFAULT_FIELDS


_STOP = {"a", "an", "the", "of", "on", "in", "for", "and", "to", "with",
         "via", "using", "towards", "toward", "is", "are", "at"}


def citekey(rec: dict) -> str:
    names = store.author_names(rec)
    surname = re.sub(r"[^a-z]", "", (names[0].split()[-1] if names and names[0] else "anon").lower()) or "anon"
    year = str(rec.get("year") or "nd")
    word = ""
    for tok in re.findall(r"[A-Za-z]+", rec.get("title") or ""):
        if tok.lower() not in _STOP:
            word = tok.lower()
            break
    return f"{surname}{year}{word}"


def render(rec: dict, meta: dict | None = None) -> str:
    ext = rec.get("externalIds") or {}
    arxiv, doi = ext.get("ArXiv"), ext.get("DOI")
    links = []
    if arxiv:
        links.append(f"[**arXiv**](https://arxiv.org/abs/{arxiv})")
    if doi:
        links.append(f"[**DOI**](https://doi.org/{doi})")
    if rec.get("url"):
        links.append(f"[**S2**]({rec['url']})")
    authors = ", ".join(store.author_names(rec)) or "?"
    fm_title = (rec.get("title") or "").replace('"', "'")
    meta = meta or {}
    rules = meta.get("facet_rules") or {}
    facets = "".join(f"{name}:   # one of: {' | '.join(vals)}"
                     + (f". {' '.join(rules[name].split())}" if rules.get(name) else "") + "\n"
                     for name, vals in (meta.get("facets") or {}).items())
    fields = "".join(f"- **{f['name']}**: \n" if not f.get("help")
                     else f"- **{f['name']}** ({f['help']}): \n" for f in survey_fields(meta))
    return f"""---
type: paper note
title: "{fm_title}"
authors: {authors}
venue: "{rec.get('venue') or 'Preprint'}"
date: {rec.get('year') or ''}
decision: {rec.get('decision') or 'maybe'}
relevance: {rec.get('relevance') if rec.get('relevance') is not None else ''}
pass: {rec.get('pass') or 0}
s2id: {rec['paperId']}
citations: {rec.get('citationCount', '')}
thread: {rec.get('thread') or ''}
short:   # 1-3 word label for the atlas; blank = derived from the title
counter: false   # true for counter-evidence (a negative result, a critique)
{facets}---
# {rec.get('title')}

> [!info]- Info {' | '.join(links) if links else '(no external links)'}

> **Abstract:** {(rec.get('abstract') or '(none fetched)')}

## Pass 1 — the 5 C's
- **Category** — new-system / measurement / analysis / survey / tool / theory:
- **Context** — what it builds on / competes with:
- **Correctness** — do the core assumptions pass a smell test?
- **Contribution** — 1-3 things claimed new:
- **Clarity** — well written?

**Decision rationale** — relevance (near my work?) x significance (worth my hours?):

## Pass 2 — content read (~1 hr) — then set `pass: 2`
> Skip proofs; study figures & tables (watch: a figure showing a *narrower* win than the abstract). Note + flag unread refs.
- Summary (with evidence):
- Figures/tables worth citing:
- References to chase:

## Pass 3 — deep read (hours-days) — then set `pass: 3`
> Virtual re-implementation: re-derive it yourself.
- Hidden assumptions / limitations:
- What I'd have done differently:
- Next experiment they should have run:

## Interrogation — the critical lens
- **Problem** — what problem, why it matters:
- **Claim** — what exactly is asserted new (state precisely):
- **Evidence** — experiments / benchmarks / ablations, under what setup:
- **Limitations** — what must hold, strongest objection:

> Does the evidence support the claim, at the scope the claim is stated?

## Survey fields
{fields}"""


# -- parsing (shared with atlas.py) ------------------------------------------
_FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*$")
_BULLET = re.compile(r"^- \*\*(.+?)\*\*(.*)$")


def _clean_fm(v: str) -> str:
    v = re.sub(r"\s+#.*$", "", v).strip()          # drop a trailing '# hint'
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def _bullets(section: str) -> dict[str, str]:
    """`- **Label** (hint) — prompt: answer` bullets → {label: answer}. A value
    runs until the next bold bullet; the template's hint/prompt text before the
    first ': ' is dropped when present."""
    out: dict[str, str] = {}
    cur = None
    for line in section.splitlines():
        m = _BULLET.match(line)
        if m:
            cur = m.group(1).strip()
            rest = m.group(2)
            if re.match(r"^\s*(\(|—|-|–)", rest) and ": " in rest:
                rest = rest.split(": ", 1)[1]
            out[cur] = rest.lstrip(" :—–-").strip()
        elif cur and line.strip() and not line.startswith(("#", ">")):
            out[cur] = (out[cur] + " " + line.strip()).strip()
    return {k: " ".join(v.split()) for k, v in out.items()}


def parse_note(fp: Path) -> dict:
    """Frontmatter scalars, Survey fields and Interrogation answers of one note."""
    text = fp.read_text()
    fm: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        _, head, body = text.split("---", 2)
        for line in head.splitlines():
            m = _FM_LINE.match(line)
            if m:
                fm[m.group(1)] = _clean_fm(m.group(2))
    sections = {m.group(1).strip(): m for m in re.finditer(r"^## (.+)$", body, re.M)}
    def section(prefix: str) -> str:
        for name, m in sections.items():
            if name.startswith(prefix):
                nxt = body.find("\n## ", m.end())
                return body[m.end(): nxt if nxt >= 0 else len(body)]
        return ""
    return {"key": fp.stem.lstrip("@"), "fm": fm,
            "fields": _bullets(section("Survey fields")),
            "interrogation": _bullets(section("Interrogation"))}


def lookup(fields: dict[str, str], name: str) -> str:
    """Field by exact name, else by case-insensitive prefix — readers append
    '?' or a qualifier ('Relevance to …'), and both check and the atlas should
    still find it."""
    if fields.get(name):
        return fields[name]
    low = name.lower()
    for k, v in fields.items():
        if k.lower().startswith(low) and v:
            return v
    return ""


def answers(note: dict) -> dict[str, str]:
    """Survey-field and Interrogation answers in one dict (fields win on a clash)."""
    return {**note["interrogation"], **note["fields"]}


def check(d: Path) -> int:
    """Lint notes at pass >= 2: every survey field answered, facets valid,
    thread known, no two notes on the same arXiv id. Exit 1 on any problem."""
    meta = store.load_meta(d)
    papers = store.load_papers(d)
    want = [f["name"] for f in survey_fields(meta)]
    facets = meta.get("facets") or {}
    threads = meta.get("threads") or {}
    problems: list[str] = []
    by_arxiv: dict[str, list[str]] = {}
    notes = sorted(store.notes_dir(d).glob("@*.md"))
    deep = 0
    for fp in notes:
        n = parse_note(fp)
        fm, key = n["fm"], n["key"]
        rec = papers.get(fm.get("s2id", ""), {})
        ax = ((rec.get("externalIds") or {}).get("ArXiv") or "").lower()
        if ax:
            by_arxiv.setdefault(ax, []).append(key)
        if int(fm.get("pass") or 0) < 2:
            continue
        deep += 1
        got = answers(n)
        for name in want:
            if not lookup(got, name):
                problems.append(f"@{key}: survey field '{name}' is empty")
        for name, vals in facets.items():
            v = fm.get(name, "")
            if v not in vals:
                problems.append(f"@{key}: facet {name}={v or '(blank)'} not in {vals}")
        if threads and fm.get("thread") not in threads:
            problems.append(f"@{key}: thread={fm.get('thread') or '(blank)'} not in {list(threads)}")
    for ax, keys in by_arxiv.items():
        if len(keys) > 1:
            problems.append(f"arXiv {ax} has {len(keys)} notes: {', '.join('@' + k for k in keys)} "
                            f"(merge them; store.py dupes lists the nodes)")
    print("\n".join(problems) if problems else f"ok: {deep} note(s) at pass >= 2 are complete")
    return 1 if problems else 0


def sync(d: Path) -> int:
    """Carry each note's pass and thread into papers.jsonl. Pass never goes
    down, so a stale note cannot undo a read recorded elsewhere."""
    papers = store.load_papers(d)
    changed = 0
    for fp in sorted(store.notes_dir(d).glob("@*.md")):
        fm = parse_note(fp)["fm"]
        rec = papers.get(fm.get("s2id", ""))
        if not rec:
            continue
        before = (rec.get("pass"), rec.get("thread"))
        p = int(fm.get("pass") or 0)
        if p > (rec.get("pass") or 0):
            rec["pass"] = p
        if fm.get("thread"):
            rec["thread"] = fm["thread"]
        changed += (rec.get("pass"), rec.get("thread")) != before
    store.save_papers(d, papers)
    print(f"synced {changed} paper(s) from notes into {store.papers_path(d)}")
    return 0


# -- set: frontmatter edits ---------------------------------------------------
_FIELD = re.compile(r"^[A-Za-z_][\w-]*$")
_ENUMS = {"decision": ["keep", "maybe", "discard"], "pass": ["0", "1", "2", "3"],
          "relevance": ["1", "2", "3", "4", "5"]}


def edit_problem(meta: dict, field: str, value: str) -> str | None:
    """Why `field: value` cannot go into a note's frontmatter, or None."""
    if not _FIELD.match(field):
        return f"bad field name {field!r}"
    if "\n" in value or re.search(r"\s#", value):
        return f"{field}: value must be one line without ' #' (that starts a comment)"
    facets, threads = meta.get("facets") or {}, meta.get("threads") or {}
    allowed = facets.get(field) or _ENUMS.get(field) or (list(threads) if field == "thread" and threads else None)
    if allowed is not None and value not in allowed:
        return f"{field}={value or '(blank)'} not in {allowed}"
    return None


def set_frontmatter(text: str, edits: list[tuple[str, str]]) -> str:
    """Replace each field's frontmatter line (hint comment included), or append
    it before the closing '---'. The body is never touched."""
    head, sep, body = text[3:].partition("\n---")
    lines = head.split("\n")
    for field, value in edits:
        new = f"{field}: {value}".rstrip()
        hit = [i for i, ln in enumerate(lines) if re.match(rf"^{re.escape(field)}:(\s|$)", ln)]
        if hit:
            lines[hit[0]] = new
        else:
            lines.append(new)
    return "---" + "\n".join(lines) + sep + body


def note_path(d: Path, key: str) -> Path:
    return store.notes_dir(d) / f"@{key.lstrip('@').removesuffix('.md')}.md"


def cmd_set(d: Path, key: str | None, pairs: list[str]) -> int:
    """Apply `field=value` edits to one note (argv) or many (stdin lines
    `KEY field=value ...`), all validated before any file is written."""
    meta = store.load_meta(d)
    planned: dict[Path, list[tuple[str, str]]] = {}
    errors = []
    jobs = [(1, key, pairs)] if key else []
    for n, line in enumerate([] if key else sys.stdin, 1):
        try:
            toks = shlex.split(line, comments=True)
        except ValueError as e:                            # an unbalanced quote
            errors.append(f"line {n}: {e}")
            continue
        if toks:
            jobs.append((n, toks[0], toks[1:]))
    for n, k, kvs in jobs:
        where = f"line {n}: " if not key else ""
        fp = note_path(d, k)
        if not fp.is_file():
            errors.append(f"{where}no note {fp.name} in {store.notes_dir(d)}")
            continue
        text = fp.read_text()
        if not text.startswith("---") or "\n---" not in text[3:]:
            errors.append(f"{where}{fp.name} has no frontmatter")
            continue
        if not kvs:
            errors.append(f"{where}{fp.name}: no field=value given")
        for kv in kvs:
            field, eq, value = kv.partition("=")
            problem = edit_problem(meta, field.strip(), value.strip()) if eq else f"want field=value, got {kv!r}"
            if problem:
                errors.append(f"{where}@{fp.stem.lstrip('@')}: {problem}")
            else:
                planned.setdefault(fp, []).append((field.strip(), value.strip()))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print(f"nothing written ({len(errors)} problem(s))", file=sys.stderr)
        return 1
    for fp, edits in planned.items():
        fp.write_text(set_frontmatter(fp.read_text(), edits))
    print(f"set {sum(len(e) for e in planned.values())} field(s) in {len(planned)} note(s); "
          f"`notes.py {d} --sync` carries pass/thread to the store")
    return 0


# -- brief: a reader's filled prompt ------------------------------------------
SKILL_DIR = Path(__file__).resolve().parent.parent
READER_PROMPT = SKILL_DIR / "reader-prompt.md"


def thread_notes(d: Path, thread: str) -> list[str]:
    """Note files of one thread below pass 2. A note's own `thread:` wins; a
    blank one falls back to the paper's thread in the store."""
    papers = store.load_papers(d)
    out = []
    for fp in sorted(store.notes_dir(d).glob("@*.md")):
        fm = parse_note(fp)["fm"]
        th = fm.get("thread") or (papers.get(fm.get("s2id", "")) or {}).get("thread")
        if th == thread and int(fm.get("pass") or 0) < 2:
            out.append(fp.name)
    return out


def brief(d: Path, thread: str, focus: str = "") -> tuple[str, str]:
    """Return (brief text, error). The brief is reader-prompt.md's block between
    its first two '---' rules with every {{SLOT}} filled."""
    meta = store.load_meta(d)
    threads = meta.get("threads") or {}
    if thread not in threads:
        return "", f"no thread {thread!r} in meta.json (have {list(threads)})"
    files = thread_notes(d, thread)
    if not files:
        return "", (f"thread {thread} has no notes below pass 2: scaffold them with "
                    f"`notes.py {d}` and give the papers thread {thread}")
    question = meta.get("question") or "(unset)"
    if meta.get("target"):
        question += f"\nTarget: {meta['target']}"
    rules = meta.get("facet_rules") or {}
    facets = "\n".join(f"   - `{name}`: {' | '.join(vals)}"
                       + (f". {' '.join(rules[name].split())}" if rules.get(name) else "")
                       for name, vals in (meta.get("facets") or {}).items()) or "   (none)"
    slots = {
        "QUESTION": question,
        "FOCUS": focus,
        "NOTES_DIR": str(store.notes_dir(d).resolve()),
        "NOTE_FILES": ", ".join(files),
        "THREAD": thread,
        "THREAD_IDS": ", ".join(threads),
        "FACETS": facets,
        "SKILL_DIR": str(SKILL_DIR),
        "SURVEY_DIR": str(d.resolve()),
    }
    text = READER_PROMPT.read_text().split("\n---\n")[1].strip("\n")
    if not focus:
        text = re.sub(r"\n\{\{FOCUS\}\}\n", "", text)
    for name, val in slots.items():
        text = text.replace("{{" + name + "}}", val)
    left = re.findall(r"\{\{[^}]*\}\}", text)
    if left:
        return "", f"reader-prompt.md has unfilled slot(s) {left}"
    return text + "\n", ""


def cmd_brief(d: Path, thread: str, focus: str) -> int:
    text, err = brief(d, thread, focus)
    if err:
        print(err, file=sys.stderr)
        return 1
    print(text, end="")
    return 0


# -- find: note keys for card refs ---------------------------------------------
def find(d: Path, queries: list[str]) -> list[tuple[str, list[dict]]]:
    """For each query, the notes whose key, `short:` label or title contains it
    (case-insensitive), with an exact short-label match first."""
    rows = []
    for fp in sorted(store.notes_dir(d).glob("@*.md")):
        fm = parse_note(fp)["fm"]
        rows.append({"key": fp.stem.lstrip("@"), "short": fm.get("short", ""), "title": fm.get("title", ""),
                     "thread": fm.get("thread", ""), "pass": fm.get("pass", "")})
    out = []
    for q in queries:
        ql = q.lower()
        hits = [r for r in rows if ql in r["key"].lower() or ql in r["short"].lower() or ql in r["title"].lower()]
        hits.sort(key=lambda r: (r["short"].lower() != ql, not r["title"].lower().startswith(ql), r["key"]))
        out.append((q, hits))
    return out


def cmd_find(d: Path, queries: list[str]) -> int:
    missing = 0
    for q, hits in find(d, queries):
        print(f"{q}:" + ("" if hits else " no match"))
        missing += not hits
        for r in hits[:8]:
            print(f"  {r['key']:<28} thread={r['thread'] or '-':<3} pass={r['pass'] or 0}  {r['title'][:80]}")
        if len(hits) > 8:
            print(f"  … {len(hits) - 8} more; narrow the text")
    return 1 if missing else 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "find":
        ap = argparse.ArgumentParser(prog="notes.py find", description=(
            "look up note keys (for atlas.json refs) by key, short label or title text"))
        ap.add_argument("dir")
        ap.add_argument("text", nargs="+", help="method names or title words, e.g. VIA-SD AcceptMoE")
        args = ap.parse_args(argv[1:])
        return cmd_find(Path(args.dir), args.text)
    if argv and argv[0] == "set":
        ap = argparse.ArgumentParser(prog="notes.py set", description=(
            "edit note frontmatter; with no KEY, read 'KEY field=value ...' lines from stdin. "
            "Facet values, thread ids, pass, decision and relevance are validated; "
            "any problem writes nothing."))
        ap.add_argument("dir")
        ap.add_argument("key", nargs="?", help="note key, e.g. smith2025foo (or @smith2025foo.md)")
        ap.add_argument("pairs", nargs="*", metavar="field=value")
        args = ap.parse_args(argv[1:])
        return cmd_set(Path(args.dir), args.key, args.pairs)
    if argv and argv[0] == "brief":
        ap = argparse.ArgumentParser(prog="notes.py brief", description=(
            "print the deep-reader brief (reader-prompt.md, slots filled) for one sub-thread"))
        ap.add_argument("dir")
        ap.add_argument("--thread", required=True, help="thread id from meta.json")
        ap.add_argument("--focus", default="", help="one or two lines on what matters for this cluster")
        args = ap.parse_args(argv[1:])
        return cmd_brief(Path(args.dir), args.thread, args.focus)
    ap = argparse.ArgumentParser(description="generate per-paper reading notes",
                                 epilog="subcommands: `notes.py set --help`, `notes.py brief --help`, "
                                        "`notes.py find --help`")
    ap.add_argument("dir")
    ap.add_argument("--decision", choices=["keep", "maybe", "discard"], default="keep")
    ap.add_argument("--id", action="append", dest="ids", metavar="ID",
                    help="repeatable; a paperId or unique prefix, as `worksheet.py --core` "
                         "prints them (overrides --decision)")
    ap.add_argument("--check", action="store_true", help="lint notes at pass >= 2")
    ap.add_argument("--sync", action="store_true", help="copy pass/thread from notes to the store")
    args = ap.parse_args(argv)

    d = Path(args.dir)
    if args.check:
        return check(d)
    if args.sync:
        return sync(d)
    papers = store.load_papers(d)
    if not papers:
        print(f"{d} has no papers", file=sys.stderr)
        return 1
    nd = store.notes_dir(d)
    nd.mkdir(exist_ok=True)
    meta = store.load_meta(d)

    if args.ids:
        found = [store.resolve_id(papers, i) for i in args.ids]
        errors = [err for pid, err in found if pid is None]
        if errors:
            print("\n".join(errors), file=sys.stderr)
            print("nothing written", file=sys.stderr)
            return 1
        targets = [papers[pid] for pid, _ in found]
    else:
        targets = [r for r in papers.values() if r.get("decision") == args.decision]

    seen: dict[str, int] = {}
    made = skipped = 0
    for rec in targets:
        base = citekey(rec)
        seen[base] = seen.get(base, 0) + 1
        key = base if seen[base] == 1 else f"{base}{chr(ord('a') + seen[base] - 1)}"
        fp = nd / f"@{key}.md"
        if fp.exists():
            skipped += 1
            continue
        fp.write_text(render(rec, meta))
        made += 1
        print(f"  wrote notes/@{key}.md", file=sys.stderr)

    print(f"\n{made} note(s) created, {skipped} skipped (already existed) "
          f"in {nd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
