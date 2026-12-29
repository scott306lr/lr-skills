"""The notes of a survey: a file per paper that is read in depth.

A note is `@<citekey>.md`: Pass 1/2/3 and an Interrogation, a `## Survey fields` block
whose bullets are the survey's fields, and a frontmatter with a line for each of its
facets. Readers write into it, and `check` carries their pass and thread into the
survey, so that its counts say what was read.
"""

from __future__ import annotations

import re
import shlex
import sys
from dataclasses import dataclass
from itertools import chain, count, takewhile
from string import ascii_lowercase
from typing import TYPE_CHECKING

from paper_survey.folder import (
    DECISIONS,
    DEEP_READ,
    PASSES,
    RELEVANCES,
    Config,
    Facet,
    Paper,
    Survey,
    SurveyError,
    Triage,
)
from paper_survey.world import SKILL, next_step, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from pathlib import Path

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


def is_label_of(label: str, field: str) -> bool:
    """Whether a bullet with this label answers the field: readers write it in other
    letters, and append '?' or a qualifier ('Relevance to …')."""
    return label.lower().startswith(field.lower())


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
        """The answer to a field by exact name, else by one that is meant for it. Survey
        fields win over Interrogation."""
        answers = {**self.interrogation, **self.fields}
        near = (v for k, v in answers.items() if is_label_of(k, name))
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


def _unread(survey: Survey) -> list[Note]:
    return [note for note in read_notes(survey) if note.reading_pass < DEEP_READ]


def _thread(survey: Survey, note: Note) -> str:
    """The thread in a note, and when it has none that of its paper."""
    paper = survey.get(note.paper_id)
    return note.thread or (paper.thread if paper else "")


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
                fold = next_step("folds them into one", "merge", survey.dir)
                shared += f"; the survey has it as {len(papers)} papers\n{fold}"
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
            note.paper_id,
            Triage(reading_pass=note.reading_pass or None, thread=note.thread or None),
        )
        for note in notes
        if survey.get(note.paper_id)
    )
    unread = [f"@{note.key}" for note in notes if note.reading_pass < DEEP_READ]
    say(
        f"ok: {len(notes) - len(unread)} note(s) at pass >= 2 are complete;",
        f"{changed} paper(s) updated from their notes",
    )
    if unread:
        say(f"not read in depth yet: {', '.join(unread)}")
    coverage = "gives the coverage for the summary"
    say(next_step(coverage, "status", survey.dir, "--provenance"))
    return 0


# -- frontmatter edits ----------------------------------------------------------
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
    if re.search(r"(^|\s)#", value):
        return f"{field}: value must be without ' #', which starts a comment"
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


EDIT = "KEY field=value ..."


def _words(line: str) -> list[str]:
    """The words of a line, quoted as in a shell, up to a comment. shlex by itself
    would also take a '#' within a word for the start of one."""
    # A word that no text has goes before each comment, and what follows it is never
    # read. It also gets into a quoted value with a ' #', which `edit_problem` refuses.
    lexer = shlex.shlex(re.sub(r"(^|\s)#", r"\1\0 #", line), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(takewhile(lambda word: word != "\0", lexer))


def set_fields(survey: Survey, text: str) -> int:
    """Make the frontmatter edits in `text`, a line for each note ('#' starts a
    comment). When one is wrong none is made."""
    planned: dict[Path, list[tuple[str, str]]] = {}
    errors: list[str] = []
    for n, line in enumerate(text.splitlines(), 1):
        try:
            words = _words(line)
            if words:
                path, edits = _edits(survey, words[0], words[1:])
                planned.setdefault(path, []).extend(edits)
        except (SurveyError, ValueError) as e:  # ValueError: an unbalanced quote
            errors += [f"line {n}: {problem}" for problem in str(e).splitlines()]
    if errors:
        raise SurveyError("\n".join([*errors, "no note changed"]))
    if not planned:
        msg = f"nothing to change: write a '{EDIT}' line per note to standard input"
        raise SurveyError(msg)
    for path, edits in planned.items():
        save_text(path, set_frontmatter(path.read_text(encoding="utf-8"), edits))
    say(f"set {sum(map(len, planned.values()))} field(s) in {len(planned)} note(s)")
    say(next_step("records pass and thread", "check-notes", survey.dir))
    return 0


# -- briefs: filled prompts for readers ---------------------------------------
def _brief(survey: Survey, number: int, slots: Mapping[str, str]) -> str:
    """The prompt in reader-prompt.md with this number, every {{SLOT}} filled. An empty
    slot that has a line to itself goes with that line. Prompts and the remarks on them
    take turns there, between '---' rules."""
    config = survey.config
    # The Python that runs this one, as another may be too old.
    program = [sys.executable, str(SKILL / "scripts" / "survey.py")]
    filled = {
        "QUESTION": (config.question or "(unset)")
        + (f"\nScope: {config.scope}" if config.scope else "")
        + (f"\nTarget: {config.target}" if config.target else ""),
        "SURVEY_PY": shlex.join(program),
        "SURVEY_DIR": shlex.quote(str(survey.dir.resolve())),
        **slots,
    }
    prompts = (SKILL / "reader-prompt.md").read_text(encoding="utf-8")
    text = prompts.split("\n---\n")[number * 2 - 1].strip("\n")
    for name, value in filled.items():
        if not value:
            text = text.replace(f"\n{{{{{name}}}}}\n", "")
    return re.sub(r"\{\{(\w+)\}\}", lambda slot: filled[slot.group(1)], text)


def reader_brief(survey: Survey, thread: str, focus: str) -> int:
    """Print the prompt for the reader of one thread: its notes below pass 2."""
    config = survey.config
    if problem := config.no_thread(thread):
        define = next_step("defines one", "init", survey.dir, "--thread", "ID:NAME")
        msg = f"{problem}\n{define}"
        raise SurveyError(msg)
    unread = _unread(survey)
    files = [note.path.name for note in unread if _thread(survey, note) == thread]
    if not files:
        rank = next_step("ranks what to read", "show", survey.dir, "core")
        msg = f"thread {thread} has no note left to fill in\n{rank}"
        raise SurveyError(msg)
    facets = [f"   - `{name}`: {_facet_hint(f)}" for name, f in config.facets.items()]
    slots = {
        "FOCUS": focus,
        "NOTES_DIR": str(survey.files.notes.resolve()),
        "NOTE_FILES": ", ".join(files),
        "THREAD": thread,
        "THREAD_IDS": ", ".join(config.threads),
        "FACETS": "\n".join(facets) or "   (none)",
    }
    say(_brief(survey, 1, slots))
    return 0


def web_brief(survey: Survey, focus: str) -> int:
    """Print the prompt for reading what is no paper."""
    sources = str(survey.dir.resolve() / "web-sources.md")
    say(_brief(survey, 2, {"FOCUS": focus, "WEB_SOURCES": sources}))
    return 0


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
            warn(f"  wrote {path.name}")
        about[key] = paper
        noted.add(paper.id)
    say(
        f"{made} note(s) created, {skipped} skipped (already there)",
        f"in {survey.files.notes}",
    )
    _say_briefs(survey)
    return 0


def _say_briefs(survey: Survey) -> None:
    """Name the brief that covers each note still to be read, and the notes that none
    covers."""
    threads: dict[str, list[str]] = {}
    for note in _unread(survey):
        thread = _thread(survey, note)
        known = thread if thread in survey.config.threads else ""
        threads.setdefault(known, []).append(note.key)
    for thread in survey.config.threads:
        if thread in threads:
            why = f"a prompt for the reader of {len(threads[thread])} note(s)"
            say(next_step(why, "brief", survey.dir, thread))
    if "" in threads:
        say(f"on no thread of the survey, so in no brief: {', '.join(threads[''])}")
        assign = "takes 'KEY thread=ID' lines"
        say(next_step(assign, "note-set", survey.dir))
