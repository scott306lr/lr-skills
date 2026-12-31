"""The notes of a survey: a file per paper that is read in depth.

A note is `@<citekey>.md`. Readers write into it, and `check` carries their pass and
thread into the survey, so that its counts say what was read.

A note is complete when each of its questions has an answer, but for those of Pass 3,
which are for a later and deeper reading. The note of a paper of which only the abstract
could be read is complete too, and stays at pass 1.
"""

from __future__ import annotations

import re
import shlex
import sys
from dataclasses import dataclass
from itertools import chain, count, takewhile
from string import ascii_lowercase
from typing import TYPE_CHECKING

from paper_survey import reading
from paper_survey.folder import Survey, SurveyError
from paper_survey.papers import DEEP_READ, GRADES, PASSES, Paper
from paper_survey.reading import Triage
from paper_survey.status import ranks_what_to_read, say_next
from paper_survey.world import SKILL, next_step, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from paper_survey.frame import Config, Facet, Thread
    from paper_survey.papers import ListState

DEFAULT_FIELDS = {
    "Setting": "models, hardware, batch size / scale",
    "Mechanism": "one line",
    "Main result": "numbers with their baseline, and where the paper has them",
    "Benchmarks": "exactly which datasets / metrics",
    "Code": "what `repos` says of each repository, or none",
    "Relevance": "one line, to the survey question",
}
_FIVE_CS = {
    "Category": "new-system / measurement / analysis / survey / tool / theory",
    "Context": "what it builds on / competes with",
    "Correctness": "do the core assumptions pass a smell test?",
    "Contribution": "1-3 things claimed new",
    "Clarity": "well written?",
    "Grade rationale": "relevance (near my work?) x significance (worth my hours?)",
}
_CONTENT = {
    "Summary": "with evidence",
    "Figures/tables": "worth citing, or none",
    "References": "unread ones to chase, or none",
}
_INTERROGATION = {
    "Problem": "what problem, why it matters",
    "Claim": "what exactly is asserted new (state precisely)",
    "Evidence": "experiments / benchmarks / ablations, under what setup",
    "Limitations": "what must hold, strongest objection",
    "Verdict": "does the evidence support the claim, at the scope the claim is stated?",
}


def survey_fields(config: Config) -> Mapping[str, str]:
    return config.fields or DEFAULT_FIELDS


def _field_prompt(text: str) -> str:
    return f" ({' '.join(text.split())}):" if text else ":"


def _prompt(text: str) -> str:
    return f" — {text}" + ("" if text.endswith("?") else ":")


_UNKNOWN = "?"
_STOP = {
    *("a", "an", "the", "of", "on", "in", "for", "and", "to", "with"),
    *("via", "using", "towards", "toward", "is", "are", "at"),
}


def citekey(p: Paper) -> str:
    first_author = p.authors[0].split() if p.authors else []
    surname = re.sub(r"[^a-z]", "", first_author[-1].lower()) if first_author else ""
    words = (m.group().lower() for m in re.finditer(r"[A-Za-z]+", p.title))
    word = next((w for w in words if w not in _STOP), "")
    return f"{surname or 'anon'}{p.year or 'nd'}{word}"


def _facet_hint(facet: Facet) -> str:
    rule = f". {' '.join(facet.rule.split())}" if facet.rule else ""
    return " | ".join(facet.values) + rule


def render(p: Paper, config: Config) -> str:
    links = [f"[**{name}**]({address})" for name, address in p.addresses.items()]
    facets = "".join(
        f"{name}:   # one of: {_facet_hint(facet)}\n"
        for name, facet in config.facets.items()
    )
    own = dict(survey_fields(config))
    if not any(name.lower() == "code" for name in own):
        own["Code"] = DEFAULT_FIELDS["Code"]
    fields = "".join(
        f"- **{name}**{_field_prompt(hint)} \n" for name, hint in own.items()
    )
    five_cs, content, interrogation = (
        "".join(f"- **{label}**{_prompt(text)} \n" for label, text in asked.items())
        for asked in (_FIVE_CS, _CONTENT, _INTERROGATION)
    )
    return f"""---
type: paper note
title: "{p.title.replace('"', "'")}"
authors: {", ".join(p.authors) or _UNKNOWN}
venue: "{p.venue or "Preprint"}"
date: {p.date}
grade: {p.grade or ""}
pass: {p.reading_pass}
s2id: {p.id}
citations: {p.cites}
thread: {p.thread}
short:   # 1-3 word label for the atlas; blank = a name in the title, or authors
counter: false   # true if its main result speaks against what the others claim
{facets}---
# {p.title}

> [!info]- Info {" | ".join(links) if links else "(no external links)"}

> **Abstract:** {p.abstract or "(none fetched)"}

## Pass 1 — the 5 C's
{five_cs}
## Pass 2 — content read (~1 hr) — then set `pass: 2`
> Skip proofs; study figures & tables (watch: a figure showing a *narrower* win \
than the abstract). Note + flag unread refs.
{content}
## Pass 3 — deep read (hours-days) — then set `pass: 3`
> Virtual re-implementation: re-derive it yourself.
- Hidden assumptions / limitations:
- What I'd have done differently:
- Next experiment they should have run:

## Interrogation — the critical lens
{interrogation}
## Survey fields
{fields}"""


_FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*$")
# Notes on disk may ask for a decision rationale, in a paragraph and not in a bullet.
_BULLET = re.compile(r"^(?:- |(?=\*\*Decision rationale\*\*))\*\*(.+?)\*\*(.*)$")
_QUOTED = re.compile(r"""(["'])(.*?)\1(?:\s+#.*)?""")
# Before an answer that does not come after the prompt of a new note: the hint that the
# field had when the note was made, in brackets, or only a colon or a dash. A dash that
# touches a word is a minus sign.
_SEPARATOR = re.compile(r"\s*(?:\((?:[^()]|\([^()]*\))*\):|:|[—\u2013-](?=\s|$))")


def is_label_of(label: str, field: str) -> bool:
    """Readers write a label in other letters, and append '?' or a qualifier
    ('Relevance to …')."""
    return label.lower().startswith(field.lower())


@dataclass(frozen=True)
class Note:
    key: str
    path: Path
    frontmatter: Mapping[str, str]
    # The answers in these sections, by label. One without an answer has "".
    fields: Mapping[str, str]
    interrogation: Mapping[str, str]
    first_passes: Mapping[str, str]

    @property
    def paper_id(self) -> str:
        return self.frontmatter.get("s2id", "")

    @property
    def thread(self) -> str:
        return self.frontmatter.get("thread", "")

    @property
    def reading_pass(self) -> int:
        stated = self.frontmatter.get("pass", "")
        return int(stated) if stated in _ENUMS["pass"] else 0

    @property
    def authors(self) -> list[str]:
        stated = self.frontmatter.get("authors", "").removeprefix(_UNKNOWN)
        return [name.strip() for name in stated.split(",") if name.strip()]

    @property
    def is_by_hand(self) -> bool:
        """Whether it is a text of the user's own, and no note that `scaffold` made."""
        return not self.frontmatter

    @property
    def is_counter(self) -> bool:
        return self.frontmatter.get("counter", "").lower() == "true"

    def answer(self, name: str) -> str:
        answers = {**self.interrogation, **self.fields}
        near = (v for k, v in answers.items() if is_label_of(k, name))
        return answers.get(name) or next(filter(None, near), "")

    def is_begun(self) -> bool:
        parts = (self.first_passes, self.interrogation, self.fields)
        return any(any(part.values()) for part in parts)

    def unanswered(self, config: Config) -> list[str]:
        """The questions that keep it from being complete. One that `render` asks and
        this note does not have is none of them, unless it is a survey field."""
        parts = (self.first_passes, self.interrogation, self.fields)
        asked = chain.from_iterable(part.items() for part in parts)
        return [
            *(label for label, answer in asked if not answer),
            *(
                name
                for name in survey_fields(config)
                if name not in self.fields and not self.answer(name)
            ),
        ]


def _clean(value: str) -> str:
    quoted = _QUOTED.fullmatch(value)
    return quoted.group(2) if quoted else re.sub(r"(^|\s+)#.*$", "", value)


def _answer(after_label: str, prompts: Iterable[str]) -> str:
    for prompt in prompts:
        if after_label.startswith(prompt):
            return after_label.removeprefix(prompt)
    separator = _SEPARATOR.match(after_label)
    return after_label[separator.end() :] if separator else after_label


def _answers(section: str, prompts: Collection[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    label = ""
    for line in section.splitlines():
        m = _BULLET.match(line)
        if m:
            label = m.group(1).strip()
            out[label] = _answer(m.group(2), prompts)
        elif label and line.strip() and not line.startswith(("#", ">")):
            out[label] += " " + line.strip()
    return {k: " ".join(v.split()) for k, v in out.items()}


def _section(body: str, title: str) -> str:
    m = re.search(rf"^## {title}.*?$(.*?)(?=^## |\Z)", body, re.MULTILINE | re.DOTALL)
    return m.group(1) if m else ""


def _parsed(path: Path, prompts: Collection[str]) -> Note:
    body = path.read_text(encoding="utf-8")
    head = ""
    if body.startswith("---") and "\n---" in body[3:]:
        head, _, body = body.removeprefix("---").partition("\n---")
    lines = filter(None, map(_FM_LINE.match, head.splitlines()))
    return Note(
        key=path.stem.lstrip("@"),
        path=path,
        frontmatter={m.group(1): _clean(m.group(2)) for m in lines},
        fields=_answers(_section(body, "Survey fields"), prompts),
        interrogation=_answers(_section(body, "Interrogation"), prompts),
        first_passes={
            **_answers(_section(body, "Pass 1"), prompts),
            **_answers(_section(body, "Pass 2"), prompts),
        },
    )


def read_notes(survey: Survey) -> list[Note]:
    fields = {**DEFAULT_FIELDS, **survey_fields(survey.config)}
    others = {**_FIVE_CS, **_CONTENT, **_INTERROGATION}
    prompts = [*map(_field_prompt, fields.values()), *map(_prompt, others.values())]
    return [_parsed(path, prompts) for path in sorted(survey.files.notes.glob("@*.md"))]


def _is_unread(survey: Survey, note: Note) -> bool:
    shallow = note.reading_pass < DEEP_READ
    return shallow and not note.is_by_hand and bool(note.unanswered(survey.config))


def _unread(survey: Survey) -> list[Note]:
    return [note for note in read_notes(survey) if _is_unread(survey, note)]


def thread_of(survey: Survey, note: Note) -> str:
    paper = survey.get(note.paper_id)
    return note.thread or (paper.thread if paper else "")


def problems(survey: Survey, notes: Collection[Note]) -> list[str]:
    config = survey.config
    out: list[str] = []
    for note in notes:
        where, stated = f"@{note.key}", note.frontmatter
        if note.is_by_hand:
            move = "Move its text into the note that `note` makes for its paper, then"
            out.append(f"{where}: no frontmatter. {move} delete this file")
            continue
        read = not _is_unread(survey, note)
        needed = [*config.facets, "thread"] if read else []
        for name in dict.fromkeys(["pass", "thread", "counter", *needed]):
            value = stated.get(name, "")
            problem = edit_problem(config, name, value)
            if problem and (value or name in needed):
                out.append(f"{where}: {problem}")
        if read and stated.get("pass", "") in {"", "0"}:
            how = "pass=2 when the full text was read, pass=1 when only the abstract"
            out.append(f"{where}: it is filled in, but states no pass: {how}")
        if read and (blank := note.unanswered(config)):
            out.append(f"{where}: {_no_answer(blank)}")
    return out + shared(survey, notes)


def shared(survey: Survey, notes: Iterable[Note]) -> list[str]:
    by_work: dict[str, list[tuple[str, str]]] = {}
    for note in notes:
        if paper := survey.get(note.paper_id):
            arxiv = f"arXiv {paper.arxiv.lower()}" if paper.arxiv else ""
            work = arxiv or f"paper {paper.id}"
            by_work.setdefault(work, []).append((f"@{note.key}", paper.id))
    out: list[str] = []
    for work, about in by_work.items():
        if len(about) > 1:
            problem = (
                f"{work} has {len(about)} notes: {', '.join(key for key, _ in about)} "
                "(move what they say into one, and delete the others)"
            )
            papers = {pid for _, pid in about}
            if len(papers) > 1:
                fold = next_step("folds them into one", "merge", survey.dir)
                problem += f"; the survey has it as {len(papers)} papers\n{fold}"
            out.append(problem)
    return out


def _no_answer(questions: Iterable[str]) -> str:
    return f"no answer to {', '.join(map(repr, questions))}"


def _path(survey: Survey, key: str) -> Path:
    path = survey.files.notes / f"@{key.lstrip('@').removesuffix('.md')}.md"
    if not path.is_file():
        msg = f"no note {path.name} in {survey.files.notes}"
        raise SurveyError(msg)
    return path


def check(survey: Survey, keys: Collection[str]) -> int:
    """Say what is wrong with the notes and which are still to be read, and record the
    pass and thread of each when nothing is wrong. A reader gives the `keys` of their
    own notes, and is not told the next step, which is for whoever sent them."""
    named = {_path(survey, key) for key in keys}
    notes = [n for n in read_notes(survey) if not named or n.path in named]
    if not notes:
        ranks = ranks_what_to_read(survey)
        msg = f"there is no note yet, so nothing was read in depth\n{ranks}"
        raise SurveyError(msg)
    wrong = problems(survey, notes)
    if wrong:
        say("\n".join(wrong))
        say(f"{len(wrong)} problem(s), so nothing recorded. Mend them and check again")
        return 1
    # Lazy, so that `judge` asks for each paper inside its change: another command may
    # just have taken it out. Pass 0 is that of a note made before its paper was graded.
    stated = (
        (
            note.paper_id,
            Triage(reading_pass=note.reading_pass or None, thread=note.thread or None),
        )
        for note in notes
        if survey.get(note.paper_id)
    )
    changed = reading.judge(survey, stated)
    unread = [note for note in notes if _is_unread(survey, note)]
    say(
        f"{len(notes) - len(unread)} of {len(notes)} note(s) are complete;",
        f"{changed} paper(s) updated from their notes",
    )
    shallow = [
        f"@{note.key}"
        for note in notes
        if note.reading_pass < DEEP_READ and note not in unread
    ]
    if shallow:
        say(f"complete, but from the abstract only by their pass: {', '.join(shallow)}")
    if unread:
        say("not read yet. Fill each in, or delete the note of a paper not to be read:")
        for note in unread:
            blank = f": {_no_answer(note.unanswered(survey.config))}"
            say(f"  @{note.key}{blank if note.is_begun() else ''}")
    if not named and unread:
        _say_briefs(survey)
    elif not named:
        coverage = "gives the coverage for the summary"
        say_next(survey, coverage, "status", survey.dir, "--provenance")
    return 1 if unread else 0


_FIELD = re.compile(r"[A-Za-z_][\w-]*")
_ENUMS = {
    "grade": tuple(map(str, GRADES)),
    "pass": tuple(map(str, PASSES)),
    "counter": ("true", "false"),
}


def edit_problem(config: Config, field: str, value: str) -> str | None:
    if not _FIELD.fullmatch(field):
        return f"bad field name {field!r}"
    if re.search(r"(^|\s)#", value):
        return f"{field}: value must be without ' #', which starts a comment"
    allowed = _ENUMS.get(field, ())
    if field == "thread":
        allowed = tuple(config.threads)
    if field in config.facets:
        allowed = config.facets[field].values
    # YAML writes true as `True` too.
    if allowed and (value.lower() if field == "counter" else value) not in allowed:
        return f"{field}={value or '(blank)'} not in {list(allowed)}"
    return None


def set_frontmatter(text: str, edits: Iterable[tuple[str, str]]) -> str:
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
    path = _path(survey, key)
    note = _parsed(path, ())
    if note.is_by_hand:
        msg = f"{path.name} has no frontmatter"
        raise SurveyError(msg)
    if not pairs:
        msg = f"{path.name}: no field=value given"
        raise SurveyError(msg)
    has = [*_ENUMS, "thread", "short", *survey.config.facets]
    known = {*has, *note.frontmatter}
    edits: list[tuple[str, str]] = []
    wrong: list[str] = []
    for pair in pairs:
        field, eq, value = (part.strip() for part in pair.partition("="))
        problem = f"want field=value, got {pair!r}"
        if eq:
            problem = edit_problem(survey.config, field, value)
            if not problem and field not in known:
                problem = f"no field {field!r}: a note has {', '.join(has)}"
        if problem:
            wrong.append(f"{path.stem}: {problem}")
        edits.append((field, value))
    if wrong:
        raise SurveyError("\n".join(wrong))
    return path, edits


EDIT = "KEY field=value ..."


def _words(line: str) -> list[str]:
    # shlex would take a '#' within a word for the start of a comment, so mark where one
    # starts and read no further. The mark also gets into a quoted value with a ' #',
    # which `edit_problem` refuses.
    comment = "\0"
    lexer = shlex.shlex(re.sub(r"(^|\s)#", rf"\1{comment} #", line), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(takewhile(lambda word: word != comment, lexer))


def set_fields(survey: Survey, text: str) -> int:
    planned: dict[Path, list[tuple[str, str]]] = {}
    errors: list[str] = []
    for n, line in enumerate(text.splitlines(), 1):
        try:
            words = _words(line)
            if words:
                path, edits = _edits(survey, words[0], words[1:])
                planned.setdefault(path, []).extend(edits)
        except (SurveyError, ValueError) as e:  # of shlex, for a quote with no end
            errors += [f"line {n}: {problem}" for problem in str(e).splitlines()]
    if errors:
        raise SurveyError("\n".join([*errors, "no note changed"]))
    if not planned:
        msg = f"nothing to change: write a '{EDIT}' line per note to standard input"
        raise SurveyError(msg)
    for path, edits in planned.items():
        save_text(path, set_frontmatter(path.read_text(encoding="utf-8"), edits))
    say(f"set {sum(map(len, planned.values()))} field(s) in {len(planned)} note(s)")
    keys = [path.stem.removeprefix("@") for path in planned]
    say(next_step("records pass and thread", "check-notes", survey.dir, *keys))
    return 0


def _brief(survey: Survey, number: int, focus: str, slots: Mapping[str, str]) -> str:
    """`number` counts the prompts in reader-prompt.md from 1. There remarks and prompts
    take turns, between '---' rules."""
    aims = [f"{name.capitalize()}: {text}" for name, text in survey.config.aims]
    # Not `python3`, which may be too old.
    program = [sys.executable, str(SKILL / "scripts" / "survey.py")]
    filled = {
        "AIMS": "\n".join(aims or ["(no question set)"]),
        "SURVEY_PY": shlex.join(program),
        "SURVEY_DIR": shlex.quote(str(survey.dir.resolve())),
        "NOTES_DIR": str(survey.files.notes.resolve()),
        "WEB_SOURCES": str(survey.files.web_sources.resolve()),
        "FOCUS": focus,
        **slots,
    }
    prompts = (SKILL / "reader-prompt.md").read_text(encoding="utf-8")
    text = prompts.split("\n---\n")[number * 2 - 1]
    for name, value in filled.items():
        if not value:
            text = text.replace(f"\n{{{{{name}}}}}\n", "")
    text = text.strip("\n")
    return re.sub(r"\{\{(\w+)\}\}", lambda slot: filled[slot.group(1)], text)


def _named(threads: Mapping[str, Thread]) -> str:
    return ", ".join(f"{tid} ({thread.name})" for tid, thread in threads.items())


_PAPERS_PER_READER = 10
_LIST_NOT_SEEN: tuple[ListState, ...] = ("unanswered", "none")


def _shares(threads: Mapping[str, Sequence[str]]) -> list[list[str]]:
    shares: list[list[str]] = []
    taken = 0
    for thread, keys in threads.items():
        if shares and taken + len(keys) <= _PAPERS_PER_READER:
            shares[-1].append(thread)
            taken += len(keys)
        else:
            shares.append([thread])
            taken = len(keys)
    return shares


def _unlisted(survey: Survey, unread: Iterable[Note]) -> str:
    keys = [
        f"@{note.key}"
        for note in unread
        if (paper := survey.get(note.paper_id))
        and paper.reference_list in _LIST_NOT_SEEN
    ]
    if not keys:
        return ""
    return (
        f"The survey has not seen the reference list of {', '.join(keys)}. End with up "
        "to ten works\nfrom there that bear on the question themselves, by exact title "
        "and year."
    )


def reader_brief(survey: Survey, threads: Sequence[str], focus: str) -> int:
    config = survey.config
    for thread in threads:
        if problem := config.no_thread(thread):
            msg = f"{problem}\n{survey.step_to_define(thread)}"
            raise SurveyError(msg)
    unread = [note for note in _unread(survey) if thread_of(survey, note) in threads]
    keys = [note.key for note in unread]
    if not keys:
        ranks = ranks_what_to_read(survey)
        msg = f"no note on thread {', '.join(threads)} is left to fill in\n{ranks}"
        raise SurveyError(msg)
    files = {
        thread: [f"@{n.key}.md" for n in unread if thread_of(survey, n) == thread]
        for thread in threads
    }
    facets = [f"   - `{name}`: {_facet_hint(f)}" for name, f in config.facets.items()]
    slots = {
        "NOTE_FILES": "\n".join(
            f"- thread {thread}: {', '.join(names)}"
            for thread, names in files.items()
            if names
        ),
        "NOTE_KEYS": shlex.join(keys),
        "THREADS": _named(config.threads),
        "FACETS": "\n".join(facets) or "   (none)",
        "UNLISTED": _unlisted(survey, unread),
    }
    say(_brief(survey, 1, focus, slots))
    return 0


def web_brief(survey: Survey, focus: str) -> int:
    threads = _named(survey.config.threads)
    covers = threads and f"Threads, the sub-topics to cover: {threads}"
    say(_brief(survey, 2, focus, {"THREADS": covers}))
    return 0


def check_brief(survey: Survey, focus: str) -> int:
    summary = survey.files.summary
    if not summary.is_file():
        msg = f"there is no {summary} to check yet"
        raise SurveyError(msg)
    say(_brief(survey, 3, focus, {"SUMMARY": str(summary.resolve())}))
    return 0


def say_links(survey: Survey) -> None:
    """What makes each `[@key]` of the summary a link. Markdown does not show these
    lines."""
    links = [
        f"[@{note.key}]: {paper.address}"
        for note in read_notes(survey)
        if (paper := survey.get(note.paper_id)) and paper.address
    ]
    if links:
        say("\n".join(["", *links]))


_HITS_SHOWN = 8


def find(survey: Survey, queries: Iterable[str]) -> int:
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


def scaffold(survey: Survey, papers: Iterable[Paper]) -> int:
    notes = read_notes(survey)
    by_hand = {note.key for note in notes if note.is_by_hand}
    about = {note.key: survey.get(note.paper_id) for note in notes}
    noted = {paper.id for paper in about.values() if paper}
    made = skipped = 0
    for paper in papers:
        if paper.id in noted:
            skipped += 1
            continue
        name = citekey(paper)
        marks = chain(["", *ascii_lowercase[1:]], map(str, count(2)))
        keys = (name + mark for mark in marks)
        # A note of this name whose s2id is of no paper here counts as that of this one.
        key = next(key for key in keys if key not in by_hand and not about.get(key))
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
    threads: dict[str, list[str]] = {}
    for note in _unread(survey):
        thread = thread_of(survey, note)
        known = thread if thread in survey.config.threads else ""
        threads.setdefault(known, []).append(note.key)
    known = {t: threads[t] for t in survey.config.threads if t in threads}
    for share in _shares(known):
        why = f"a prompt for one reader of {sum(len(known[t]) for t in share)} note(s)"
        say(next_step(why, "brief", survey.dir, *share))
    if "" in threads:
        say(f"on no thread of the survey, so in no brief: {', '.join(threads[''])}")
        assign = "takes 'KEY thread=ID' lines"
        say(next_step(assign, "note-set", survey.dir))
