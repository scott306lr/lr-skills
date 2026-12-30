"""The wide search: the most cited and the newest papers with the key terms."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs

import pytest

from tests.support import Folder, Outside, commands_in, record, refusal

if TYPE_CHECKING:
    from tests.support import Record

DAY = 86_400
SMELLS = '("code smell" | "bad smell")'
TERMS = ("--terms", "code smell, bad smell")
TRACED = {"traced_back": True, "traced_fwd": True}


def field(count: int) -> list[Record]:
    """So many papers, each of a day of its own. The older one is cited more."""
    days = [
        f"{y}-{m:02}-{d:02}"
        for y in range(2010, 2030)
        for m in range(1, 13)
        for d in range(1, 29)
    ]
    return [
        record(f"p{n}", f"Paper {n}", date=days[n], cites=count - n)
        for n in range(count)
    ]


def asked_for(outside: Outside) -> list[str]:
    """The query of each request for papers with some terms."""
    bulk = (address.partition("?") for address in outside.asked)
    return [parse_qs(q)["query"][0] for path, _, q in bulk if path.endswith("/bulk")]


def test_all_papers_with_the_terms_come_in_when_they_fit(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS] = field(3)
    out = folder.run("seed", *TERMS).out
    assert "key terms: 3 paper(s) have them on 2027-01-15, and all came in\n" in out
    assert "seeded: +3 new papers" in out
    assert set(folder.listed("frontier")) == {"p0", "p1", "p2"}
    assert asked_for(outside) == [SMELLS]


def test_of_too_many_the_most_cited_and_the_newest_come_in(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS] = field(2500)
    out = folder.run("seed", *TERMS).out
    # Of 28 days in a month the 1000 newest take 35 months and 20 days.
    assert (
        "key terms: 2500 paper(s) have them on 2027-01-15, of which the 1000 most "
        "cited came in, and the 1000 newest, which go back to 2014-06\n"
    ) in out
    held = {int(pid[1:]) for pid in folder.papers()}
    assert held == {*range(1000), *range(1500, 2500)}
    assert len(asked_for(outside)) == 2


@pytest.mark.parametrize(
    ("count", "total", "told"),
    [(3, 1003, "and all came in"), (1001, 990, "of which the 1000 most cited came in")],
)
def test_whether_all_came_in_does_not_go_by_the_total(
    folder: Folder, outside: Outside, count: int, total: int, told: str
) -> None:
    outside.holding[SMELLS], outside.totals[SMELLS] = field(count), total
    held = f"{total} paper(s) have them on 2027-01-15, {told}"
    assert held in folder.run("seed", *TERMS).out
    assert told in folder.run("status").out


NARROW = ("--narrow", "data set, corpus")
NARROWED = f'{SMELLS} + ("data set" | "corpus")'


def test_terms_that_are_too_wide_can_be_narrowed(
    folder: Folder, outside: Outside
) -> None:
    ours = [record(f"q{n}", f"Ours {n}", date="1995-01-01") for n in range(3)]
    outside.hits["smells"] = ours
    outside.holding[SMELLS] = [*field(2500), ours[0]]
    outside.holding[NARROWED] = [*ours[:2], *field(1)]
    _ = folder.run("init", "--years", "1990-")
    out = folder.run("seed", "--query", "smells", *TERMS).out
    assert "every paper on the question has to have a second thing" in out
    assert "add its names with --narrow, which is used only if it helps" in out
    out = folder.run("seed", *TERMS, *NARROW).out
    told = "it brings 2 of the 3 papers that the queries found, and the terms alone 0"
    assert f"--narrow is used: {told}\n" in out
    assert set(folder.papers()) == {"q0", "q1", "q2", "p0"}
    held = '3 papers with ("code smell" or "bad smell") and ("data set" or "corpus")'
    assert held in folder.run("status").out
    assert "&year=1990-" in outside.asked[-1]

    # Later it is made again.
    _ = folder.judge("p0 1", "q0 1", "q1 1", "q2 1")
    outside.clock += DAY
    again = commands_in(folder.run("status").out)[-1][2:]
    assert again == [*TERMS, *NARROW]
    assert "--narrow is used" in folder.run("seed", *again).out


def test_a_survey_that_was_narrowed_for_nothing_is_mended(
    folder: Folder, outside: Outside
) -> None:
    papers = field(1500)
    outside.hits["smells"] = papers[:3]
    outside.holding[SMELLS], outside.holding[NARROWED] = papers, papers[:1]
    _ = folder.run("seed", "--query", "smells", *TERMS)
    # As a version did that took a second thing without a look at what it keeps out.
    (query, wide) = folder.meta()["searches"]
    both = {"terms": [["code smell", "bad smell"], ["data set", "corpus"]]}
    told = {**cast("Record", wide["wide"]), **both}
    folder.set_meta(searches=[query, {**wide, "wide": told}])
    _ = folder.judge(*(f"p{n} 1" for n in range(1500)))
    outside.clock += DAY
    again = commands_in(folder.run("status").out)[-1][2:]
    assert again == [*TERMS, *NARROW]
    assert "--narrow is left out: it brings 1 of" in folder.run("seed", *again).out
    assert commands_in(folder.run("status").out)[-1][2:] != again
    assert 'among the 1500 papers with "code smell" or "bad smell", of' in (
        folder.run("status").out
    )


# With 2 it brings as many as the terms alone, which keep fewer papers out.
@pytest.mark.parametrize("narrowed", [0, 1, 2])
def test_to_narrow_does_nothing_where_it_does_not_help(
    folder: Folder, outside: Outside, narrowed: int
) -> None:
    papers = field(2500)
    outside.hits["smells"] = papers[:2]
    outside.holding[SMELLS], outside.holding[NARROWED] = papers, papers[:narrowed]
    out = folder.run("seed", "--query", "smells", *TERMS, *NARROW).out
    assert (
        f"--narrow is left out: it brings {narrowed} of the 2 papers that the queries "
        "found, and the terms alone 2\n"
    ) in out
    assert "with --narrow" not in out
    assert "seeded: +2000 new papers" in out
    assert 'the 2500 papers with "code smell" or "bad smell", of' in (
        folder.run("status").out
    )


def test_the_terms_alone_are_not_worse_for_having_been_tried_first(
    folder: Folder, outside: Outside
) -> None:
    papers = field(2500)
    ours = [record(f"q{n}", f"Ours {n}") for n in range(2)]
    outside.papers |= {f"10.1/p{n}": papers[n] for n in range(3)}
    outside.hits["smells"] = [*papers[:3], *ours]
    outside.holding[SMELLS], outside.holding[NARROWED] = papers, ours
    named = [flag for n in range(3) for flag in ("--id", f"10.1/p{n}")]
    _ = folder.run("seed", *named, "--query", "smells", *TERMS)
    out = folder.run("seed", *TERMS, *NARROW).out
    assert "--narrow is left out: it brings 2 of the 5 papers" in out


def test_to_narrow_does_nothing_where_no_query_shows_that_it_helps(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS], outside.holding[NARROWED] = field(2500), field(1)
    out = folder.run("seed", *TERMS, *NARROW).out
    assert "--narrow is left out, as it takes some --query to show whether" in out
    assert "seeded: +2000 new papers" in out


def test_to_narrow_does_nothing_where_all_come_in(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS] = field(3)
    out = folder.run("seed", *TERMS, *NARROW).out
    assert "--narrow is left out, as all papers with the terms alone come in\n" in out
    assert "seeded: +3 new papers" in out
    assert asked_for(outside) == [SMELLS]


@pytest.mark.parametrize(
    "terms",
    [
        "code smell,\tbad smell",
        " code  smell , bad smell, code smell,",
        '"code smell" | "bad smell"',
        '"code smell, bad smell',
        "\u201ccode smell\u201d, \u201cbad smell\u201d",
    ],
)
def test_what_stands_around_the_terms_does_no_harm(
    folder: Folder, outside: Outside, terms: str
) -> None:
    outside.holding[SMELLS] = field(1)
    assert "seeded: +1" in folder.run("seed", "--terms", terms).out


@pytest.mark.parametrize(
    "terms",
    [
        "code smell or bad smell",
        "code smell OR bad smell",
        "code smell AND data set",
        '"code smell" + "data set"',
        "(code smell | bad smell)",
        "code smell, -food",
        ",",
        "",
    ],
)
def test_what_is_a_query_and_no_name_is_refused(
    folder: Folder, outside: Outside, terms: str
) -> None:
    err = folder.run("seed", "--terms", terms, code=2).err
    assert "want the names of one thing with commas between them, such as" in err
    assert "--narrow takes the names of a second thing" in err
    assert outside.asked == []


@pytest.mark.parametrize(
    "name",
    [
        "C++",
        "A* search",
        "poly(lactic acid)",
        "draft-and-verify",
        "R and D",
        "2,4-D",
        "N,N-dimethyltryptamine",
    ],
)
def test_a_name_may_have_a_sign_in_it(
    folder: Folder, outside: Outside, name: str
) -> None:
    outside.holding[f'("{name}")'] = field(1)
    assert "seeded: +1" in folder.run("seed", "--terms", name).out


@pytest.mark.parametrize(
    "flags",
    [
        ("--terms", "code smell", "--terms", "bad smell"),
        ("--terms", "code smell", "--narrow", "data", "--narrow", "Java"),
        ("--narrow", "data"),
    ],
)
def test_there_is_one_wide_search_at_most(
    folder: Folder, outside: Outside, flags: tuple[str, ...]
) -> None:
    err = folder.run("seed", *flags, code=2).err
    assert "give one --terms, with all the names of one thing and commas" in err
    assert outside.asked == []


def test_what_the_queries_found_shows_whether_the_terms_fit(
    folder: Folder, outside: Outside
) -> None:
    papers = field(2500)
    outside.holding[SMELLS] = papers
    outside.hits["smells"] = [*papers[:3], record("x1", "Without the terms")]
    out = folder.run("seed", "--query", "smells", *TERMS).out
    assert "  3 of the 4 papers that the queries found are among these\n" in out
    assert "the terms are too wide: leave out the name that most have" in out
    # So they do when the terms were mended.
    outside.holding['("code smell")'] = papers[:2]
    out = folder.run("seed", "--terms", "code smell").out
    assert "  2 of the 4 papers that the queries found are among these\n" in out
    assert "too wide" not in out


def test_what_the_queries_found_in_other_years_shows_nothing(
    folder: Folder, outside: Outside
) -> None:
    old = [record(f"old{n}", f"Before {n}", date="1999-01-01") for n in range(5)]
    outside.holding[SMELLS] = field(2)
    outside.hits["smells"] = [*old, *field(2), record("x1", "Without the terms")]
    _ = folder.run("seed", "--query", "smells")
    _ = folder.run("init", "--years", "2010-")
    out = folder.run("seed", *TERMS).out
    assert "  2 of the 3 papers that the queries found are among these\n" in out


def test_what_a_query_found_counts_whatever_brought_it_first(
    folder: Folder, outside: Outside
) -> None:
    papers = field(1500)
    outside.holding[SMELLS] = papers
    outside.papers["10.1/p0"] = papers[0]
    outside.hits["smells"] = [papers[0], papers[1]]
    _ = folder.run("seed", "--id", "10.1/p0", "--query", "smells")
    told = "  2 of the 2 papers that the queries found are among these\n"
    assert told in folder.run("seed", *TERMS).out
    assert told in folder.run("seed", *TERMS).out
    # A merge keeps it, whichever record the query returned.
    _ = folder.run("merge", "p2", "p0")
    assert told in folder.run("seed", *TERMS).out


def test_the_name_that_brings_too_much_stands_out(
    folder: Folder, outside: Outside
) -> None:
    # S2 goes by the stems of words.
    law = {"title": "Drafting law", "abstract": None}
    drafts = [{**paper, **law, "citationCount": 1} for paper in field(1001)]
    ours = [record(f"o{n}", f"Speculative-decoding {n}", cites=11) for n in range(3)]
    query = '("speculative decoding" | "drafter" | "drafters")'
    outside.holding[query] = [*ours, *drafts]
    out = folder.run("seed", "--terms", "speculative decoding, drafter, drafters").out
    shown = 'how many of these show each name: "drafter" 1001, "speculative decoding" 3'
    assert f"  {shown}\n" in out


def test_other_terms_take_back_what_nobody_needed(
    folder: Folder, outside: Outside
) -> None:
    other = [record(f"x{n}", f"Off topic {n}") for n in range(7)]
    outside.holding['("drafter")'] = [*other, *field(2)]
    outside.papers["10.1/x1"] = other[1]
    outside.hits["speculation"] = [other[2]]
    outside.citations["p0"] = [other[4]]
    asked_for_by_title = ("--title", "Off topic 5")
    _ = folder.run("seed", "--terms", "drafter")
    # A slip finds nothing, and costs nothing.
    assert "are out" not in folder.run("seed", "--terms", "darfter").out
    assert len(folder.papers()) == 9
    _ = folder.run("seed", "--query", "speculation", "--id", "10.1/x1")
    _ = folder.run("seed", *asked_for_by_title)
    _ = folder.judge("x3 1", "p0 4", "x0 - A")
    _ = folder.run("trace")
    # The same terms later may leave papers out that wait to be judged.
    outside.clock += DAY
    outside.holding['("drafter")'] = [*other[:6], *field(2)]
    assert "are out" not in folder.run("seed", "--terms", "drafter").out
    outside.holding[SMELLS] = field(1)
    out = folder.run("seed", *TERMS).out
    assert "  2 papers that only other terms had brought are out\n" in out
    assert set(folder.papers()) == {"p0", *(f"x{n}" for n in range(6))}


def test_what_the_terms_share_with_those_before_is_theirs(
    folder: Folder, outside: Outside
) -> None:
    outside.holding['("drafter")'] = outside.holding[SMELLS] = field(3)
    _ = folder.run("seed", "--terms", "drafter")
    _ = folder.run("seed", *TERMS)
    outside.clock += DAY
    outside.holding[SMELLS] = field(2)
    assert "are out" not in folder.run("seed", *TERMS).out
    assert set(folder.papers()) == {"p0", "p1", "p2"}


def test_a_must_include_stays_when_its_record_was_merged(
    folder: Folder, outside: Outside
) -> None:
    preprint, print_ = record("x1", "Drafts"), record("x2", "Drafts in print")
    outside.holding['("drafter")'] = [print_, preprint]
    outside.papers["10.1/x1"] = preprint
    _ = folder.run("seed", "--terms", "drafter")
    _ = folder.run("seed", "--id", "10.1/x1")
    _ = folder.run("merge", "x2", "x1")
    outside.holding[SMELLS] = field(1)
    _ = folder.run("seed", *TERMS)
    assert set(folder.papers()) == {"p0", "x2"}


def test_a_query_may_be_the_key_term_itself(folder: Folder, outside: Outside) -> None:
    disease = "Parkinson's disease"
    outside.hits[disease] = [record("x1", "Tremor")]
    outside.holding[f'("{disease}")'] = field(1)
    _ = folder.run("seed", "--query", disease, "--terms", disease)
    assert set(folder.papers()) == {"x1", "p0"}


def test_a_wide_search_may_find_nothing(folder: Folder, outside: Outside) -> None:
    papers = finished(folder)
    outside.holding[SMELLS] = []
    _ = folder.run("init", "--years", "1990-")
    (again,) = commands_in(folder.run("status").out)
    out = folder.run("seed", *again[2:]).out
    none = 'no paper has "code smell" or "bad smell"'
    assert f"key terms: {none} (years 1990-). Each is looked for as a phrase." in out
    # It does not ask for what was just done.
    assert "--terms" not in folder.run("status").out
    looked = f"looked for up to 2027-01-15, from the years 1990-, but {none}\n"
    assert looked in folder.run("status").out
    assert set(folder.papers()) == {p["paperId"] for p in papers}


def test_a_slip_does_not_take_the_place_of_a_search(
    folder: Folder, outside: Outside
) -> None:
    _ = finished(folder)
    out = folder.run("seed", "--terms", "cod smell").out
    assert 'no paper has "cod smell"' in out
    held = 'among the 20 papers with "code smell" or "bad smell"'
    assert held in folder.run("status").out
    outside.clock += DAY
    assert commands_in(folder.run("status").out)[-1][2:] == [*TERMS]


def test_the_first_wide_search_that_finds_any_counts(
    folder: Folder, outside: Outside
) -> None:
    papers = [record(f"on{n}", f"On code smells {n}") for n in range(20)]
    folder.enter(*papers, grade=4, **TRACED)
    assert "found 0 of the 20" in folder.run("seed", "--terms", "cod smell").out
    outside.holding[SMELLS] = papers
    assert "SATURATED" in folder.run("seed", *TERMS).out


def test_before_the_first_grade_the_frontier_goes_by_the_terms_too(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS] = [
        record("a1", "Trees of the Alps"),
        record("a2", "A code smell in Java"),
    ]
    _ = folder.run("seed", *TERMS)
    assert folder.listed("frontier") == ["a2", "a1"]


# -- S2 does not always answer --------------------------------------------------------
def test_a_stop_costs_only_what_was_not_answered(
    folder: Folder, outside: Outside
) -> None:
    outside.holding[SMELLS] = field(1001)
    outside.goes_down_for("publicationDate:desc")
    done = folder.run("seed", *TERMS, code=1)
    assert folder.papers() == {}
    outside.recovers()
    outside.asked.clear()
    ((_, _, *again),) = commands_in(done.err)
    assert again == [*TERMS]
    assert "+1001 new papers" in folder.run("seed", *again).out
    assert len(asked_for(outside)) == 1


def test_a_wide_search_that_s2_refuses_does_not_undo_the_queries(
    folder: Folder, outside: Outside
) -> None:
    outside.hits["smells"] = field(1)
    outside.fails("citationCount:desc", lambda: refusal(400))
    done = folder.run("seed", *TERMS, "--query", "smells", code=1)
    assert 'refused: search "code smell" or "bad smell": HTTP 400' in done.err
    assert set(folder.papers()) == {"p0"}


# -- what is new since ----------------------------------------------------------------
def finished(folder: Folder) -> list[Record]:
    """A survey whose search is done: twenty traced papers of grade 4, which its wide
    search returned and then a query."""
    papers = [record(f"on{n}", f"On code smells {n}") for n in range(20)]
    folder.outside.holding[SMELLS] = papers
    folder.outside.hits["smells"] = papers
    folder.enter(*papers, grade=4, **TRACED)
    _ = folder.run("seed", *TERMS)
    assert "SATURATED" in folder.run("seed", "--query", "smells").out
    return papers


def test_the_same_search_later_brings_what_is_new_since(
    folder: Folder, outside: Outside
) -> None:
    papers = finished(folder)
    out = folder.run("status").out
    assert "  new work: looked for up to 2027-01-15, among the 20 papers with" in out
    assert len(commands_in(out)) == 1
    before = len(outside.asked)
    _ = folder.run("seed", *TERMS)
    assert len(outside.asked) == before

    outside.clock += 14 * DAY
    out = folder.run("status").out
    assert "# brings what is new since 2027-01-15\n" in out
    _, (_, _, *again) = commands_in(out)
    assert again == [*TERMS]

    papers.append(record("new1", "Code smells of this week", date="2027-01-28"))
    out = folder.run("seed", *again).out
    assert "+1 new papers" in out
    assert "search: not known yet: 1 paper(s) wait to be judged" in out
    assert folder.listed("frontier") == ["new1"]
    assert "not traced both ways" in folder.judge("new1 4").out
    _ = folder.run("trace")
    out = folder.run("status").out
    # It returned all of them, as the one before it did, and that shows nothing.
    assert "new searches found 0 of the 21 known ones again" in out
    assert "looked for up to 2027-01-29, among the 21 papers with" in out


def test_a_later_search_without_news_moves_the_day(
    folder: Folder, outside: Outside
) -> None:
    _ = finished(folder)
    outside.clock += 14 * DAY
    assert "SATURATED" in folder.run("seed", *TERMS).out
    out = folder.run("status").out
    assert "looked for up to 2027-01-29" in out
    assert len(commands_in(out)) == 1


# -- the end of the search ------------------------------------------------------------
def test_a_survey_that_a_human_ended_can_be_brought_up_to_date(folder: Folder) -> None:
    folder.outside.holding[SMELLS] = field(1)
    folder.enter(*field(1), grade=4, **TRACED)
    out = folder.run("seed", *TERMS).out
    assert "not saturated" in out
    folder.outside.clock += DAY
    last = commands_in(folder.run("status").out)[-1]
    assert last == ["seed", str(folder.dir), *TERMS]


def test_a_survey_is_not_done_before_its_wide_search(folder: Folder) -> None:
    both = ["--query", "...", "--terms", "..."]
    assert commands_in(folder.run("status").out) == [["seed", str(folder.dir), *both]]
    folder.enter(record("k1", "Worth tracing"), grade=4)
    out = folder.run("status").out
    assert "not saturated: no search was made for all with the key terms\n" in out
    assert commands_in(out) == [["seed", str(folder.dir), "--terms", "..."]]
    never = "never looked for, as no search was made for all with the key terms"
    assert f"  new work: {never}\n" in out
    assert f"- **New work:** {never}.\n" in folder.run("status", "--provenance").out


def test_the_first_wide_search_shows_whether_papers_are_missing(
    folder: Folder, outside: Outside
) -> None:
    papers = [record(f"on{n}", f"On code smells {n}") for n in range(20)]
    folder.enter(*papers, grade=4, **TRACED)
    outside.holding[SMELLS] = papers[:9]
    assert "found 9 of the 20" in folder.run("seed", *TERMS).out
    # One in nearly the same terms returns the same by design.
    outside.holding['("code smell")'] = papers
    assert "found 9 of the 20" in folder.run("seed", "--terms", "code smell").out
    outside.hits["smells"] = papers[8:10]
    assert "SATURATED" in folder.run("seed", "--query", "smells").out


def test_the_coverage_names_the_terms_and_how_far_back_the_newest_go(
    folder: Folder, outside: Outside
) -> None:
    _ = folder.run("init", "--years", "2010-2026")
    outside.holding[SMELLS] = field(2500)
    _ = folder.run("seed", *TERMS)
    assert (
        "- **New work:** looked for up to 2027-01-15, from the years 2010-2026, among "
        'the 2500 papers with "code smell" or "bad smell", of which the 1000 most '
        "cited came in, and the 1000 newest, which go back to 2014-06.\n"
    ) in folder.run("status", "--provenance").out


def test_terms_from_before_are_the_last_again(folder: Folder, outside: Outside) -> None:
    outside.holding[SMELLS] = field(2)
    outside.holding['("code smell" | "smell")'] = [*field(2), record("x1", "Perfume")]
    _ = folder.run("seed", *TERMS)
    _ = folder.run("seed", "--terms", "code smell, smell")
    _ = folder.run("seed", *TERMS)
    assert set(folder.papers()) == {"p0", "p1"}
    held = 'among the 2 papers with "code smell" or "bad smell"'
    assert held in folder.run("status").out
