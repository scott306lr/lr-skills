"""The notes of a survey: a file per paper that is read in depth.

A note is `@<citekey>.md`: questions under Pass 1, 2 and 3, an Interrogation and the
survey's own fields, and a frontmatter with a line for each of its facets. Readers write
into it, and `check` carries their pass and thread into the survey, so that its counts
say what was read.

A note is complete when each of its questions has an answer, but for those of Pass 3,
which are for a later and deeper reading. That goes for a paper read from its abstract
only as well, whose note stays at pass 1.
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
from paper_survey.status import say_next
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
    """What every deep read answers: name -> hint."""
    return config.fields or DEFAULT_FIELDS


def _hint(text: str) -> str:
    """What stands between the name of a survey field and its answer."""
    return f" ({' '.join(text.split())}):" if text else ":"


def _prompt(text: str) -> str:
    """What stands between any other label and its answer."""
    return f" — {text}" + ("" if text.endswith("?") else ":")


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
    links = [f"[**{name}**]({address})" for name, address in p.addresses.items()]
    facets = "".join(
        f"{name}:   # one of: {_facet_hint(facet)}\n"
        for name, facet in config.facets.items()
    )
    own = dict(survey_fields(config))
    # Asked of every paper: what becomes of its code no citation tells.
    if not any(name.lower() == "code" for name in own):
        own["Code"] = DEFAULT_FIELDS["Code"]
    fields = "".join(f"- **{name}**{_hint(hint)} \n" for name, hint in own.items())
    five_cs, content, interrogation = (
        "".join(f"- **{label}**{_prompt(text)} \n" for label, text in asked.items())
        for asked in (_FIVE_CS, _CONTENT, _INTERROGATION)
    )
    return f"""---
type: paper note
title: "{p.title.replace('"', "'")}"
authors: {", ".join(p.authors) or "?"}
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


# -- parsing ------------------------------------------------------------------
_FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]*(.*?)[ \t]*$")
# Older notes ask for a decision rationale, and the oldest in a paragraph.
_BULLET = re.compile(r"^(?:- |(?=\*\*Decision rationale\*\*))\*\*(.+?)\*\*(.*)$")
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
    # The bullets of `## Survey fields`, of `## Interrogation`, and of `## Pass 1` and
    # `## Pass 2`: label -> answer.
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
        """0 also when the note says something that is no pass."""
        stated = self.frontmatter.get("pass", "")
        return int(stated) if stated in _ENUMS["pass"] else 0

    @property
    def is_by_hand(self) -> bool:
        """Whether it is a text of the user's own, which has no frontmatter to say what
        paper it is on."""
        return not self.frontmatter

    @property
    def is_counter(self) -> bool:
        return self.frontmatter.get("counter", "").lower() == "true"

    def answer(self, name: str) -> str:
        """The answer to a field by exact name, else by one that is meant for it. Survey
        fields win over Interrogation."""
        answers = {**self.interrogation, **self.fields}
        near = (v for k, v in answers.items() if is_label_of(k, name))
        return answers.get(name) or next(filter(None, near), "")

    def is_begun(self) -> bool:
        parts = (self.first_passes, self.interrogation, self.fields)
        return any(any(part.values()) for part in parts)

    def unanswered(self, config: Config) -> list[str]:
        """The questions that keep it from being complete: what stands in the note
        itself, and each survey field. So a note from before another question was asked
        does not lack it."""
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
    if body.startswith("---") and "\n---" in body[3:]:
        head, _, body = body.removeprefix("---").partition("\n---")
    lines = filter(None, map(_FM_LINE.match, head.splitlines()))
    return Note(
        key=path.stem.lstrip("@"),
        path=path,
        frontmatter={m.group(1): _clean(m.group(2)) for m in lines},
        fields=_bullets(_section(body, "Survey fields"), asked),
        interrogation=_bullets(_section(body, "Interrogation"), asked),
        first_passes={
            **_bullets(_section(body, "Pass 1"), asked),
            **_bullets(_section(body, "Pass 2"), asked),
        },
    )


def read_notes(survey: Survey) -> list[Note]:
    fields = {**DEFAULT_FIELDS, **survey_fields(survey.config)}
    prompts = {**_FIVE_CS, **_CONTENT, **_INTERROGATION}
    asked = [*map(_hint, fields.values()), *map(_prompt, prompts.values())]
    return [_parsed(path, asked) for path in sorted(survey.files.notes.glob("@*.md"))]


def _is_unread(survey: Survey, note: Note) -> bool:
    """Whether a reader still has to fill it in. One that is complete below pass 2 was
    read from the abstract, as there was no more to read. A text by hand is no form to
    fill in: `problems` names it."""
    shallow = note.reading_pass < DEEP_READ
    return shallow and not note.is_by_hand and bool(note.unanswered(survey.config))


def _unread(survey: Survey) -> list[Note]:
    return [note for note in read_notes(survey) if _is_unread(survey, note)]


def thread_of(survey: Survey, note: Note) -> str:
    """The thread in a note, and when it has none that of its paper."""
    paper = survey.get(note.paper_id)
    return note.thread or (paper.thread if paper else "")


# -- check ---------------------------------------------------------------------
def problems(survey: Survey, notes: Collection[Note]) -> list[str]:
    """What is wrong: every note has frontmatter, which says what paper it is on; every
    pass is one and every thread one of the survey's; a note that was read is complete,
    says how deeply, has a thread and has valid facets; no two notes are on one work."""
    config = survey.config
    out: list[str] = []
    for note in notes:
        where, stated = f"@{note.key}", note.frontmatter
        if note.is_by_hand:
            move = "Move its text into the note that `note` makes for its paper, then"
            out.append(f"{where}: no frontmatter. {move} delete this file")
            continue
        read = not _is_unread(survey, note)
        # What a note that was read must have, and what no note may get wrong.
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
    """The works that have several notes, each with what to do."""
    by_work: dict[str, list[tuple[str, str]]] = {}  # the notes, each with its paper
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
            if len(papers) > 1:  # else the paper without a note gets one again
                fold = next_step("folds them into one", "merge", survey.dir)
                problem += f"; the survey has it as {len(papers)} papers\n{fold}"
            out.append(problem)
    return out


def _no_answer(questions: Iterable[str]) -> str:
    return f"no answer to {', '.join(map(repr, questions))}"


def _path(survey: Survey, key: str) -> Path:
    """The file of a note, by its KEY with or without the '@' and '.md'."""
    path = survey.files.notes / f"@{key.lstrip('@').removesuffix('.md')}.md"
    if not path.is_file():
        msg = f"no note {path.name} in {survey.files.notes}"
        raise SurveyError(msg)
    return path


def check(survey: Survey, keys: Collection[str]) -> int:
    """Say what is wrong with the notes, or with those named, and which are still to be
    read. When nothing is wrong, record the pass and thread that each one states, so
    that the survey counts as read what a note shows. Pass 0 states nothing: a note made
    before its paper was judged still says so. A reader names their own notes, and is
    not told of the next step, which is for whoever sent them."""
    named = {_path(survey, key) for key in keys}
    notes = [n for n in read_notes(survey) if not named or n.path in named]
    if not notes:
        why = "ranks what to read"
        rank = next_step(why, "show", survey.dir, "survey", "--to-read")
        msg = f"there is no note yet, so nothing was read in depth\n{rank}"
        raise SurveyError(msg)
    wrong = problems(survey, notes)
    if wrong:
        say("\n".join(wrong))
        say(f"{len(wrong)} problem(s), so nothing recorded. Mend them and check again")
        return 1
    # Whether a paper is still here is asked in the change, as another command may just
    # have taken it out.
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


# -- frontmatter edits ----------------------------------------------------------
_FIELD = re.compile(r"[A-Za-z_][\w-]*")
_ENUMS = {
    "grade": tuple(map(str, GRADES)),
    "pass": tuple(map(str, PASSES)),
    "counter": ("true", "false"),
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
    # YAML writes true as `True` too.
    if allowed and (value.lower() if field == "counter" else value) not in allowed:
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
    # Only these, as a reader who sets them is not to look after the notes of others.
    keys = [path.stem.removeprefix("@") for path in planned]
    say(next_step("records pass and thread", "check-notes", survey.dir, *keys))
    return 0


# -- briefs: filled prompts for readers ---------------------------------------
def _brief(survey: Survey, number: int, slots: Mapping[str, str]) -> str:
    """The prompt in reader-prompt.md with this number, every {{SLOT}} filled. An empty
    slot that has a line to itself goes with that line. Prompts and the remarks on them
    take turns there, between '---' rules."""
    aims = [f"{name.capitalize()}: {text}" for name, text in survey.config.aims]
    # The Python that runs this one, as another may be too old.
    program = [sys.executable, str(SKILL / "scripts" / "survey.py")]
    filled = {
        "AIMS": "\n".join(aims or ["(no question set)"]),
        "SURVEY_PY": shlex.join(program),
        "SURVEY_DIR": shlex.quote(str(survey.dir.resolve())),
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
    """Threads as a prompt names them; "" when there are none."""
    return ", ".join(f"{tid} ({thread.name})" for tid, thread in threads.items())


_A_SHARE = 10  # papers that one reader takes, enough to see where they disagree
# The states of a paper of which nobody has seen the reference list.
_NO_LIST: tuple[ListState, ...] = ("unanswered", "none")


def _shares(threads: Mapping[str, Sequence[str]]) -> list[list[str]]:
    """The threads that one reader takes together: as many small ones, in their order,
    as make up a share, and a large one by itself."""
    shares: list[list[str]] = []
    taken = 0
    for thread, keys in threads.items():
        if shares and taken + len(keys) <= _A_SHARE:
            shares[-1].append(thread)
            taken += len(keys)
        else:
            shares.append([thread])
            taken = len(keys)
    return shares


def _unlisted(survey: Survey, unread: Iterable[Note]) -> str:
    """What to ask of a reader when citations led nowhere from some of the papers."""
    keys = [
        f"@{note.key}"
        for note in unread
        if (paper := survey.get(note.paper_id)) and paper.reference_list in _NO_LIST
    ]
    if not keys:
        return ""
    return (
        f"The survey has not seen the reference list of {', '.join(keys)}. End with up "
        "to ten works\nfrom there that bear on the question themselves, by exact title "
        "and year."
    )


def reader_brief(survey: Survey, threads: Sequence[str], focus: str) -> int:
    """Print the prompt for the reader of these threads: their notes that are still to
    be read."""
    config = survey.config
    for thread in threads:
        if problem := config.no_thread(thread):
            msg = f"{problem}\n{survey.step_to_define(thread)}"
            raise SurveyError(msg)
    unread = [note for note in _unread(survey) if thread_of(survey, note) in threads]
    keys = [note.key for note in unread]
    if not keys:
        why = "ranks what to read"
        rank = next_step(why, "show", survey.dir, "survey", "--to-read")
        msg = f"no note on thread {', '.join(threads)} is left to fill in\n{rank}"
        raise SurveyError(msg)
    files = {
        thread: [f"@{n.key}.md" for n in unread if thread_of(survey, n) == thread]
        for thread in threads
    }
    facets = [f"   - `{name}`: {_facet_hint(f)}" for name, f in config.facets.items()]
    slots = {
        "FOCUS": focus,
        "NOTES_DIR": str(survey.files.notes.resolve()),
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
    say(_brief(survey, 1, slots))
    return 0


def web_brief(survey: Survey, focus: str) -> int:
    """Print the prompt for reading what is no paper."""
    threads = _named(survey.config.threads)
    slots = {
        "THREADS": threads and f"Threads, the sub-topics to cover: {threads}",
        "FOCUS": focus,
        "WEB_SOURCES": str(survey.files.web_sources.resolve()),
        "NOTES_DIR": str(survey.files.notes.resolve()),
    }
    say(_brief(survey, 2, slots))
    return 0


def check_brief(survey: Survey, focus: str) -> int:
    """Print the prompt for the one who checks the summary."""
    if not survey.files.summary.is_file():
        msg = f"there is no {survey.files.summary} to check yet"
        raise SurveyError(msg)
    slots = {
        "FOCUS": focus,
        "SUMMARY": str(survey.files.summary.resolve()),
        "WEB_SOURCES": str(survey.files.web_sources.resolve()),
        "NOTES_DIR": str(survey.files.notes.resolve()),
    }
    say(_brief(survey, 3, slots))
    return 0


def say_links(survey: Survey) -> None:
    """Where each `[@key]` of the summary leads, in the form of Markdown that shows
    nothing itself."""
    links = [
        f"[@{note.key}]: {paper.address}"
        for note in read_notes(survey)
        if (paper := survey.get(note.paper_id)) and paper.address
    ]
    if links:
        say("\n".join(["", *links]))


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
    """Write a note for each paper that has none. When a note about another paper, or a
    text by hand, has its name, a letter tells them apart."""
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
        keys = (name + mark for mark in chain(["", *_LETTERS], map(str, count(2))))
        # A note that does not say which paper it is about has the name of this one.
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
    """Name the brief that covers each note still to be read, and the notes that none
    covers."""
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
