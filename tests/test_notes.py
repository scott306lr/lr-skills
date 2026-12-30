from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from paper_survey.folder import Survey
from paper_survey.notes import check
from paper_survey.world import World

from tests.support import SURVEY_PY, Folder, commands_in, record

if TYPE_CHECKING:
    from tests.support import Runner

EXPERTS = record("k1", "Keep paper about speculative experts", arxiv="2402.00002")
ROUTING = record("k2", "Second keep paper about routing")


def rewrite(note: Path, *changes: tuple[str, str]) -> None:
    """Edit a note as a reader does."""
    text = note.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    _ = note.write_text(text, encoding="utf-8")


def fill(note: Path, *but: str) -> None:
    """Answer every question of a note, but for these and those of Pass 3."""
    lines = note.read_text(encoding="utf-8").split("\n")
    for i, line in enumerate(lines):
        asked = re.match(r"- \*\*(.+?)\*\*", line)
        if asked and asked.group(1) not in but:
            lines[i] = f"{line.rstrip()} Said."
    _ = note.write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture
def noted(folder: Folder) -> Folder:
    """Two papers in the survey with an empty note each."""
    folder.enter(EXPERTS, ROUTING, grade=4)
    _ = folder.run("note")
    return folder


@pytest.fixture
def read(noted: Folder) -> Folder:
    """The same, and the first note is filled in but for its main result."""
    note = noted.note("k1")
    _ = noted.edit(note.stem, "pass=2", "thread=A", "guarantee=lossy")
    fill(note, "Main result")
    return noted


# -- scaffolding ---------------------------------------------------------------------
def test_a_note_asks_what_the_survey_asks(noted: Folder) -> None:
    text = noted.note("k1").read_text(encoding="utf-8")
    assert "## Survey fields\n- **Setting** (models): \n- **Main result**: \n" in text
    assert "guarantee:   # one of: lossless | lossy\n" in text
    assert "\nthread: \n" in text
    assert "https://arxiv.org/abs/2402.00002" in text


def test_a_note_asks_for_the_code_once(folder: Folder) -> None:
    folder.enter(EXPERTS, ROUTING, grade=4)
    _ = folder.run("init", "--field", "Code generation result:score")
    _ = folder.run("note", "k1")
    note = folder.note("k1")
    hint = "(what `repos` says of each repository, or none)"
    assert f"\n- **Code** {hint}: \n" in note.read_text(encoding="utf-8")
    # The answer to a field whose name begins alike is none to this one.
    fill(note, "Code")
    _ = folder.edit(note.stem, "pass=2", "thread=A", "guarantee=lossy")
    out = folder.run("check-notes", note.stem, code=1).out
    assert "no answer to 'Code'\n" in out
    _ = folder.run("init", "--field", "code:links")
    _ = folder.run("note", "k2")
    text = folder.note("k2").read_text(encoding="utf-8")
    assert "\n- **code** (links): \n" in text
    assert "**Code**" not in text


def test_a_note_starts_with_what_the_survey_knows(folder: Folder) -> None:
    folder.enter(
        {
            **record("k1", 'On "Fast" Experts', arxiv="2402.00002"),
            "externalIds": {"ArXiv": "2402.00002", "DOI": "10.1/x"},
            "url": "https://s2/k1",
            "venue": "ICML",
        },
        grade=4,
        thread="A",
    )
    done = folder.run("note")
    assert "1 note(s) created, 0 skipped" in done.out
    path = folder.dir / "notes" / "@lovelace2025fast.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("""---
type: paper note
title: "On 'Fast' Experts"
authors: Ada Lovelace, Alan Turing
venue: "ICML"
date: 2025
grade: 4
pass: 1
s2id: k1
citations: 10
thread: A
short:   # 1-3 word label for the atlas; blank = a name in the title, or authors
counter: false   # true if its main result speaks against what the others claim
guarantee:   # one of: lossless | lossy
---
# On "Fast" Experts

> [!info]- Info [**arXiv**](https://arxiv.org/abs/2402.00002) | \
[**DOI**](https://doi.org/10.1/x) | [**S2**](https://s2/k1)

> **Abstract:** Abstract of On "Fast" Experts.
""")


def test_a_note_can_be_made_of_a_paper_of_which_little_is_known(
    folder: Folder,
) -> None:
    folder.set_meta(fields=[], facets={}, threads={})
    line = '{"paperId": "p1", "pass": 0}\n'
    _ = (folder.dir / "papers.jsonl").write_text(line, encoding="utf-8")
    _ = folder.run("note", "p1")
    text = (folder.dir / "notes" / "@anonnd.md").read_text(encoding="utf-8")
    assert 'authors: ?\nvenue: "Preprint"\ndate: \ngrade: \npass: 0\n' in text
    assert "(no external links)" in text
    assert "(none fetched)" in text
    asked = """## Survey fields
- **Setting** (models, hardware, batch size / scale): \n\
- **Mechanism** (one line): \n\
- **Main result** (numbers with their baseline, and where the paper has them): \n\
- **Benchmarks** (exactly which datasets / metrics): \n\
- **Code** (what `repos` says of each repository, or none): \n\
- **Relevance** (one line, to the survey question): \n"""
    assert asked in text


@pytest.mark.parametrize(
    ("author", "title", "key"),
    [
        ("Jürgen Müller", "The Art of Übermodels", "mller2025art"),
        ("James Lee-Thorp", "A 4-bit Model", "leethorp2025bit"),
        ("Plato", "Towards an End", "plato2025end"),
        ("Ada King Lovelace", "On the Use of 2 Experts", "lovelace2025use"),
    ],
)
def test_a_note_is_named_after_the_first_author_the_year_and_the_title(
    folder: Folder, author: str, title: str, key: str
) -> None:
    folder.enter({**record("k1", title), "authors": [{"name": author}]}, grade=4)
    _ = folder.run("note")
    # Notes and atlas.json refer to a note by this name, so it can never change.
    assert folder.note("k1").stem == f"@{key}"


def test_a_folder_without_notes_yet_gets_them(folder: Folder) -> None:
    (folder.dir / "notes").rmdir()  # git does not keep an empty folder
    folder.enter(EXPERTS, grade=4)
    _ = folder.run("note")
    assert folder.note("k1").is_file()


def test_papers_with_the_same_name_get_a_letter(folder: Folder) -> None:
    folder.enter(*(record(p, f"Experts {p}") for p in ("k1", "k2", "k3")))
    _ = folder.judge("k1 2", "k2 2", "k3 2")
    assert "0 note(s) created" in folder.run("note").out
    _ = folder.run("note", "k1", "k2", "k3")
    names = {path.stem for path in (folder.dir / "notes").glob("@*.md")}
    key = "@lovelace2025experts"
    assert names == {key, f"{key}b", f"{key}c"}
    assert "0 note(s) created, 3 skipped" in folder.run("note", "k1", "k2", "k3").out


def test_a_paper_whose_name_another_has_gets_a_letter_too(folder: Folder) -> None:
    folder.enter(record("k1", "Experts k1"), record("k2", "Experts k2"))
    _ = folder.run("note", "k1")
    _ = folder.run("note", "k2")
    assert folder.note("k1").stem == "@lovelace2025experts"
    assert folder.note("k2").stem == "@lovelace2025expertsb"
    done = folder.run("note", "k2")
    assert "0 note(s) created, 1 skipped (already there)" in done.out


def test_more_papers_than_letters_can_have_one_name(folder: Folder) -> None:
    folder.enter(*(record(f"p{n}", f"Experts {n}") for n in range(28)), grade=4)
    assert "28 note(s) created" in folder.run("note").out
    names = {path.stem for path in (folder.dir / "notes").glob("@*.md")}
    assert {"@lovelace2025expertsz", "@lovelace2025experts3"} < names


def test_a_note_that_names_no_paper_is_taken_for_the_one_it_is_called_after(
    noted: Folder,
) -> None:
    rewrite(noted.note("k1"), ("s2id: k1", "s2id:"))
    assert "0 note(s) created, 2 skipped" in noted.run("note").out
    # It is the note of one paper only.
    noted.enter(record("k3", "Keep another paper"), grade=4)
    assert "1 note(s) created, 2 skipped" in noted.run("note").out
    assert noted.note("k3").stem == "@lovelace2025keepb"


def test_a_paper_named_twice_gets_one_note(folder: Folder) -> None:
    folder.enter(EXPERTS, ROUTING)
    _ = folder.run("merge", "k1", "k2")
    done = folder.run("note", "k1", "k1", "k2")
    assert "1 note(s) created" in done.out
    assert len(list((folder.dir / "notes").glob("@*.md"))) == 1


def test_a_paper_has_its_note_under_whatever_name(noted: Folder) -> None:
    _ = noted.note("k1").rename(noted.dir / "notes" / "@mine.md")
    assert "0 note(s) created, 2 skipped" in noted.run("note").out
    _ = noted.run("merge", "k2", "k1")
    noted.enter(record("k3", "Routing", arxiv="2402.00002"), grade=4)
    _ = noted.run("merge", "k3", "k2")
    assert "0 note(s) created, 1 skipped" in noted.run("note").out


def test_a_note_says_how_to_choose_a_facet(folder: Folder) -> None:
    rule = "Lossless means the output\n distribution is unchanged."
    _ = folder.run("init", "--facet", f"guarantee=lossless,lossy:{rule}")
    folder.enter(EXPERTS, grade=4)
    _ = folder.run("note")
    hint = (
        "one of: lossless | lossy. Lossless means the output distribution is unchanged."
    )
    text = folder.note("k1").read_text(encoding="utf-8")
    assert f"guarantee:   # {hint}\n" in text


def test_a_title_may_hold_the_signs_that_mean_something_in_a_note(
    folder: Folder,
) -> None:
    folder.enter(record("k1", "Ranked # 1 --- in Everything"), grade=4)
    _ = folder.run("note")
    assert (
        "pass=1  Ranked # 1 --- in Everything" in folder.run("note-find", "ranked").out
    )


def test_new_notes_lead_to_the_briefs_that_cover_them(folder: Folder) -> None:
    folder.enter(EXPERTS, grade=4, thread="B")
    folder.enter(ROUTING, grade=4)
    folder.enter(record("k3", "Old times"), grade=4, thread="Gone")
    out = folder.run("note").out
    loose = ", ".join(folder.note(pid).stem[1:] for pid in ("k3", "k2"))
    assert f"on no thread of the survey, so in no brief: {loose}" in out
    place = str(folder.dir)
    assert commands_in(out) == [["brief", place, "B"], ["note-set", place]]


def test_a_written_note_is_left_alone(read: Folder) -> None:
    before = read.files()
    _ = read.run("note")
    assert read.files() == before


def test_notes_can_be_asked_for_by_the_start_of_an_id_all_or_none(
    folder: Folder,
) -> None:
    folder.enter(
        record("k1aaaa", "Keep paper about speculative experts"),
        record("k2bbbb", "Second keep paper about other things"),
        record("k3cccc", "Third keep paper nobody asked for"),
        grade=4,
    )
    notes = folder.dir / "notes"
    done = folder.run("note", "k1", "zz", code=1)
    assert "no paper of the survey has the id 'zz'" in done.err
    done = folder.run("note", "k", code=1)
    assert "3 papers have an id that starts with 'k'" in done.err
    assert list(notes.glob("@*.md")) == []
    _ = folder.run("note", "k1", "k2")
    assert len(list(notes.glob("@*.md"))) == 2


# -- check ---------------------------------------------------------------------------
QUESTIONS = """'Category', 'Context', 'Correctness', 'Contribution', 'Clarity', \
'Grade rationale', 'Summary', 'Figures/tables', 'References', 'Problem', 'Claim', \
'Evidence', 'Limitations', 'Verdict', 'Setting', 'Main result', 'Code'"""


def test_check_wants_every_question_of_a_read_note_answered(noted: Folder) -> None:
    note = noted.note("k1")
    _ = noted.edit(note.stem, "pass=2", "thread=A", "guarantee=lossy")
    out = noted.run("check-notes", code=1).out
    assert out.startswith(f"{note.stem}: no answer to {QUESTIONS}\n")
    assert "1 problem(s), so nothing recorded" in out
    assert noted.papers()["k1"]["pass"] == 1
    fill(note, "Clarity", "Verdict", "Main result")
    out = noted.run("check-notes", code=1).out
    assert "no answer to 'Clarity', 'Verdict', 'Main result'\n" in out


OLD_NOTE = """---
type: paper note
title: "Keep paper about speculative experts"
pass: 2
s2id: k1
thread: A
guarantee: lossy
---
## Pass 1 — the 5 C's
- **Category** — new-system / measurement / analysis / survey / tool / theory: Said.
- **Context** — what it builds on / competes with: Said.
- **Correctness** — do the core assumptions pass a smell test?
- **Contribution** — 1-3 things claimed new: Said.
- **Clarity** — well written?

**Decision rationale** — relevance (near my work?) x significance (worth my hours?):

## Pass 2 — content read (~1 hr) — then set `pass: 2`
> Skip proofs; study figures & tables.
- Summary (with evidence):
- Figures/tables worth citing:
- References to chase:

## Interrogation — the critical lens
- **Problem** — what problem, why it matters: Said.
- **Claim** — what exactly is asserted new (state precisely): Said.
- **Evidence** — experiments / benchmarks / ablations, under what setup: Said.
- **Limitations** — what must hold, strongest objection: Said.

> Does the evidence support the claim, at the scope the claim is stated?

**Partly.**

## Survey fields
- **Setting** (models): Said.
- **Main result**: Said.
"""


def test_check_asks_an_old_note_only_what_it_asked(folder: Folder) -> None:
    folder.enter(EXPERTS, grade=4)
    note = folder.dir / "notes" / "@lovelace2025keep.md"
    _ = note.write_text(OLD_NOTE, encoding="utf-8")
    blank = "no answer to 'Correctness', 'Clarity', 'Decision rationale'\n"
    assert f"{note.stem}: {blank}" in folder.run("check-notes", code=1).out
    # When nobody has begun to read it, it is only named.
    untouched = OLD_NOTE.replace(" Said.", "").replace("**Partly.**\n", "")
    unread = untouched.replace("pass: 2", "pass: 1", 1)
    _ = note.write_text(unread, encoding="utf-8")
    assert f"\n  {note.stem}\n" in folder.run("check-notes", code=1).out
    _ = note.write_text(OLD_NOTE.replace("?\n", "? Yes.\n"), encoding="utf-8")
    rewrite(note, ("(worth my hours?):", "(worth my hours?): High."))
    assert "1 of 1 note(s) are complete" in folder.run("check-notes").out


def test_check_fails_when_there_is_no_note(folder: Folder) -> None:
    done = folder.run("check-notes", code=1)
    assert done.out == ""
    assert "there is no note yet, so nothing was read in depth" in done.err
    assert commands_in(done.err) == [["show", str(folder.dir), "survey", "--to-read"]]


def complete(folder: Folder) -> None:
    """Answer the last question of the first note."""
    fill(folder.note("k1"), "nothing else")


def test_check_fails_while_a_note_is_unread_and_records_the_others(
    read: Folder,
) -> None:
    read.looked_wide()
    complete(read)
    _ = read.judge("k2 - B")
    out = read.run("check-notes", code=1).out
    assert "1 of 2 note(s) are complete; 1 paper(s) updated from their notes" in out
    unread = read.note("k2")
    assert f"not to be read:\n  {unread.stem}\n" in out
    assert commands_in(out) == [["brief", str(read.dir), "B"]]
    papers = read.papers()
    assert [(papers[p]["pass"], papers[p]["thread"]) for p in ("k1", "k2")] == [
        (2, "A"),
        (1, "B"),
    ]
    # Of a note that a reader left half-way it says what is missing.
    fill(unread, "Setting")
    assert f"  {unread.stem}: no answer to 'Setting'\n" in (
        read.run("check-notes", code=1).out
    )
    unread.unlink()
    out = read.run("check-notes").out
    assert "1 of 1 note(s) are complete" in out
    # A paper waits to be traced, but the human may end the search there.
    coverage = ["status", str(read.dir), "--provenance"]
    assert commands_in(out) == [["trace", str(read.dir)], coverage]
    known = [record(f"on{n}", f"On the question {n}") for n in range(20)]
    read.enter(*known, grade=4)
    read.outside.hits["q"] = known
    _ = read.run("trace")
    _ = read.run("seed", "--query", "q")
    assert commands_in(read.run("check-notes").out) == [coverage]


def test_a_paper_read_from_its_abstract_is_done_and_named(read: Folder) -> None:
    complete(read)
    note = read.note("k2")
    fill(note)
    out = read.run("check-notes", code=1).out
    assert f"{note.stem}: thread=(blank) not in ['A', 'B']" in out
    assert f"{note.stem}: guarantee=(blank) not in" in out
    _ = read.edit(note.stem, "thread=B", "guarantee=lossless")
    out = read.run("check-notes").out
    assert f"from the abstract only by their pass: {note.stem}\n" in out
    assert "2 of 2 note(s) are complete" in out
    assert read.papers()["k2"]["pass"] == 1
    assert "no note on thread B is left" in read.run("brief", "B", code=1).err


@pytest.mark.parametrize("stated", ["pass:", "pass: 0"])
def test_a_note_that_was_read_says_how_deeply(read: Folder, stated: str) -> None:
    complete(read)
    note = read.note("k1")
    rewrite(note, ("pass: 2\n", f"{stated}\n"))
    out = read.run("check-notes", code=1).out
    assert f"{note.stem}: it is filled in, but states no pass: pass=2 when" in out
    assert "so nothing recorded" in out


def test_a_counter_paper_is_marked_in_words_the_atlas_knows(read: Folder) -> None:
    complete(read)
    note = read.note("k1")
    read.note("k2").unlink()
    line = re.compile("^counter:.*$", re.MULTILINE)
    for stated, code in (("yes", 1), ("True", 0), ("false", 0), ("", 0)):
        text = line.sub(f"counter: {stated}", note.read_text(encoding="utf-8"))
        _ = note.write_text(text, encoding="utf-8")
        out = read.run("check-notes", code=code).out
        assert ("counter=yes not in ['true', 'false']" in out) == bool(code)


@pytest.mark.parametrize("start", ["", "---\nSetting: a rule, and no frontmatter\n"])
def test_a_text_by_hand_is_kept_and_its_paper_gets_a_note(
    folder: Folder, start: str
) -> None:
    folder.enter(EXPERTS, grade=4)
    _ = folder.run("note")
    own = folder.note("k1")  # the name that a note of this paper would have
    text = f"{start}# My own write-up\n\n## Claim\n\nIt holds.\n"
    _ = own.write_text(text, encoding="utf-8")
    out = folder.run("check-notes", code=1).out
    assert f"{own.stem}: no frontmatter. Move its text into the note that" in out
    assert "not read yet" not in out
    # The note to move the text to is made beside it, and is the only one to be read.
    out = folder.run("note").out
    assert "1 note(s) created, 0 skipped" in out
    assert folder.note("k1").stem == f"{own.stem}b"
    assert own.read_text(encoding="utf-8") == text
    assert f"in no brief: {own.stem.removeprefix('@')}b\n" in out
    assert "0 note(s) created, 1 skipped" in folder.run("note").out
    # Once the text is moved and the file deleted, as the check says, all is well.
    moved = folder.note("k1")
    _ = folder.edit(moved.stem, "pass=2", "thread=A", "guarantee=lossy")
    fill(moved)
    own.unlink()
    assert "1 of 1 note(s) are complete" in folder.run("check-notes").out
    assert "0 note(s) created, 1 skipped" in folder.run("note").out


def test_a_reader_checks_their_own_notes_only(read: Folder) -> None:
    mine, other = read.note("k1").stem, read.note("k2")
    rewrite(other, ("thread: ", "thread: Z"))
    done = read.run("check-notes", mine, code=1)
    assert done.out.startswith(f"{mine}: no answer to 'Main result'\n1 problem(s)")
    complete(read)
    for key in (mine, mine.removeprefix("@"), f"{mine}.md"):
        out = read.run("check-notes", key).out
        assert out.startswith("1 of 1 note(s) are complete;")
        assert commands_in(out) == []
    assert read.papers()["k1"]["pass"] == 2
    rewrite(other, ("thread: Z", "thread: B"))
    done = read.run("check-notes", mine, other.stem, code=1)
    assert f"  {other.stem}\n" in done.out
    assert commands_in(done.out) == []
    done = read.run("check-notes", mine, "nosuchkey", code=1)
    assert "no note @nosuchkey.md" in done.err


def test_check_passes_over_a_paper_that_another_command_just_took_out(
    read: Folder,
) -> None:
    complete(read)
    survey = Survey.open(read.dir, World())
    papers = read.dir / "papers.jsonl"
    first, _ = papers.read_text(encoding="utf-8").splitlines(keepends=True)
    _ = papers.write_text(first, encoding="utf-8")
    _ = check(survey, [])
    assert {pid: p["pass"] for pid, p in read.papers().items()} == {"k1": 2}


def test_a_note_that_takes_its_pass_back_does_so_in_the_survey(read: Folder) -> None:
    complete(read)
    mine = read.note("k1").stem
    _ = read.run("check-notes", mine)
    _ = read.edit(mine, "pass=1")
    _ = read.run("check-notes", mine)
    assert read.papers()["k1"]["pass"] == 1


def test_check_wants_facets_to_have_a_value_of_the_survey(read: Folder) -> None:
    rewrite(read.note("k1"), ("guarantee: lossy", "guarantee: lossyish"))
    assert "guarantee=lossyish not in" in read.run("check-notes", code=1).out


def test_check_finds_answers_in_the_ways_readers_write_them(read: Folder) -> None:
    rewrite(
        read.note("k1"),
        ("guarantee: lossy", "guarantee: 'lossy'  # by its own proof"),
        ("- **Main result**: \n", "- **Main result (speed)?**\n  1.3x, and\n  2x\n"),
    )
    done = read.run("check-notes", read.note("k1").stem)
    assert "1 of 1 note(s) are complete; 1 paper(s) updated" in done.out


def test_check_finds_answers_wherever_they_were_written(read: Folder) -> None:
    rewrite(
        read.note("k1"),
        ("- **Main result**: \n", "- **MAIN RESULT**: 2x\n"),
        ("- **Setting** (models): Said.\n", ""),
        (
            "## Interrogation — the critical lens\n",
            "## Interrogation — the critical lens\n- **Setting**: Qwen3-30B\n",
        ),
    )
    _ = read.run("check-notes", read.note("k1").stem)


def test_check_takes_no_hint_for_an_answer(noted: Folder) -> None:
    note = noted.note("k1")
    _ = noted.edit(note.stem, "pass=2", "thread=A", "guarantee=lossy")
    rewrite(note, ("- **Setting** (models): \n", "- **Setting** (models):\n"))
    assert "'Setting', 'Main result', " in noted.run("check-notes", code=1).out


@pytest.mark.parametrize(
    "hint",
    [
        "GPU: which?",
        "models, hardware (GPU: type)",
        "sizes (small (7B): yes): all",
        "a) models: names, or b) sizes",
        "one line\nand another: long",
    ],
)
def test_check_takes_no_hint_for_an_answer_whatever_it_says(
    folder: Folder, hint: str
) -> None:
    _ = folder.run("init", "--field", f"Setting:{hint}")
    folder.enter(EXPERTS, grade=4)
    _ = folder.run("note")
    note = folder.note("k1")
    _ = folder.edit(note.stem, "pass=2", "thread=A")
    fill(note, "Setting")
    assert "no answer to 'Setting'\n" in folder.run("check-notes", code=1).out


def test_check_knows_the_hint_a_field_had_before(noted: Folder) -> None:
    note = noted.note("k1")
    _ = noted.edit(note.stem, "pass=2")
    rewrite(note, ("**Setting** (models): ", "**Setting** (models (GPU: type)): "))
    assert "'Setting'" in noted.run("check-notes", code=1).out
    rewrite(note, ("(GPU: type)): ", "(GPU: type)): 7B"))
    assert "'Setting'" not in noted.run("check-notes", code=1).out


def test_check_wants_a_pass_and_a_thread_that_are_one_of_every_note(
    noted: Folder,
) -> None:
    rewrite(noted.note("k2"), ("pass: 1", "pass: two"), ("thread: ", "thread: Z"))
    out = noted.run("check-notes", code=1).out
    assert "pass=two not in ['0', '1', '2', '3']" in out
    assert "thread=Z not in ['A', 'B']" in out
    assert "2 problem(s)" in out


def test_check_wants_a_thread_of_the_survey(read: Folder) -> None:
    rewrite(read.note("k1"), ("thread: A", "thread: Z"))
    assert "thread=Z not in ['A', 'B']" in read.run("check-notes", code=1).out
    rewrite(read.note("k1"), ("thread: Z", "thread: "))
    done = read.run("check-notes", code=1)
    assert "thread=(blank) not in ['A', 'B']" in done.out
    read.set_meta(threads={})
    assert "thread=" not in read.run("check-notes", code=1).out


def test_check_finds_two_notes_about_one_arxiv_paper(noted: Folder) -> None:
    twin = noted.note("k1").with_name("@zz2024twin.md")
    _ = twin.write_text(noted.note("k1").read_text(encoding="utf-8"), encoding="utf-8")
    done = noted.run("check-notes", code=1)
    assert "arXiv 2402.00002 has 2 notes: @lovelace2025keep, @zz2024twin" in done.out
    assert "papers" not in done.out


def test_check_says_when_two_notes_are_on_two_papers_of_one_work(
    folder: Folder,
) -> None:
    folder.enter(EXPERTS, {**ROUTING, "externalIds": EXPERTS["externalIds"]})
    _ = folder.run("note", "k1", "k2")
    done = folder.run("check-notes", code=1)
    assert "has 2 notes: " in done.out
    assert "the survey has it as 2 papers" in done.out
    assert commands_in(done.out) == [["merge", str(folder.dir)]]
    _ = folder.run("merge")
    assert "the survey has it" not in folder.run("check-notes", code=1).out


def test_check_moves_a_paper_to_the_thread_of_its_note_and_no_more(
    folder: Folder,
) -> None:
    folder.enter(EXPERTS, grade=4, thread="B")
    _ = folder.run("note")
    _ = folder.edit(folder.note("k1").stem, "thread=A", "grade=1")
    _ = folder.run("check-notes", code=1)  # as it is unread
    paper = folder.papers()["k1"]
    assert (paper["thread"], paper["grade"]) == ("A", 4)


@pytest.mark.parametrize("unread", ["pass:", "pass: 0"])
def test_check_leaves_what_a_note_does_not_say(folder: Folder, unread: str) -> None:
    folder.enter(ROUTING, grade=4, thread="B", **{"pass": 2})
    _ = folder.run("note")
    rewrite(folder.note("k2"), ("pass: 2", unread), ("thread: B", "thread:"))
    stray = folder.dir / "notes" / "@stray2025note.md"
    _ = stray.write_text("---\ns2id: gone\npass: 1\nthread: A\n---\n")
    before = folder.papers()
    assert "0 paper(s) updated" in folder.run("check-notes", code=1).out
    assert folder.papers() == before


def test_the_note_of_a_paper_merged_away_is_one_of_the_paper_it_went_into(
    read: Folder,
) -> None:
    complete(read)
    done = read.run("merge", "k2", "k1")
    assert commands_in(done.out) == [["check-notes", str(read.dir)]]
    out = read.run("check-notes", code=1).out
    assert "paper k2 has 2 notes: " in out
    read.note("k2").unlink()
    _ = read.run("check-notes")
    assert {p: n["pass"] for p, n in read.papers().items()} == {"k2": 2}


def test_a_brief_has_the_notes_of_papers_merged_away(noted: Folder) -> None:
    _ = noted.judge("k2 - A")
    _ = noted.run("merge", "k2", "k1")
    assert f"\n- thread A: {noted.note('k1').name}, " in noted.run("brief", "A").out


# -- set -----------------------------------------------------------------------------
def test_set_changes_only_the_frontmatter(noted: Folder) -> None:
    note = noted.note("k1")
    before, body = note.read_text(encoding="utf-8").split("\n---\n", 1)
    fields = ("guarantee=lossy", "thread=A", "pass=2")
    _ = noted.edit(note.stem.removeprefix("@"), *fields)
    head, after = note.read_text(encoding="utf-8").split("\n---\n", 1)
    expected = (
        before.replace("guarantee:   # one of: lossless | lossy", "guarantee: lossy")
        .replace("thread: ", "thread: A")
        .replace("pass: 1", "pass: 2")
    )
    assert head == expected
    assert after == body


def test_set_knows_the_fields_a_note_has_and_those_it_may_lack(noted: Folder) -> None:
    note = noted.note("k1")
    # An old note has no line for `short`, and someone gave this one a field of theirs.
    rewrite(note, ("short: ", "mine: a\nshirt: "))
    _ = noted.edit(note.stem, "short=MoE", "mine=b")
    text = note.read_text(encoding="utf-8")
    assert "\nshort: MoE\n---\n" in text
    assert "\nmine: b\n" in text


def test_set_reads_many_lines(noted: Folder) -> None:
    one, two = noted.note("k1"), noted.note("k2")
    lines = (
        f"# comment\n{one.stem} guarantee=lossy short='Fast MoE'\n"
        f"{two.stem} short=C#x guarantee=lossless  #don't stop\n{one.stem} thread=A\n"
    )
    done = noted.run("note-set", stdin=lines)
    keys = [note.stem.removeprefix("@") for note in (one, two)]
    assert commands_in(done.out) == [["check-notes", str(noted.dir), *keys]]
    assert "set 5 field(s) in 2 note(s)" in done.out
    assert "\nshort: Fast MoE\n" in one.read_text(encoding="utf-8")
    assert "\nshort: C#x\n" in two.read_text(encoding="utf-8")
    assert "\nguarantee: lossless\n" in two.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        ([], "no field=value given"),
        (["guarantee"], "want field=value, got 'guarantee'"),
        (["#1=x"], "bad field name '#1'"),
        (["pass=2", "#", "thread=A"], "want field=value, got '#'"),
        (["two words=x"], "bad field name 'two words'"),
        (["short=Fast # MoE"], "short: value must be without ' #'"),
        (["short=#1"], "short: value must be without ' #'"),
        (["short=Fast\nMoE"], "line 1: No closing quotation"),
        (["guarantee="], "guarantee=(blank) not in ['lossless', 'lossy']"),
        (["grade=6"], "grade=6 not in"),
        (["counter=yes"], "counter=yes not in ['true', 'false']"),
        (["short=MoE", "colour=red"], "no field 'colour': a note has grade, pass"),
    ],
)
def test_set_refuses_what_would_spoil_a_note(
    noted: Folder, edit: list[str], problem: str
) -> None:
    before = noted.files()
    done = noted.edit(noted.note("k1").stem, *edit, code=1)
    assert problem in done.err
    assert "no note changed" in done.err
    assert noted.files() == before


@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("pass", ["0", "1", "2", "3"]),
        ("grade", ["1", "2", "3", "4", "5"]),
    ],
)
def test_set_takes_every_value_triage_knows(
    noted: Folder, field: str, values: list[str]
) -> None:
    note = noted.note("k1")
    lines = "".join(f"{note.stem} {field}={value}\n" for value in values)
    _ = noted.run("note-set", stdin=lines)
    assert f"\n{field}: {values[-1]}\n" in note.read_text(encoding="utf-8")


@pytest.mark.parametrize("text", ["# No frontmatter\n", "---\nNo end of it\n"])
def test_set_needs_a_frontmatter_to_edit(folder: Folder, text: str) -> None:
    note = folder.dir / "notes" / "@mine2025.md"
    _ = note.write_text(text, encoding="utf-8")
    done = folder.edit("mine2025", "pass=2", code=1)
    assert "has no frontmatter" in done.err
    assert note.read_text(encoding="utf-8") == text


def test_set_writes_nothing_when_a_line_is_wrong(noted: Folder) -> None:
    before = noted.files()
    one, two = noted.note("k1").stem, noted.note("k2").name
    lines = (
        f"{one} guarantee=lossy thread=A\n"
        f"{two} guarantee=lossyish thread=Z pass=7\n"
        "nosuchkey2026 pass=2\n"
        f"{one} short='unbalanced\n"
    )
    done = noted.run("note-set", stdin=lines, code=1)
    for problem in (
        "guarantee=lossyish not in",
        "thread=Z not in",
        "pass=7 not in",
        "no note @nosuchkey2026.md",
        "line 4: No closing quotation",
    ):
        assert problem in done.err
    assert noted.files() == before


# -- the brief for a reader ----------------------------------------------------------
@pytest.fixture
def assigned(folder: Folder) -> Folder:
    """Three papers on two threads, each with a note."""
    rule = "guarantee=lossless,lossy:Lossless iff the output distribution is exact."
    aims = ("--scope", "LLMs only", "--target", "Qwen3.5-35B-A3B")
    _ = folder.run("init", *aims, "--criterion", "Has code", "--facet", rule)
    folder.enter(EXPERTS, ROUTING, grade=4, thread="A")
    folder.enter(record("k3", "Third keep paper"), grade=4, thread="B")
    _ = folder.run("note")
    return folder


def test_a_brief_tells_a_reader_all_they_need(assigned: Folder) -> None:
    done = assigned.run("brief", "A", "--focus", "batch sizes")
    out = done.out
    assert out.startswith("You are a deep-reader")
    assert "{{" not in out
    aims = "Question: Q?\nScope: LLMs only\nTarget: Qwen3.5-35B-A3B\n"
    assert f"This is what it is for:\n{aims}" in out
    assert "\nCriterion: Has code\n" in out
    assert "\nbatch sizes\n" in out
    mine = sorted(assigned.note(pid).name for pid in ("k1", "k2"))
    assert ", ".join(mine) in out
    assert assigned.note("k3").name not in out
    assert f"\n- thread A: {', '.join(mine)}\n" in out
    assert "belongs\n   there, of A (Alpha), B (Beta); " in out
    keys = " ".join(name[1:].removesuffix(".md") for name in mine)
    assert f" check-notes {assigned.dir} {keys}`" in out
    rule = "Lossless iff the output distribution is exact."
    assert f"- `guarantee`: lossless | lossy. {rule}" in out


def test_one_reader_takes_small_threads_together(folder: Folder) -> None:
    _ = folder.run("init", "--thread", "C:Gamma", "--thread", "D:Delta")
    for thread, n in (("A", 4), ("B", 6), ("C", 11), ("D", 1)):
        papers = (record(f"{thread}{i}", f"{thread} paper {i}") for i in range(n))
        folder.enter(*papers, grade=4, thread=thread)
    out = folder.run("note").out
    place = str(folder.dir)
    assert commands_in(out) == [
        ["brief", place, "A", "B"],
        ["brief", place, "C"],
        ["brief", place, "D"],
    ]
    assert "a prompt for one reader of 10 note(s)" in out
    brief = folder.run("brief", "A", "B").out
    mine = [*(f"A{i}" for i in range(4)), *(f"B{i}" for i in range(6))]
    assert all(f"{folder.note(pid).stem}.md" in brief for pid in mine)
    assert re.search(r"^- thread A: @.*\n- thread B: @", brief, re.MULTILINE)


def test_a_reader_is_asked_for_references_that_nobody_has_seen(
    assigned: Folder,
) -> None:
    asked = "has not seen the reference list of"
    before = assigned.run("brief", "A").out
    assert asked not in before
    assert not before.endswith("\n\n")
    assigned.enter(EXPERTS, traced_back=True, reference_list="none")
    key = assigned.note("k1").stem
    assert f"{asked} {key}. End with" in assigned.run("brief", "A").out


def test_the_checker_of_the_summary_knows_what_it_rests_on(folder: Folder) -> None:
    assert "SUMMARY.md to check yet" in folder.run("brief", "--check", code=1).err
    _ = (folder.dir / "SUMMARY.md").write_text("# S\n", encoding="utf-8")
    out = folder.run("brief", "--check", "--focus", "Only the first table.").out
    assert out.startswith("You check a literature survey")
    here = folder.dir.resolve()
    assert f"`{here / 'SUMMARY.md'}`" in out
    assert f"`{here / 'notes'}`, `{here / 'web-sources.md'}`" in out
    assert "\n\nOnly the first table.\n\n" in out


def test_a_brief_names_the_folder_in_full(runner: Runner) -> None:
    here = Folder(Path(), runner)  # a reader works in another folder
    _ = here.run("init", "--thread", "A:Alpha")
    here.enter(EXPERTS, grade=4, thread="A")
    _ = here.run("note")
    out = here.run("brief", "A").out
    program = shlex.join([sys.executable, str(SURVEY_PY)])
    assert f"`{program} check-notes {Path.cwd()} lovelace2025keep`" in out
    assert f"`{program} repos <url>`" in out
    assert str(Path.cwd() / "notes") in out


def test_a_brief_leaves_out_what_was_read_and_an_empty_focus(assigned: Folder) -> None:
    _ = assigned.edit(assigned.note("k1").stem, "pass=2")
    out = assigned.run("brief", "A").out
    assert assigned.note("k1").name not in out
    assert assigned.note("k2").name in out
    assert "Criterion: Has code\n\nYour papers" in out


def test_a_brief_goes_by_the_thread_of_a_note_and_then_of_the_paper(
    noted: Folder,
) -> None:
    _ = noted.judge("k1 - A")
    _ = noted.judge("k2 - A")
    _ = noted.edit(noted.note("k2").stem, "thread=B")
    noted.set_meta(question="", facets={})
    out = noted.run("brief", "A").out
    assert noted.note("k1").name in out
    assert noted.note("k2").name not in out
    assert "what it is for:\n(no question set)\n" in out
    assert "   (none)" in out


def test_the_reader_of_the_web_knows_its_file_and_the_notes(folder: Folder) -> None:
    out = folder.run("brief", "--web", "--focus", "Which releases?").out
    here = folder.dir.resolve()
    assert "Question: Q?" in out
    assert "\n\nThreads, the sub-topics to cover: A (Alpha), B (Beta)\n\n" in out
    assert "\n\nWhich releases?\n\n" in out
    assert f"`{here / 'web-sources.md'}`" in out
    assert f"`{here / 'notes'}`" in out
    folder.set_meta(threads={})
    assert "Question: Q?\n\nRead the docs" in folder.run("brief", "--web").out


def test_there_is_no_brief_without_something_to_read(assigned: Folder) -> None:
    done = assigned.run("brief", "Z", code=1)
    assert "no thread 'Z'" in done.err
    define = ["init", str(assigned.dir), "--thread", "Z:NAME"]
    assert commands_in(done.err) == [define]
    _ = assigned.edit(assigned.note("k3").stem, "pass=2")
    done = assigned.run("brief", "B", code=1)
    assert "no note on thread B is left to fill in" in done.err


# -- find ----------------------------------------------------------------------------
def test_a_note_is_found_by_short_name_or_title(folder: Folder) -> None:
    folder.enter(
        record("k1", "VIA-SD: Verification via Intra-Model Routing"),
        record("k2", "Beyond Expert Rankings: contrast calibration"),
        grade=4,
    )
    _ = folder.run("note")
    key = folder.note("k2").stem.removeprefix("@")
    _ = folder.edit(key, "short=NatScale")
    done = folder.run("note-find", "via-sd", "NatScale")
    assert "via-sd:\n  lovelace2025sd " in done.out
    assert f"NatScale:\n  {key} " in done.out
    assert f"{key}:\n  {key} " in folder.run("note-find", key).out
    done = folder.run("note-find", "via-sd", "nothing-like-this", code=1)
    assert "nothing-like-this: no match" in done.out


def test_the_likeliest_notes_are_found_first_and_not_all(folder: Folder) -> None:
    titles = [
        "On sharing experts",
        "Experts at rest",
        *(f"More experts {n}" for n in "123"),
    ]
    titles += [f"Many experts {n}" for n in "12345"]
    folder.enter(*(record(f"k{n}", t) for n, t in enumerate(titles)), grade=4)
    _ = folder.run("note")
    _ = folder.edit(folder.note("k0").stem, "short=Experts", "thread=A")
    lines = folder.run("note-find", "experts").out.splitlines()
    assert "thread=A   pass=1  On sharing experts" in lines[1]
    assert "thread=-   pass=1  Experts at rest" in lines[2]
    assert len(lines) == 1 + 8 + 1
    assert lines[-1] == "  … 2 more; narrow the text"
