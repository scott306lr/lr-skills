from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.support import Folder, record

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


@pytest.fixture
def noted(folder: Folder) -> Folder:
    """Two keeps with an empty note each."""
    folder.enter(EXPERTS, ROUTING, decision="keep")
    _ = folder.run("notes")
    return folder


@pytest.fixture
def read(noted: Folder) -> Folder:
    """The same, and the first note is filled in but for its main result."""
    note = noted.note("k1")
    _ = noted.notes("set", note.stem, "pass=2", "thread=A", "guarantee=lossy")
    rewrite(note, ("- **Setting** (models): \n", "- **Setting** (models): Qwen3-30B\n"))
    return noted


# -- scaffolding ---------------------------------------------------------------------
def test_a_note_asks_what_the_survey_asks(noted: Folder) -> None:
    text = noted.note("k1").read_text(encoding="utf-8")
    assert "## Survey fields\n- **Setting** (models): \n- **Main result**: \n" in text
    assert "guarantee:   # one of: lossless | lossy\n" in text
    assert "\nthread: \n" in text
    assert "https://arxiv.org/abs/2402.00002" in text


def test_a_note_starts_with_what_the_survey_knows(folder: Folder) -> None:
    folder.enter(
        {
            **record("k1", 'On "Fast" Experts', arxiv="2402.00002"),
            "externalIds": {"ArXiv": "2402.00002", "DOI": "10.1/x"},
            "url": "https://s2/k1",
            "venue": "ICML",
        },
        decision="keep",
        relevance=4,
        thread="A",
    )
    done = folder.run("notes")
    assert "1 note(s) created, 0 skipped" in done.out
    path = folder.dir / "notes" / "@lovelace2025fast.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("""---
type: paper note
title: "On 'Fast' Experts"
authors: Ada Lovelace, Alan Turing
venue: "ICML"
date: 2025
decision: keep
relevance: 4
pass: 1
s2id: k1
citations: 10
thread: A
short:   # 1-3 word label for the atlas; blank = derived from the title
counter: false   # true for counter-evidence (a negative result, a critique)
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
    _ = folder.run("notes", "--id", "p1")
    text = (folder.dir / "notes" / "@anonnd.md").read_text(encoding="utf-8")
    assert 'authors: ?\nvenue: "Preprint"\ndate: \ndecision: maybe\n' in text
    assert "\nrelevance: \npass: 0\n" in text
    assert "(no external links)" in text
    assert "(none fetched)" in text
    asked = """## Survey fields
- **Setting** (models, hardware, batch size / scale): \n\
- **Mechanism** (one line): \n\
- **Main result** (numbers from the body or tables, with baseline): \n\
- **Benchmarks** (exactly which datasets / metrics): \n\
- **Code** (repo URL, or none): \n\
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
    folder.enter(
        {**record("k1", title), "authors": [{"name": author}]}, decision="keep"
    )
    _ = folder.run("notes")
    # Notes and atlas.json refer to a note by this name, so it can never change.
    assert folder.note("k1").stem == f"@{key}"


def test_a_folder_without_notes_yet_gets_them(folder: Folder) -> None:
    (folder.dir / "notes").rmdir()  # git does not keep an empty folder
    folder.enter(EXPERTS, decision="keep")
    _ = folder.run("notes")
    assert folder.note("k1").is_file()


def test_papers_with_the_same_name_get_a_letter(folder: Folder) -> None:
    folder.enter(*(record(p, f"Experts {p}") for p in ("k1", "k2", "k3")))
    _ = folder.store("set-many", stdin="k1 3 maybe\nk2 3 maybe\nk3 3 maybe\n")
    assert "0 note(s) created" in folder.run("notes").out
    _ = folder.run("notes", "--decision", "maybe")
    names = {path.stem for path in (folder.dir / "notes").glob("@*.md")}
    key = "@lovelace2025experts"
    assert names == {key, f"{key}b", f"{key}c"}
    assert (
        "0 note(s) created, 3 skipped" in folder.run("notes", "--decision", "maybe").out
    )


def test_a_paper_whose_name_another_has_gets_a_letter_too(folder: Folder) -> None:
    folder.enter(record("k1", "Experts k1"), record("k2", "Experts k2"))
    _ = folder.run("notes", "--id", "k1")
    _ = folder.run("notes", "--id", "k2")
    assert folder.note("k1").stem == "@lovelace2025experts"
    assert folder.note("k2").stem == "@lovelace2025expertsb"
    done = folder.run("notes", "--id", "k2")
    assert "0 note(s) created, 1 skipped (already existed)" in done.out


def test_more_papers_than_letters_can_have_one_name(folder: Folder) -> None:
    folder.enter(*(record(f"p{n}", f"Experts {n}") for n in range(28)), decision="keep")
    assert "28 note(s) created" in folder.run("notes").out
    names = {path.stem for path in (folder.dir / "notes").glob("@*.md")}
    assert {"@lovelace2025expertsz", "@lovelace2025experts3"} < names


def test_a_note_that_names_no_paper_is_taken_for_the_one_it_is_called_after(
    noted: Folder,
) -> None:
    rewrite(noted.note("k1"), ("s2id: k1", "s2id:"))
    assert "0 note(s) created, 2 skipped" in noted.run("notes").out
    # It is the note of one paper only.
    noted.enter(record("k3", "Keep another paper"), decision="keep")
    assert "1 note(s) created, 2 skipped" in noted.run("notes").out
    assert noted.note("k3").stem == "@lovelace2025keepb"


def test_a_paper_named_twice_gets_one_note(folder: Folder) -> None:
    folder.enter(EXPERTS, ROUTING)
    _ = folder.store("merge", "k1", "k2")
    done = folder.run("notes", "--id", "k1", "--id", "k1", "--id", "k2")
    assert "1 note(s) created, 2 skipped" in done.out
    assert len(list((folder.dir / "notes").glob("@*.md"))) == 1


def test_a_paper_has_its_note_under_whatever_name(noted: Folder) -> None:
    _ = noted.note("k1").rename(noted.dir / "notes" / "@mine.md")
    assert "0 note(s) created, 2 skipped" in noted.run("notes").out
    _ = noted.store("merge", "k2", "k1")
    noted.enter(record("k3", "Routing", arxiv="2402.00002"), decision="keep")
    _ = noted.store("merge", "k3", "k2")
    assert "0 note(s) created, 1 skipped" in noted.run("notes").out


def test_a_survey_without_papers_has_no_notes(folder: Folder) -> None:
    done = folder.run("notes", code=1)
    assert "has no papers" in done.err


def test_a_note_says_how_to_choose_a_facet(folder: Folder) -> None:
    rule = "Lossless means the output\n distribution is unchanged."
    _ = folder.store("init", "--facet-rule", f"guarantee={rule}")
    folder.enter(EXPERTS, decision="keep")
    _ = folder.run("notes")
    hint = (
        "one of: lossless | lossy. Lossless means the output distribution is unchanged."
    )
    text = folder.note("k1").read_text(encoding="utf-8")
    assert f"guarantee:   # {hint}\n" in text
    done = folder.store("init", "--facet-rule", "nope=x", code=1)
    assert "no facet 'nope'" in done.err


def test_a_title_may_hold_the_signs_that_mean_something_in_a_note(
    folder: Folder,
) -> None:
    folder.enter(record("k1", "Ranked # 1 --- in Everything"), decision="keep")
    _ = folder.run("notes")
    assert "pass=1  Ranked # 1 --- in Everything" in folder.notes("find", "ranked").out


def test_a_written_note_is_left_alone(read: Folder) -> None:
    before = read.files()
    _ = read.run("notes")
    assert read.files() == before


def test_notes_can_be_asked_for_by_the_start_of_an_id_all_or_none(
    folder: Folder,
) -> None:
    folder.enter(
        record("k1aaaa", "Keep paper about speculative experts"),
        record("k2bbbb", "Second keep paper about other things"),
        record("k3cccc", "Third keep paper nobody asked for"),
        decision="keep",
    )
    notes = folder.dir / "notes"
    done = folder.run("notes", "--id", "k1", "--id", "zz", code=1)
    assert "not in graph: zz" in done.err
    done = folder.run("notes", "--id", "k", code=1)
    assert "ambiguous prefix 'k'" in done.err
    assert list(notes.glob("@*.md")) == []
    _ = folder.run("notes", "--id", "k1", "--id", "k2")
    assert len(list(notes.glob("@*.md"))) == 2


# -- check ---------------------------------------------------------------------------
def test_check_wants_every_field_of_a_deep_read_answered(read: Folder) -> None:
    done = read.run("notes", "--check", code=1)
    assert "'Main result' is empty" in done.out
    assert "'Setting' is empty" not in done.out
    rewrite(read.note("k1"), ("- **Main result**: \n", "- **Main result**: 2x\n"))
    _ = read.run("notes", "--check")


def test_check_wants_facets_to_have_a_value_of_the_survey(read: Folder) -> None:
    rewrite(read.note("k1"), ("guarantee: lossy", "guarantee: lossyish"))
    assert "guarantee=lossyish not in" in read.run("notes", "--check", code=1).out


def test_check_finds_answers_in_the_ways_readers_write_them(read: Folder) -> None:
    rewrite(
        read.note("k1"),
        ("guarantee: lossy", "guarantee: 'lossy'  # by its own proof"),
        ("- **Main result**: \n", "- **Main result (speed)?**\n  1.3x, and\n  2x\n"),
    )
    done = read.run("notes", "--check")
    assert "ok: 1 note(s) at pass >= 2 are complete; 1 paper(s) updated" in done.out


def test_check_finds_answers_wherever_they_were_written(read: Folder) -> None:
    rewrite(
        read.note("k1"),
        ("- **Main result**: \n", "- **MAIN RESULT**: 2x\n"),
        ("- **Setting** (models): Qwen3-30B\n", ""),
        (
            "## Interrogation — the critical lens\n",
            "## Interrogation — the critical lens\n- **Setting**: Qwen3-30B\n",
        ),
    )
    _ = read.run("notes", "--check")


def test_check_takes_no_hint_for_an_answer(noted: Folder) -> None:
    note = noted.note("k1")
    _ = noted.notes("set", note.stem, "pass=2", "thread=A", "guarantee=lossy")
    rewrite(note, ("- **Setting** (models): \n", "- **Setting** (models):\n"))
    out = noted.run("notes", "--check", code=1).out
    assert "'Setting' is empty" in out
    assert "'Main result' is empty" in out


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
    _ = folder.store("init", "--field", f"Setting:{hint}")
    folder.enter(EXPERTS, decision="keep")
    _ = folder.run("notes")
    _ = folder.notes("set", folder.note("k1").stem, "pass=2", "thread=A")
    assert "'Setting' is empty" in folder.run("notes", "--check", code=1).out


def test_check_knows_the_hint_a_field_had_before(noted: Folder) -> None:
    note = noted.note("k1")
    _ = noted.notes("set", note.stem, "pass=2")
    rewrite(note, ("**Setting** (models): ", "**Setting** (models (GPU: type)): "))
    assert "'Setting' is empty" in noted.run("notes", "--check", code=1).out
    rewrite(note, ("(GPU: type)): ", "(GPU: type)): 7B"))
    assert "'Setting' is empty" not in noted.run("notes", "--check", code=1).out


def test_check_wants_a_pass_and_a_thread_that_are_one_of_every_note(
    noted: Folder,
) -> None:
    rewrite(noted.note("k2"), ("pass: 1", "pass: two"), ("thread: ", "thread: Z"))
    out = noted.run("notes", "--check", code=1).out
    assert "pass=two not in ['0', '1', '2', '3']" in out
    assert "thread=Z not in ['A', 'B']" in out
    assert "2 problem(s)" in out


def test_check_wants_a_thread_of_the_survey(read: Folder) -> None:
    rewrite(read.note("k1"), ("thread: A", "thread: Z"))
    assert "thread=Z not in ['A', 'B']" in read.run("notes", "--check", code=1).out
    rewrite(read.note("k1"), ("thread: Z", "thread: "))
    done = read.run("notes", "--check", code=1)
    assert "thread=(blank) not in ['A', 'B']" in done.out
    read.set_meta(threads={})
    assert "thread=" not in read.run("notes", "--check", code=1).out


def test_check_finds_two_notes_about_one_arxiv_paper(noted: Folder) -> None:
    twin = noted.note("k1").with_name("@zz2024twin.md")
    _ = twin.write_text(noted.note("k1").read_text(encoding="utf-8"), encoding="utf-8")
    done = noted.run("notes", "--check", code=1)
    assert "arXiv 2402.00002 has 2 notes: @lovelace2025keep, @zz2024twin" in done.out
    assert "papers" not in done.out


def test_check_says_when_two_notes_are_on_two_papers_of_one_work(
    folder: Folder,
) -> None:
    folder.enter(EXPERTS, {**ROUTING, "externalIds": EXPERTS["externalIds"]})
    _ = folder.run("notes", "--id", "k1", "--id", "k2")
    done = folder.run("notes", "--check", code=1)
    assert "has 2 notes: " in done.out
    assert "the survey has it as 2 papers" in done.out
    assert f"`store.py dupes {folder.dir} --merge` folds them" in done.out
    _ = folder.store("dupes", "--merge")
    assert "the survey has it" not in folder.run("notes", "--check", code=1).out


def complete(folder: Folder) -> None:
    """Answer the last field of the first note."""
    rewrite(folder.note("k1"), ("- **Main result**: \n", "- **Main result**: 2x\n"))


def test_check_records_what_was_read(read: Folder) -> None:
    before = read.papers()
    done = read.run("notes", "--check", code=1)
    assert "1 problem(s), so nothing recorded" in done.out
    assert read.papers() == before
    complete(read)
    done = read.run("notes", "--check")
    assert "1 paper(s) updated from their notes" in done.out
    papers = read.papers()
    assert [(papers[p]["pass"], papers[p]["thread"]) for p in ("k1", "k2")] == [
        (2, "A"),
        (1, None),
    ]


def test_a_note_that_takes_its_pass_back_does_so_in_the_survey(read: Folder) -> None:
    complete(read)
    _ = read.run("notes", "--check")
    _ = read.notes("set", read.note("k1").stem, "pass=1")
    _ = read.run("notes", "--check")
    assert read.papers()["k1"]["pass"] == 1


def test_check_moves_a_paper_to_the_thread_of_its_note_and_no_more(
    folder: Folder,
) -> None:
    folder.enter(EXPERTS, decision="keep", thread="B")
    _ = folder.run("notes")
    _ = folder.notes("set", folder.note("k1").stem, "thread=A", "decision=discard")
    _ = folder.run("notes", "--check")
    paper = folder.papers()["k1"]
    assert (paper["thread"], paper["decision"]) == ("A", "keep")


@pytest.mark.parametrize("unread", ["pass:", "pass: 0"])
def test_check_leaves_what_a_note_does_not_say(folder: Folder, unread: str) -> None:
    folder.enter(ROUTING, decision="keep", thread="B", **{"pass": 2})
    _ = folder.run("notes")
    rewrite(folder.note("k2"), ("pass: 2", unread), ("thread: B", "thread:"))
    stray = folder.dir / "notes" / "@stray2025note.md"
    _ = stray.write_text("---\ns2id: gone\npass: 1\nthread: A\n---\n")
    before = folder.papers()
    assert "0 paper(s) updated" in folder.run("notes", "--check").out
    assert folder.papers() == before


def test_the_note_of_a_paper_merged_away_is_one_of_the_paper_it_went_into(
    read: Folder,
) -> None:
    complete(read)
    _ = read.store("merge", "k2", "k1")
    out = read.run("notes", "--check", code=1).out
    assert "paper k2 has 2 notes: " in out
    read.note("k2").unlink()
    _ = read.run("notes", "--check")
    assert {p: n["pass"] for p, n in read.papers().items()} == {"k2": 2}


def test_a_brief_has_the_notes_of_papers_merged_away(noted: Folder) -> None:
    _ = noted.store("set", "k2", "--thread", "A")
    _ = noted.store("merge", "k2", "k1")
    assert f"{noted.note('k1').name}, " in noted.notes("brief", "--thread", "A").out


# -- set -----------------------------------------------------------------------------
def test_set_changes_only_the_frontmatter(noted: Folder) -> None:
    note = noted.note("k1")
    before, body = note.read_text(encoding="utf-8").split("\n---\n", 1)
    fields = ("guarantee=lossy", "thread=A", "pass=2", "extra_note=see appendix B")
    _ = noted.notes("set", note.stem.removeprefix("@"), *fields)
    head, after = note.read_text(encoding="utf-8").split("\n---\n", 1)
    expected = (
        before.replace("guarantee:   # one of: lossless | lossy", "guarantee: lossy")
        .replace("thread: ", "thread: A")
        .replace("pass: 1", "pass: 2")
    )
    assert head == f"{expected}\nextra_note: see appendix B"
    assert after == body


def test_set_reads_many_lines(noted: Folder) -> None:
    one, two = noted.note("k1"), noted.note("k2")
    lines = (
        f"# comment\n{one.stem} guarantee=lossy short='Fast MoE'\n"
        f"{two.stem} guarantee=lossless\n"
    )
    done = noted.notes("set", stdin=lines)
    assert "set 3 field(s) in 2 note(s)" in done.out
    assert "\nshort: Fast MoE\n" in one.read_text(encoding="utf-8")
    assert "\nguarantee: lossless\n" in two.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        ([], "no field=value given"),
        (["guarantee"], "want field=value, got 'guarantee'"),
        (["two words=x"], "bad field name 'two words'"),
        (["short=Fast # MoE"], "short: value must be one line without ' #'"),
        (["short=#1"], "short: value must be one line without ' #'"),
        (["short=Fast\nMoE"], "short: value must be one line without ' #'"),
        (["guarantee="], "guarantee=(blank) not in ['lossless', 'lossy']"),
        (["relevance=6"], "relevance=6 not in"),
        (["decision=yes"], "decision=yes not in"),
    ],
)
def test_set_refuses_what_would_spoil_a_note(
    noted: Folder, edit: list[str], problem: str
) -> None:
    before = noted.files()
    done = noted.notes("set", noted.note("k1").stem, *edit, code=1)
    assert problem in done.err
    assert "nothing written" in done.err
    assert noted.files() == before


@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("decision", ["keep", "maybe", "discard"]),
        ("pass", ["0", "1", "2", "3"]),
        ("relevance", ["1", "2", "3", "4", "5"]),
    ],
)
def test_set_takes_every_value_triage_knows(
    noted: Folder, field: str, values: list[str]
) -> None:
    note = noted.note("k1")
    lines = "".join(f"{note.stem} {field}={value}\n" for value in values)
    _ = noted.notes("set", stdin=lines)
    assert f"\n{field}: {values[-1]}\n" in note.read_text(encoding="utf-8")


@pytest.mark.parametrize("text", ["# No frontmatter\n", "---\nNo end of it\n"])
def test_set_needs_a_frontmatter_to_edit(folder: Folder, text: str) -> None:
    note = folder.dir / "notes" / "@mine2025.md"
    _ = note.write_text(text, encoding="utf-8")
    done = folder.notes("set", "mine2025", "pass=2", code=1)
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
    done = noted.notes("set", stdin=lines, code=1)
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
    """Three keeps on two threads, each with a note."""
    rule = "guarantee=Lossless iff the output distribution is exact."
    _ = folder.store("init", "--target", "Qwen3.5-35B-A3B", "--facet-rule", rule)
    folder.enter(EXPERTS, ROUTING, decision="keep", thread="A")
    folder.enter(record("k3", "Third keep paper"), decision="keep", thread="B")
    _ = folder.run("notes")
    return folder


def test_a_brief_tells_a_reader_all_they_need(assigned: Folder) -> None:
    done = assigned.notes("brief", "--thread", "A", "--focus", "batch sizes")
    out = done.out
    assert out.startswith("You are a deep-reader")
    assert "{{" not in out
    assert "Survey question:\nQ?\nTarget: Qwen3.5-35B-A3B" in out
    assert "\nbatch sizes\n" in out
    mine = sorted(assigned.note(pid).name for pid in ("k1", "k2"))
    assert ", ".join(mine) in out
    assert assigned.note("k3").name not in out
    assert "`thread: A` (or another of\n   A, B " in out
    rule = "Lossless iff the output distribution is exact."
    assert f"- `guarantee`: lossless | lossy. {rule}" in out


def test_a_brief_names_the_folder_in_full(runner: Runner) -> None:
    here = Folder(Path(), runner)  # a reader works in another folder
    _ = here.store("init", "--thread", "A:Alpha")
    here.enter(EXPERTS, decision="keep", thread="A")
    _ = here.run("notes")
    out = here.notes("brief", "--thread", "A").out
    assert f"scripts/notes.py {Path.cwd()} --check" in out
    assert str(Path.cwd() / "notes") in out


def test_a_brief_leaves_out_what_was_read_and_an_empty_focus(assigned: Folder) -> None:
    _ = assigned.notes("set", assigned.note("k1").stem, "pass=2")
    out = assigned.notes("brief", "--thread", "A").out
    assert assigned.note("k1").name not in out
    assert assigned.note("k2").name in out
    assert "Target: Qwen3.5-35B-A3B\n\nYour papers" in out


def test_a_brief_goes_by_the_thread_of_a_note_and_then_of_the_paper(
    noted: Folder,
) -> None:
    _ = noted.store("set", "k1", "--thread", "A")
    _ = noted.store("set", "k2", "--thread", "A")
    _ = noted.notes("set", noted.note("k2").stem, "thread=B")
    noted.set_meta(question="", facets={})
    out = noted.notes("brief", "--thread", "A").out
    assert noted.note("k1").name in out
    assert noted.note("k2").name not in out
    assert "Survey question:\n(unset)\n" in out
    assert "   (none)" in out


def test_there_is_no_brief_without_something_to_read(assigned: Folder) -> None:
    done = assigned.notes("brief", "--thread", "Z", code=1)
    assert "no thread 'Z'" in done.err
    _ = assigned.notes("set", assigned.note("k3").stem, "pass=2")
    done = assigned.notes("brief", "--thread", "B", code=1)
    assert "no notes below pass 2" in done.err


# -- find ----------------------------------------------------------------------------
def test_a_note_is_found_by_short_name_or_title(folder: Folder) -> None:
    folder.enter(
        record("k1", "VIA-SD: Verification via Intra-Model Routing"),
        record("k2", "Beyond Expert Rankings: contrast calibration"),
        decision="keep",
    )
    _ = folder.run("notes")
    key = folder.note("k2").stem.removeprefix("@")
    _ = folder.notes("set", key, "short=NatScale")
    done = folder.notes("find", "via-sd", "NatScale")
    assert "via-sd:\n  lovelace2025sd " in done.out
    assert f"NatScale:\n  {key} " in done.out
    assert f"{key}:\n  {key} " in folder.notes("find", key).out
    done = folder.notes("find", "via-sd", "nothing-like-this", code=1)
    assert "nothing-like-this: no match" in done.out


def test_the_likeliest_notes_are_found_first_and_not_all(folder: Folder) -> None:
    titles = [
        "On sharing experts",
        "Experts at rest",
        *(f"More experts {n}" for n in "123"),
    ]
    titles += [f"Many experts {n}" for n in "12345"]
    folder.enter(*(record(f"k{n}", t) for n, t in enumerate(titles)), decision="keep")
    _ = folder.run("notes")
    _ = folder.notes("set", folder.note("k0").stem, "short=Experts", "thread=A")
    lines = folder.notes("find", "experts").out.splitlines()
    assert "thread=A   pass=1  On sharing experts" in lines[1]
    assert "thread=-   pass=1  Experts at rest" in lines[2]
    assert len(lines) == 1 + 8 + 1
    assert lines[-1] == "  … 2 more; narrow the text"
