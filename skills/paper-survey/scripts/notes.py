"""Generate and check per-paper deep-read notes.

  python3 notes.py DIR                 # one note per keep-pile paper (skips existing)
  python3 notes.py DIR --decision maybe
  python3 notes.py DIR --id PAPERID    # a specific paper
  python3 notes.py DIR --check         # lint notes (exit 1 on problems), then copy
                                       # their pass/thread into papers.jsonl
  python3 notes.py set DIR KEY field=value ...    # edit one note's frontmatter
  python3 notes.py set DIR < edits.txt            # lines: KEY field=value ...
  python3 notes.py brief DIR --thread T [--focus "..."]   # a reader's filled brief
  python3 notes.py find DIR TEXT [TEXT ...]  # note keys by method name or title

Writes notes/@<citekey>.md, mirroring the Obsidian pile note (Pass 1/2/3 +
Interrogation) plus a `## Survey fields` block whose bullets are the survey's
fields and frontmatter lines for its facets, each with a hint that carries the
facet's rule. Never overwrites an existing note. Readers write into the note;
--check carries their pass/thread back to the store, once every note is in order, so
stats and the provenance footer agree.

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
from dataclasses import dataclass
from itertools import chain, count
from pathlib import Path
from string import ascii_lowercase
from typing import TYPE_CHECKING, Protocol, cast

from folder import (
    DECISIONS,
    DEEP_READ,
    PASSES,
    RELEVANCES,
    Config,
    Decision,
    Facet,
    Paper,
    Survey,
    SurveyError,
    Triage,
)
from world import World, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

DEFAULT_FIELDS = {
    "Setting": "models, hardware, batch size / scale",
    "Mechanism": "one line",
    "Main result": "numbers from the body or tables, with baseline",
    "Benchmarks": "exactly which datasets / metrics",
    "Code": "repo URL, or none",
    "Relevance": "one line, to the survey question",
}


_INTERROGATION = {
    "Problem": "what problem, why it matters",
    "Claim": "what exactly is asserted new (state precisely)",
    "Evidence": "experiments / benchmarks / ablations, under what setup",
    "Limitations": "what must hold, strongest objection",
}


def survey_fields(config: Config) -> Mapping[str, str]:
    """What every deep read answers: name -> hint."""
    return config.fields or DEFAULT_FIELDS


def _hint(text: str) -> str:
    """What stands between the name of a survey field and its answer."""
    return f" ({' '.join(text.split())}):" if text else ":"


def _prompt(text: str) -> str:
    """What stands between an Interrogation label and its answer."""
    return f" — {text}:"


_STOP = {
    *("a", "an", "the", "of", "on", "in", "for", "and", "to", "with"),
    *("via", "using", "towards", "toward", "is", "are", "at"),
}


def citekey(p: Paper) -> str:
    """Surname, year and first telling title word, as in `vaswani2017attention`."""
    first_author = p.authors[0].split() if p.authors else []
    surname = re.sub(r"[^a-z]", "", first_author[-1].lower()) if first_author else ""
    words = (m.group().lower() for m in re.finditer(r"[A-Za-z]+", p.title))
    word = next((w for w in words if w not in _STOP), "")
    return f"{surname or 'anon'}{p.year or 'nd'}{word}"


def _facet_hint(facet: Facet) -> str:
    """The values to choose from, then the rule on one line."""
    rule = f". {' '.join(facet.rule.split())}" if facet.rule else ""
    return " | ".join(facet.values) + rule


def render(p: Paper, config: Config) -> str:
    """A new note for a paper."""
    links = [
        f"[**{name}**]({url}{ident})"
        for name, url, ident in (
            ("arXiv", "https://arxiv.org/abs/", p.arxiv),
            ("DOI", "https://doi.org/", p.doi),
            ("S2", "", p.url),
        )
        if ident
    ]
    facets = "".join(
        f"{name}:   # one of: {_facet_hint(facet)}\n"
        for name, facet in config.facets.items()
    )
    fields = "".join(
        f"- **{name}**{_hint(hint)} \n" for name, hint in survey_fields(config).items()
    )
    interrogation = "".join(
        f"- **{label}**{_prompt(prompt)}\n" for label, prompt in _INTERROGATION.items()
    )
    return f"""---
type: paper note
title: "{p.title.replace('"', "'")}"
authors: {", ".join(p.authors) or "?"}
venue: "{p.venue or "Preprint"}"
date: {p.year or ""}
decision: {p.decision or "maybe"}
relevance: {p.relevance or ""}
pass: {p.reading_pass}
s2id: {p.id}
citations: {p.cites}
thread: {p.thread}
short:   # 1-3 word label for the atlas; blank = derived from the title
counter: false   # true for counter-evidence (a negative result, a critique)
{facets}---
# {p.title}

> [!info]- Info {" | ".join(links) if links else "(no external links)"}

> **Abstract:** {p.abstract or "(none fetched)"}

## Pass 1 — the 5 C's
- **Category** — new-system / measurement / analysis / survey / tool / theory:
- **Context** — what it builds on / competes with:
- **Correctness** — do the core assumptions pass a smell test?
- **Contribution** — 1-3 things claimed new:
- **Clarity** — well written?

**Decision rationale** — relevance (near my work?) x significance (worth my hours?):

## Pass 2 — content read (~1 hr) — then set `pass: 2`
> Skip proofs; study figures & tables (watch: a figure showing a *narrower* win \
than the abstract). Note + flag unread refs.
- Summary (with evidence):
- Figures/tables worth citing:
- References to chase:

## Pass 3 — deep read (hours-days) — then set `pass: 3`
> Virtual re-implementation: re-derive it yourself.
- Hidden assumptions / limitations:
- What I'd have done differently:
- Next experiment they should have run:

## Interrogation — the critical lens
{interrogation}
> Does the evidence support the claim, at the scope the claim is stated?

## Survey fields
{fields}"""


# -- parsing ------------------------------------------------------------------
_FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*$")
_BULLET = re.compile(r"^- \*\*(.+?)\*\*(.*)$")
_QUOTED = re.compile(r"""(["'])(.*?)\1(?:\s+#.*)?""")
# What stands before an answer when it is not the text of a new note: the hint that the
# field had when the note was made (in brackets, which may hold others), or only a colon
# or a dash. A dash that touches a word is a minus sign.
_SEPARATOR = re.compile(r"\s*(?:\((?:[^()]|\([^()]*\))*\):|:|[—\u2013-](?=\s|$))")


@dataclass(frozen=True)
class Note:
    key: str  # the file name without '@' and '.md'
    path: Path
    frontmatter: Mapping[str, str]
    # The bullets of `## Survey fields` and `## Interrogation`: label -> answer.
    fields: Mapping[str, str]
    interrogation: Mapping[str, str]

    @property
    def paper_id(self) -> str:
        return self.frontmatter.get("s2id", "")

    @property
    def thread(self) -> str:
        return self.frontmatter.get("thread", "")

    @property
    def reading_pass(self) -> int:
        """0 also when the note says something that is no pass."""
        stated = self.frontmatter.get("pass", "")
        return int(stated) if stated in _ENUMS["pass"] else 0

    def answer(self, name: str) -> str:
        """The answer to a field by exact name, else by case-insensitive prefix:
        readers append '?' or a qualifier ('Relevance to …'). Survey fields win
        over Interrogation."""
        answers = {**self.interrogation, **self.fields}
        near = (v for k, v in answers.items() if k.lower().startswith(name.lower()))
        return answers.get(name) or next(filter(None, near), "")


def _clean(value: str) -> str:
    """A frontmatter value without its '# hint' and quotes. One that is only a hint
    is blank."""
    quoted = _QUOTED.fullmatch(value)
    return quoted.group(2) if quoted else re.sub(r"(^|\s+)#.*$", "", value)


def _answer(rest: str, asked: Iterable[str]) -> str:
    """What follows a label, without the text that a new note has there: one of
    `asked`."""
    for text in asked:
        if rest.startswith(text):
            return rest.removeprefix(text)
    separator = _SEPARATOR.match(rest)
    return rest[separator.end() :] if separator else rest


def _bullets(section: str, asked: Collection[str]) -> dict[str, str]:
    """`- **Label** (hint): answer` and `- **Label** — prompt: answer` bullets →
    {label: answer}. An answer runs until the next bold bullet."""
    out: dict[str, str] = {}
    label = ""
    for line in section.splitlines():
        m = _BULLET.match(line)
        if m:
            label = m.group(1).strip()
            out[label] = _answer(m.group(2), asked)
        elif label and line.strip() and not line.startswith(("#", ">")):
            out[label] += " " + line.strip()
    return {k: " ".join(v.split()) for k, v in out.items()}


def _section(body: str, title: str) -> str:
    """The text under the first `## title…` heading."""
    m = re.search(rf"^## {title}.*?$(.*?)(?=^## |\Z)", body, re.MULTILINE | re.DOTALL)
    return m.group(1) if m else ""


def _parsed(path: Path, asked: Collection[str]) -> Note:
    body = path.read_text(encoding="utf-8")
    head = ""
    if body.startswith("---"):
        head, _, body = body.removeprefix("---").partition("\n---")
    lines = filter(None, map(_FM_LINE.match, head.splitlines()))
    return Note(
        key=path.stem.lstrip("@"),
        path=path,
        frontmatter={m.group(1): _clean(m.group(2)) for m in lines},
        fields=_bullets(_section(body, "Survey fields"), asked),
        interrogation=_bullets(_section(body, "Interrogation"), asked),
    )


def read_notes(survey: Survey) -> list[Note]:
    asked = [
        *map(_hint, survey_fields(survey.config).values()),
        *map(_prompt, _INTERROGATION.values()),
    ]
    return [_parsed(path, asked) for path in sorted(survey.files.notes.glob("@*.md"))]


def mapped_notes(survey: Survey) -> list[Note]:
    """The notes on one of the survey's threads: the works the atlas maps."""
    threads = survey.config.threads
    return [note for note in read_notes(survey) if note.thread in threads]


# -- check ---------------------------------------------------------------------
def problems(survey: Survey, notes: Iterable[Note]) -> list[str]:
    """What is missing or wrong: every pass is one and every thread one of the survey's;
    a note at pass >= 2 has a thread, answers every survey field and has valid facets;
    no two notes are on one work."""
    config = survey.config
    out: list[str] = []
    by_work: dict[str, list[tuple[str, str]]] = {}  # the notes, each with its paper
    for note in notes:
        where, stated = f"@{note.key}", note.frontmatter
        paper = survey.get(note.paper_id)
        if paper:
            arxiv = f"arXiv {paper.arxiv.lower()}" if paper.arxiv else ""
            work = arxiv or f"paper {paper.id}"
            by_work.setdefault(work, []).append((where, paper.id))
        deep = note.reading_pass >= DEEP_READ
        # What a deep read must have, and what no note may get wrong.
        needed = [*config.facets, "thread"] if deep else []
        for name in dict.fromkeys(["pass", "thread", *needed]):
            value = stated.get(name, "")
            problem = edit_problem(config, name, value)
            if problem and (value or name in needed):
                out.append(f"{where}: {problem}")
        if deep:
            out += [
                f"{where}: survey field '{name}' is empty"
                for name in survey_fields(config)
                if not note.answer(name)
            ]
    for work, about in by_work.items():
        if len(about) > 1:
            shared = (
                f"{work} has {len(about)} notes: {', '.join(key for key, _ in about)} "
                "(move what they say into one, and delete the others)"
            )
            papers = {pid for _, pid in about}
            if len(papers) > 1:  # else the paper without a note gets one again
                fold = f"`store.py dupes {survey.dir} --merge` folds them"
                shared += f"; the survey has it as {len(papers)} papers, and {fold}"
            out.append(shared)
    return out


def check(survey: Survey) -> int:
    """Say what is wrong with the notes. When nothing is, record the pass and thread
    that each one states, so that the survey counts as read what a note shows. Pass 0
    states nothing: a note made before its paper was judged still says so."""
    notes = read_notes(survey)
    wrong = problems(survey, notes)
    if wrong:
        say("\n".join(wrong))
        say(f"{len(wrong)} problem(s), so nothing recorded. Mend them and check again")
        return 1
    changed = survey.triage(
        (
            (
                note.paper_id,
                Triage(
                    reading_pass=note.reading_pass or None, thread=note.thread or None
                ),
            )
            for note in notes
            if survey.get(note.paper_id)
        ),
        may_lower_pass=True,
    )
    deep = sum(note.reading_pass >= DEEP_READ for note in notes)
    say(
        f"ok: {deep} note(s) at pass >= 2 are complete;",
        f"{changed} paper(s) updated from their notes",
    )
    return 0


# -- set: frontmatter edits ---------------------------------------------------
_FIELD = re.compile(r"[A-Za-z_][\w-]*")
_ENUMS = {
    "decision": DECISIONS,
    "pass": tuple(map(str, PASSES)),
    "relevance": tuple(map(str, RELEVANCES)),
}


def edit_problem(config: Config, field: str, value: str) -> str | None:
    """Why `field: value` cannot go into a note's frontmatter, or None."""
    if not _FIELD.fullmatch(field):
        return f"bad field name {field!r}"
    if "\n" in value or re.search(r"(^|\s)#", value):
        return f"{field}: value must be one line without ' #' (that starts a comment)"
    allowed = _ENUMS.get(field, ())
    if field == "thread":
        allowed = tuple(config.threads)
    if field in config.facets:
        allowed = config.facets[field].values
    if allowed and value not in allowed:
        return f"{field}={value or '(blank)'} not in {list(allowed)}"
    return None


def set_frontmatter(text: str, edits: Iterable[tuple[str, str]]) -> str:
    """Replace each field's frontmatter line (hint comment included), or append
    it before the closing '---'. The body is never touched."""
    head, end, body = text.removeprefix("---").partition("\n---")
    lines = head.split("\n")
    for field, value in edits:
        new = f"{field}: {value}".rstrip()
        at = [i for i, ln in enumerate(lines) if re.match(rf"{field}:(\s|$)", ln)]
        if at:
            lines[at[0]] = new
        else:
            lines.append(new)
    return "---" + "\n".join(lines) + end + body


def _edits(
    survey: Survey, key: str, pairs: Sequence[str]
) -> tuple[Path, list[tuple[str, str]]]:
    """The note and the fields that `KEY field=value ...` changes. Raises
    SurveyError with every problem, a line each."""
    path = survey.files.notes / f"@{key.lstrip('@').removesuffix('.md')}.md"
    if not path.is_file():
        msg = f"no note {path.name} in {survey.files.notes}"
        raise SurveyError(msg)
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---") or "\n---" not in text[3:]:
        msg = f"{path.name} has no frontmatter"
        raise SurveyError(msg)
    if not pairs:
        msg = f"{path.name}: no field=value given"
        raise SurveyError(msg)
    edits: list[tuple[str, str]] = []
    wrong: list[str] = []
    for pair in pairs:
        field, eq, value = (part.strip() for part in pair.partition("="))
        problem = f"want field=value, got {pair!r}"
        if eq:
            problem = edit_problem(survey.config, field, value)
        if problem:
            wrong.append(f"{path.stem}: {problem}")
        edits.append((field, value))
    if wrong:
        raise SurveyError("\n".join(wrong))
    return path, edits


def set_fields(survey: Survey, jobs: Iterable[tuple[str, str]]) -> int:
    """Apply `KEY field=value ...` edits, all validated before any note is written.
    Each comes with a label saying where it was given, for error messages."""
    planned: dict[Path, list[tuple[str, str]]] = {}
    errors: list[str] = []
    for where, line in jobs:
        try:
            words = shlex.split(line, comments=True)
            if words:
                path, edits = _edits(survey, words[0], words[1:])
                planned.setdefault(path, []).extend(edits)
        except (SurveyError, ValueError) as e:  # ValueError: an unbalanced quote
            errors += [where + problem for problem in str(e).splitlines()]
    if errors:
        warn("\n".join(errors))
        warn(f"nothing written ({len(errors)} problem(s))")
        return 1
    for path, edits in planned.items():
        save_text(path, set_frontmatter(path.read_text(encoding="utf-8"), edits))
    say(
        f"set {sum(map(len, planned.values()))} field(s) in {len(planned)} note(s);",
        f"`notes.py {survey.dir} --check` carries pass/thread to the store",
    )
    return 0


# -- brief: a reader's filled prompt ------------------------------------------
SKILL_DIR = Path(__file__).resolve().parent.parent


def thread_notes(survey: Survey, thread: str) -> list[str]:
    """Note files of one thread below pass 2. A note's own `thread:` wins; a
    blank one falls back to the paper's thread in the store."""
    out: list[str] = []
    for note in read_notes(survey):
        paper = survey.get(note.paper_id)
        known = note.thread or (paper.thread if paper else "")
        if known == thread and note.reading_pass < DEEP_READ:
            out.append(note.path.name)
    return out


def brief(survey: Survey, thread: str, focus: str = "") -> str:
    """reader-prompt.md's block between its first two '---' rules with every
    {{SLOT}} filled."""
    config = survey.config
    if thread not in config.threads:
        msg = f"no thread {thread!r} in meta.json (have {list(config.threads)})"
        raise SurveyError(msg)
    files = thread_notes(survey, thread)
    if not files:
        msg = (
            f"thread {thread} has no notes below pass 2: scaffold them with "
            f"`notes.py {survey.dir}` and give the papers thread {thread}"
        )
        raise SurveyError(msg)
    facets = [f"   - `{name}`: {_facet_hint(f)}" for name, f in config.facets.items()]
    slots = {
        "QUESTION": (config.question or "(unset)")
        + (f"\nTarget: {config.target}" if config.target else ""),
        "FOCUS": focus,
        "NOTES_DIR": str(survey.files.notes.resolve()),
        "NOTE_FILES": ", ".join(files),
        "THREAD": thread,
        "THREAD_IDS": ", ".join(config.threads),
        "FACETS": "\n".join(facets) or "   (none)",
        "SKILL_DIR": str(SKILL_DIR),
        "SURVEY_DIR": str(survey.dir.resolve()),
    }
    prompt = (SKILL_DIR / "reader-prompt.md").read_text(encoding="utf-8")
    text = prompt.split("\n---\n")[1].strip("\n")
    if not focus:
        text = text.replace("\n{{FOCUS}}\n", "")
    return re.sub(r"\{\{(\w+)\}\}", lambda slot: slots[slot.group(1)], text)


# -- find: note keys for card refs ---------------------------------------------
_HITS_SHOWN = 8


def find(survey: Survey, queries: Iterable[str]) -> int:
    """For each query, the notes whose key, `short:` label or title contains it
    (case-insensitive), with an exact short-label match first."""
    rows = [
        (note, note.frontmatter.get("short", ""), note.frontmatter.get("title", ""))
        for note in read_notes(survey)
    ]
    missing = False
    for query in queries:
        q = query.lower()
        hits = [
            (short.lower() != q, not title.lower().startswith(q), note.key, note, title)
            for note, short, title in rows
            if any(q in text.lower() for text in (note.key, short, title))
        ]
        hits.sort(key=lambda hit: hit[:3])
        say(f"{query}:" if hits else f"{query}: no match")
        missing = missing or not hits
        for *_, note, title in hits[:_HITS_SHOWN]:
            say(
                f"  {note.key:<28} thread={note.thread or '-':<3}",
                f"pass={note.reading_pass}  {title[:80]}",
            )
        if len(hits) > _HITS_SHOWN:
            say(f"  … {len(hits) - _HITS_SHOWN} more; narrow the text")
    return 1 if missing else 0


# -- scaffold ------------------------------------------------------------------
_LETTERS = ascii_lowercase[1:]  # the first of a name goes without one


def scaffold(survey: Survey, papers: Iterable[Paper]) -> int:
    """Write a note for each paper that has none. When a note about another paper has
    its name, a letter tells them apart."""
    about = {note.key: survey.get(note.paper_id) for note in read_notes(survey)}
    noted = {paper.id for paper in about.values() if paper}
    made = skipped = 0
    for paper in papers:
        if paper.id in noted:
            skipped += 1
            continue
        name = citekey(paper)
        keys = (name + mark for mark in chain(["", *_LETTERS], map(str, count(2))))
        # A note that does not say which paper it is about has the name of this one.
        key = next(key for key in keys if not about.get(key))
        if key in about:
            skipped += 1
        else:
            path = survey.files.notes / f"@{key}.md"
            save_text(path, render(paper, survey.config))
            made += 1
            warn(f"  wrote {path.relative_to(survey.dir)}")
        about[key] = paper
        noted.add(paper.id)
    say(
        f"\n{made} note(s) created, {skipped} skipped (already existed)",
        f"in {survey.files.notes}",
    )
    return 0


def _chosen(survey: Survey, ids: Sequence[str], decision: Decision) -> list[Paper]:
    """The papers named by id, or those with a decision when none are."""
    if not ids:
        return survey.decided(decision)
    out: list[Paper] = []
    errors: list[str] = []
    for token in ids:
        try:
            out.append(survey.find(token))
        except SurveyError as e:
            errors.append(str(e))
    if errors:
        raise SurveyError("\n".join([*errors, "nothing written"]))
    return out


class _Args(Protocol):
    dir: str
    # scaffold, --check
    decision: Decision
    ids: list[str]
    check: bool
    # find
    text: list[str]
    # set
    key: str | None
    pairs: list[str]
    # brief
    thread: str
    focus: str


def _parser(command: str) -> argparse.ArgumentParser:
    if command == "find":
        ap = argparse.ArgumentParser(
            prog="notes.py find",
            description=(
                "look up note keys (for atlas.json refs) by key, short label or "
                "title text"
            ),
        )
        _ = ap.add_argument("dir")
        _ = ap.add_argument(
            "text",
            nargs="+",
            help="method names or title words, e.g. VIA-SD AcceptMoE",
        )
    elif command == "set":
        ap = argparse.ArgumentParser(
            prog="notes.py set",
            description=(
                "edit note frontmatter; with no KEY, read 'KEY field=value ...' lines "
                "from stdin. Facet values, thread ids, pass, decision and relevance "
                "are validated; any problem writes nothing."
            ),
        )
        _ = ap.add_argument("dir")
        _ = ap.add_argument(
            "key", nargs="?", help="note key, e.g. smith2025foo (or @smith2025foo.md)"
        )
        _ = ap.add_argument("pairs", nargs="*", metavar="field=value")
    elif command == "brief":
        ap = argparse.ArgumentParser(
            prog="notes.py brief",
            description=(
                "print the deep-reader brief (reader-prompt.md, slots filled) for one "
                "sub-thread"
            ),
        )
        _ = ap.add_argument("dir")
        _ = ap.add_argument("--thread", required=True, help="thread id from meta.json")
        _ = ap.add_argument(
            "--focus",
            default="",
            help="one or two lines on what matters for this cluster",
        )
    else:
        ap = argparse.ArgumentParser(
            description="generate per-paper reading notes",
            epilog=(
                "subcommands: `notes.py set --help`, `notes.py brief --help`, "
                "`notes.py find --help`"
            ),
        )
        _ = ap.add_argument("dir")
        _ = ap.add_argument("--decision", choices=DECISIONS, default="keep")
        _ = ap.add_argument(
            "--id",
            action="append",
            default=[],
            dest="ids",
            metavar="ID",
            help=(
                "repeatable; a paperId or unique prefix, as `worksheet.py --core` "
                "prints them (overrides --decision)"
            ),
        )
        _ = ap.add_argument(
            "--check",
            action="store_true",
            help="lint the notes; when all are in order, copy their pass/thread",
        )
    return ap


def _run(command: str, args: _Args, world: World) -> int:
    survey = Survey.open(Path(args.dir), world)
    if command == "find":
        return find(survey, args.text)
    if command == "set":
        jobs = ((f"line {n}: ", line) for n, line in enumerate(sys.stdin, 1))
        if args.key:
            jobs = [("", shlex.join([args.key, *args.pairs]))]
        return set_fields(survey, jobs)
    if command == "brief":
        say(brief(survey, args.thread, args.focus))
        return 0
    if args.check:
        return check(survey)
    if not survey.papers:
        warn(f"{survey.dir} has no papers")
        return 1
    return scaffold(survey, _chosen(survey, args.ids, args.decision))


def main(argv: list[str], world: World) -> int:
    command = argv[0] if argv and argv[0] in ("find", "set", "brief") else ""
    ap = _parser(command)
    args = cast("_Args", cast("object", ap.parse_args(argv[1:] if command else argv)))
    try:
        return _run(command, args, world)
    except SurveyError as e:
        warn(str(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
