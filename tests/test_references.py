"""The reference lists that S2 lacks: from Crossref, and what is left from arXiv. More
about arXiv is in test_trace.py."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.error import URLError

import pytest

from tests.support import CROSSREF, Folder, Outside, commands_in, record, refusal

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import Record

WITHHELD = record("k1", "A paper whose publisher withholds", doi="10.1109/ABC.1")
CITED = record("r1", "Some referenced work with a title", doi="10.1145/7")
PREPRINT = record("p1", "A preprint that is cited as such", arxiv="2402.05109")
TRACED = {"traced_back": True, "traced_fwd": True}


def requests_to(outside: Outside, address: str) -> int:
    return sum(asked.startswith(address) for asked in outside.asked)


def know(outside: Outside, *records: Record) -> None:
    """Let S2 have these papers by their DOI."""
    for each in records:
        ids = each["externalIds"]
        if isinstance(ids, dict):
            outside.papers[f"DOI:{ids['DOI']}"] = each


@pytest.fixture
def withheld(folder: Folder, outside: Outside) -> Folder:
    """A paper to trace that Crossref has the list of, and S2 has not."""
    folder.enter(WITHHELD, grade=4)
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}]
    know(outside, CITED)
    return folder


def test_a_list_that_s2_lacks_comes_from_crossref(
    withheld: Folder, outside: Outside
) -> None:
    done = withheld.run("trace")
    assert withheld.edges() == [("k1", "r1")]
    assert withheld.papers()["r1"]["discovered_via"] == "crossref_ref_of:k1"
    assert "for 1 of the traced papers" in done.out
    assert "withhold theirs: Crossref had 1 and arXiv had 0\n" in done.out
    assert "nobody looked at" not in done.out
    assert commands_in(done.out) == [["show", str(withheld.dir), "frontier"]]
    out = withheld.run("status", "--provenance").out
    assert out.count("; of the reference lists that S2 lacks Crossref had 1 and") == 2
    assert "have no reference list" not in out
    # What it answered is kept.
    before = len(outside.asked)
    _ = withheld.run("trace")
    _ = withheld.run("trace", "--from", "k1")
    assert len(outside.asked) == before


def test_crossref_is_told_what_asks_and_not_who(
    withheld: Folder, outside: Outside
) -> None:
    headers: list[str] = []
    outside.meanwhile(CROSSREF, lambda: headers.extend(outside.sent.values()))
    _ = withheld.run("trace")
    assert headers == ["paper-survey (https://github.com/scott306lr/paper-survey)"]
    (address,) = [each for each in outside.asked if each.startswith(CROSSREF)]
    assert "mailto" not in address
    assert "select=DOI%2Creference&rows=1" in address


def test_forty_lists_come_in_one_request_and_what_they_cite_in_another(
    folder: Folder, outside: Outside
) -> None:
    papers = [record(f"k{n}", f"Paper {n}", doi=f"10.1109/{n}") for n in range(41)]
    cited = [record(f"r{n}", f"Cited by {n}", doi=f"10.1145/{n}") for n in range(41)]
    folder.enter(*papers, grade=4)
    know(outside, *cited)
    for n in range(41):
        outside.deposited[f"10.1109/{n}"] = [{"DOI": f"10.1145/{n}"}]
    _ = folder.run("trace", "--direction", "backward")
    assert folder.edges() == sorted((f"k{n}", f"r{n}") for n in range(41))
    assert requests_to(outside, CROSSREF) == 2
    # One for the lists that it withholds, and one for the papers.
    assert requests_to(outside, "api.semanticscholar.org") == 2


def test_an_entry_without_a_doi_is_found_when_that_takes_no_request(
    withheld: Folder, outside: Outside
) -> None:
    outside.deposited["10.1109/abc.1"] = [
        {"DOI": "10.1145/7 10.1145/7"},
        {
            "article-title": "A work that the survey already has",
            "journal-title": "J. of X",
        },
        {"volume-title": "A book that the survey already has"},
        {"article-title": "A cited preprint", "journal-title": "arXiv:2402.05109"},
        {"article-title": "A work that the survey lacks"},
        {"unstructured": "Do-178b. Software considerations."},
        {"DOI": "10.1145/s2-does-not-have-it"},
        {"article-title": "Reinforcement Learning"},
    ]
    withheld.enter(
        record("h1", "A Work that the Survey already has."),
        record("h2", "A book that the survey already has"),
        record("h3", "Reinforcement Learning"),
    )
    outside.papers["ARXIV:2402.05109"] = PREPRINT
    done = withheld.run("trace")
    cited = ["h1", "h2", "p1", "r1"]
    assert withheld.edges() == [("k1", pid) for pid in cited]
    assert "4 references in these lists were left out, as they have no id" in done.out
    assert "but for 4 references that could" in withheld.run("status").out
    assert not any("/search/match" in address for address in outside.asked)


def test_one_list_may_give_the_doi_of_what_another_names_by_its_title(
    withheld: Folder, outside: Outside
) -> None:
    withheld.enter(record("k0", "Another such paper", doi="10.1109/0"), grade=4)
    outside.deposited["10.1109/0"] = [{"article-title": str(CITED["title"])}]
    _ = withheld.run("trace")
    assert withheld.edges() == [("k0", "r1"), ("k1", "r1")]
    # So the same lists bring nothing more the next time.
    assert "No round recorded" in withheld.run("trace", "--from", "k0", "k1").out


def test_a_list_that_leads_to_no_paper_is_a_list_all_the_same(
    withheld: Folder, outside: Outside
) -> None:
    outside.deposited["10.1109/abc.1"] = [{"unstructured": "Do-178b."}] * 3
    outside.deposited["10.1109/2"] = [{"unstructured": "Ascet home page."}]
    also = record("k2", "ArXiv has more", doi="10.1109/2", arxiv="2607.00001")
    withheld.enter(also, grade=4)
    entry = '<span class="ltx_bibblock">'
    item = f'<li id="bib.bib1" class="ltx_bibitem">{entry}'
    outside.pages["2607.00001"] = (
        f"{item}arXiv:2402.05109</span></li>{item}A.</span></li>"
        f"{item}B.</span>{entry}Unknown</span></li></html>"
    )
    outside.papers["ARXIV:2402.05109"] = PREPRINT
    done = withheld.run("trace")
    assert withheld.edges() == [("k2", "p1")]
    assert "Crossref had 1 and arXiv had 1\n" in done.out
    assert "4 references in these lists were left out" in done.out
    assert "nobody looked at" not in done.out
    out = withheld.run("status").out
    assert "Crossref had 1 and arXiv had 1, but for 4 references that could" in out
    assert "have no reference list" not in out


def test_arxiv_is_asked_for_what_crossref_does_not_have(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(
        record("k1", "Its publisher sent no list", arxiv="2607.00001", doi="10.1/a"),
        record("k2", "Crossref does not know it", arxiv="2607.00002", doi="10.1000/b"),
        record("k3", "Only arXiv has it", doi="10.48550/arXiv.2607.00003"),
        record("k4", "Nobody has a list for this", doi="10.1000/c"),
        grade=4,
    )
    outside.deposited = {"10.1/a": None, "10.1000/c": []}
    entry = '<span class="ltx_bibblock">arXiv:2402.05109</span>'
    for n in (1, 2, 3):
        outside.pages[f"2607.0000{n}"] = (
            f'<li id="bib.bib1" class="ltx_bibitem">{entry}</li></html>'
        )
    outside.papers["ARXIV:2402.05109"] = PREPRINT
    done = folder.run("trace")
    assert folder.edges() == [("k1", "p1"), ("k2", "p1"), ("k3", "p1")]
    assert "Crossref had 0 and arXiv had 3\n" in done.out
    assert "nobody looked at what 1 cite (Nobody has a list for this)" in done.out
    (address,) = [each for each in outside.asked if each.startswith(CROSSREF)]
    assert "10.48550" not in address


@pytest.mark.parametrize(
    ("error", "times"),
    [
        (lambda: refusal(429), 4),
        (lambda: refusal(500), 4),
        (lambda: URLError("down"), 4),
        (lambda: refusal(403), 1),  # it has blocked us
    ],
)
def test_a_trace_goes_on_without_crossref_and_the_same_command_asks_again(
    withheld: Folder, outside: Outside, error: Callable[[], Exception], times: int
) -> None:
    papers = [record(f"k{n}", f"Paper {n}", doi=f"10.1109/{n}") for n in range(2, 50)]
    withheld.enter(*papers, grade=4)
    outside.citations["k1"] = [record("c1", "A citing work")]
    outside.fails(CROSSREF, error)
    done = withheld.run("trace")
    # It is not asked for the second forty when it did not answer for the first.
    assert requests_to(outside, CROSSREF) == times
    assert "Crossref or arXiv did not answer for 49 paper(s) without S2" in done.out
    assert withheld.edges() == [("c1", "k1")]
    _ = withheld.judge("c1 1")
    status = withheld.run("status").out
    assert "no reference list for 49, and Crossref or arXiv did not answer" in status
    # A machine that Crossref never answers can finish a survey all the same.
    assert "none is left to trace" in status

    outside.recovers()
    again, *_ = commands_in(done.out)
    assert again == ["trace", str(withheld.dir), "--direction", "backward"]
    done = withheld.run("trace")
    assert withheld.edges() == [("c1", "k1"), ("k1", "r1")]
    assert "round 2: 1 paper(s) traced, 48 already traced" in done.out
    assert "did not answer" not in withheld.run("status").out


def test_a_paper_that_was_named_is_named_again_to_ask_for_its_list(
    folder: Folder, outside: Outside
) -> None:
    folder.enter(WITHHELD, record("k2", "Another", doi="10.1109/2"), grade=3)
    outside.goes_down_for(CROSSREF)
    done = folder.run("trace", "--from", "k1", "k2")
    again, *_ = commands_in(done.out)
    assert again[2:] == ["--direction", "backward", "--from", "k1", "k2"]
    outside.recovers()
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}]
    know(outside, CITED)
    _ = folder.run("trace", *again[2:])
    # Of the two that were named only one brought something.
    status = folder.run("status").out
    assert "round 2, backward only, from 1 paper(s), 1 hand-picked: 0\n" in status


def test_the_command_that_asks_again_reaches_a_paper_that_many_cite(
    folder: Folder, outside: Outside
) -> None:
    cited = {**WITHHELD, "citationCount": 6000}
    folder.enter(cited, grade=4)
    outside.goes_down_for(CROSSREF)
    done = folder.run("trace", "--max-cite", 10000)
    again, *_ = commands_in(done.out)
    outside.recovers()
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}]
    know(outside, CITED)
    _ = folder.run("trace", *again[2:])
    assert folder.edges() == [("k1", "r1")]


def test_an_answer_of_another_form_is_none(withheld: Folder, outside: Outside) -> None:
    outside.sites[CROSSREF] = {"status": "failed"}
    assert "did not answer for 1 paper(s)" in withheld.run("trace").out
    del outside.sites[CROSSREF]
    _ = withheld.run("trace")
    assert withheld.edges() == [("k1", "r1")]


def test_a_trace_that_s2_stops_goes_on_from_what_crossref_sent(
    withheld: Folder, outside: Outside
) -> None:
    outside.goes_down_for("DOI:10.1145/7")
    done = withheld.run("trace", code=1)
    assert commands_in(done.err) == [["trace", str(withheld.dir)]]
    outside.recovers()
    done = withheld.run("trace")
    assert "round 1: 1 paper(s) traced" in done.out
    assert withheld.edges() == [("k1", "r1")]
    assert requests_to(outside, CROSSREF) == 1


def test_a_doi_that_crossref_cannot_read_does_not_keep_the_others_back(
    withheld: Folder, outside: Outside
) -> None:
    odd = record("k0", "A DOI with a comma", doi="10.1000/a,b")
    withheld.enter(odd, record("k2", "Another", doi="10.1000/2"), grade=4)
    outside.deposited["10.1000/2"] = [{"DOI": "10.1145/7"}]
    done = withheld.run("trace")
    assert withheld.edges() == [("k1", "r1"), ("k2", "r1")]
    assert "nobody looked at what 1 cite (A DOI with a comma)" in done.out


def test_arxiv_is_left_alone_when_it_does_not_answer(
    folder: Folder, outside: Outside
) -> None:
    ids = [f"2607.0000{n}" for n in range(5)]
    folder.enter(*(record(f"k{i}", f"Paper {i}", arxiv=i) for i in ids), grade=4)
    outside.goes_down_for(*(f"arxiv.org/html/{i}" for i in ids))
    # A page that is in the folder is read all the same.
    page = folder.dir / ".cache" / f"arxiv-html-{ids[4]}.html"
    entry = '<span class="ltx_bibblock">arXiv:2402.05109</span>'
    _ = page.write_text(f'<li id="bib.bib1" class="ltx_bibitem">{entry}</li></html>')
    outside.papers["ARXIV:2402.05109"] = PREPRINT
    done = folder.run("trace")
    assert requests_to(outside, "arxiv.org") == 3
    assert "did not answer for 4 paper(s)" in done.out
    assert folder.edges() == [(f"k{ids[4]}", "p1")]


# -- surveys from before Crossref was asked ------------------------------------------
@pytest.fixture
def old(folder: Folder, outside: Outside) -> Folder:
    """A survey whose rounds only counted what S2 has no list for."""
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}]
    know(outside, CITED)
    folder.enter(
        WITHHELD,
        record("k2", "S2 has its list"),
        record("k3", "Neither has a list for it", doi="10.1109/3"),
        record("k4", "Off topic after all", doi="10.1109/4"),
        grade=4,
        **TRACED,
    )
    _ = folder.judge("k4 2")
    outside.references["k2"] = [record("k3", "Neither has a list for it")]
    folder.cite(("k2", "k3"))
    folder.set_meta(
        traces=[{"round": 1, "sources": 4, "no_refs": 3, "arxiv_recovered": 0}]
    )
    return folder


def test_an_old_survey_is_not_done_until_crossref_was_asked(
    old: Folder, outside: Outside
) -> None:
    status = old.run("status", "--provenance").out
    unasked = "S2 has no reference list for 3 of the 4 traced in all, and Crossref was"
    assert status.count(f"{unasked} not asked for them yet") == 2
    out = old.run("status").out
    assert "not saturated: S2 had no reference list for 3 traced paper(s), and" in out
    assert commands_in(out) == [["trace", str(old.dir)]]

    done = old.run("trace")
    assert old.edges() == [("k1", "r1"), ("k2", "k3")]
    # A round of what is new: the paper with a list, and not those read again.
    assert "round 2: 1 paper(s) traced, 2 already traced" in done.out
    assert "Crossref had 1 and arXiv had 0\n" in done.out
    assert "nobody looked at what 1 cite (Neither has a list for it)" in done.out
    assert "search: not known yet: 1 paper(s) wait to be judged" in done.out

    _ = old.judge("r1 1")
    out = old.run("status").out
    assert "round 2, backward only, from 1 paper(s): 0\n" in out
    assert "not saturated: none is left to trace" in out
    assert "; 1 of the 4 traced in all have no reference list" in out
    # Only of a paper whose citations are not followed any more nobody asked.
    assert "no reference list for 1 of the 4 traced in all, and Crossref was" in out
    before = len(outside.asked)
    assert "nothing new: 3 paper(s) traced before" in old.run("trace").out
    assert len(outside.asked) == before


def test_a_paper_of_an_old_survey_is_asked_for_after_one_that_arxiv_had(
    folder: Folder, outside: Outside
) -> None:
    preprint = record("a1", "ArXiv had its list", arxiv="2607.00001")
    folder.enter(WITHHELD, preprint, grade=4, **TRACED)
    folder.cite(("a1", "p1"))
    folder.enter(PREPRINT, grade=1)
    folder.set_meta(
        traces=[{"round": 1, "sources": 2, "no_refs": 2, "arxiv_recovered": 1}]
    )
    entry = '<span class="ltx_bibblock">arXiv:2402.05109</span>'
    outside.pages["2607.00001"] = (
        f'<li id="bib.bib1" class="ltx_bibitem">{entry}</li></html>'
    )
    outside.papers["ARXIV:2402.05109"] = PREPRINT
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}]
    know(outside, CITED)
    _ = folder.run("trace", "--from", "a1")
    out = folder.run("status").out
    assert "S2 had no reference list for 1 traced paper(s), and Crossref was not" in out
    _ = folder.run("trace")
    assert folder.edges() == [("a1", "p1"), ("k1", "r1")]


def test_an_old_survey_can_go_on_while_crossref_does_not_answer(
    old: Folder, outside: Outside
) -> None:
    outside.goes_down_for(CROSSREF)
    out = old.run("trace").out
    assert "Crossref or arXiv did not answer for 2 paper(s)" in out
    assert "search: not saturated: none is left to trace" in out


def test_a_list_is_kept_when_records_of_a_work_are_folded(
    withheld: Folder, outside: Outside
) -> None:
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}, {"year": "1999"}]
    withheld.enter(record("k2", "The same without a list"), grade=5)
    _ = withheld.run("trace")
    assert "1 of the 2 traced in all have no" in withheld.run("status").out
    _ = withheld.run("merge", "k2", "k1")
    out = withheld.run("status").out
    assert "Crossref had 1 and arXiv had 0, but for 1 references that could" in out
    assert "have no reference list" not in out


def test_a_list_is_kept_when_a_record_of_the_work_is_folded_in_during_the_trace(
    withheld: Folder, outside: Outside
) -> None:
    outside.deposited["10.1109/abc.1"] = [{"DOI": "10.1145/7"}, {"year": "1999"}]
    withheld.enter(record("k2", "Its preprint", arxiv="2607.00001"), grade=4)
    page = "arxiv.org/html/2607.00001"
    outside.meanwhile(page, lambda: withheld.run("merge", "k1", "k2"))
    _ = withheld.run("trace")
    out = withheld.run("status").out
    assert "Crossref had 1 and arXiv had 0, but for 1 references that could" in out
    assert "have no reference list" not in out
