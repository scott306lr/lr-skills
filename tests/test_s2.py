from __future__ import annotations

import email.message
import io
import re
from dataclasses import replace
from http.client import IncompleteRead
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError

import pytest
from paper_survey.s2 import ADDRESS, S2, Links, S2Error, paper_ref

from tests.support import KEY, Outside, record, refusal

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from tests.support import Runner

PROBE = "attention is all you need"


@pytest.mark.parametrize(
    ("given", "ref"),
    [
        ("2606.13705", "ARXIV:2606.13705"),
        ("arXiv:2606.13705v2", "ARXIV:2606.13705"),
        ("https://arxiv.org/abs/2606.13705v1", "ARXIV:2606.13705"),
        ("hep-th/9901001", "ARXIV:hep-th/9901001"),
        ("arXiv:cs.CL/0501001v2", "ARXIV:cs.CL/0501001"),
        ("10.18653/v1/x", "DOI:10.18653/v1/x"),
        ("DOI:10.1145/3-4(5)", "DOI:10.1145/3-4(5)"),
        ("https://doi.org/10.1145/12.34", "DOI:10.1145/12.34"),
        ("CorpusId:12", "CorpusId:12"),
        ("a" * 40, "a" * 40),
    ],
)
def test_ids_are_put_as_s2_wants_them(given: str, ref: str) -> None:
    assert paper_ref(given) == ref


@pytest.mark.parametrize(
    ("title", "guess", "is_it"),
    [
        ("Routing at scale: a study", "Routing at Scale - A Study", True),
        ("Routing at scale: a study", "Routing in networks", False),
        ("Routing Experts at Scale: A Study", "Routing Expert at Scale: A Study", True),
        ("DeepSeek-V2 Technical Report", "DeepSeek-V3 Technical Report", False),
        ("基于BERT的文本分类", "基于BERT的文本聚类", False),
        ("基于BERT的文本分类", "基于BERT的情感分析", False),
        ("基于BERT的文本分类", "基于 BERT 的文本分类", True),
        ("भाषा की पहचान", "भाषा का पहचान", False),
        ("Poincaré maps", "Poincare\u0301 maps", True),
    ],
)
def test_a_title_brings_the_paper_that_has_it(
    outside: Outside, tmp_path: Path, title: str, guess: str, *, is_it: bool
) -> None:
    there = record("m1", guess)
    outside.titles[title] = there
    found = S2(outside.world(), tmp_path).match(title)
    assert found == (there if is_it else None)


# -- the turns every process takes ---------------------------------------------------
def test_clients_share_one_request_a_second(outside: Outside) -> None:
    ours, theirs = S2(outside.world()), S2(outside.world())
    _ = ours.search("x", limit=1)
    assert outside.waits == []
    _ = theirs.search("x", limit=1)
    assert outside.waits == [pytest.approx(1.1)]


@pytest.mark.parametrize(
    ("code", "what"),
    [
        (429, "rate-limited"),
        (503, "rate-limited"),
        (500, "server error"),
        (502, "server error"),
    ],
)
def test_a_refusal_that_will_pass_holds_back_every_client(
    outside: Outside, capsys: pytest.CaptureFixture[str], code: int, what: str
) -> None:
    outside.fails("x", lambda: refusal(code, retry_after="7"))
    with pytest.raises(S2Error) as stop:
        _ = S2(outside.world()).search("x", limit=1)
    assert stop.value.code is None
    assert f"in 8 tries, the last one [{code}] {what}" in str(stop.value)
    assert outside.waits == [pytest.approx(7)] * 7  # between eight tries
    # The README tells a reader of these words what to do.
    assert f"[{code}] {what}, next request in 7s (1/8)" in capsys.readouterr().err
    _ = S2(outside.world()).search("y", limit=1)
    assert outside.waits[7:] == [pytest.approx(7)]


@pytest.mark.parametrize(
    ("left_behind", "waits"), [("1800086400.0", [61.1]), ("garbage", [])]
)
def test_a_turn_that_makes_no_sense_is_not_waited_out(
    outside: Outside, left_behind: str, waits: list[float]
) -> None:
    turn = outside.home / ".cache" / "s2" / "next_request"
    turn.parent.mkdir(parents=True)
    _ = turn.write_text(left_behind)
    _ = S2(outside.world()).search("x", limit=1)
    assert outside.waits == [pytest.approx(w) for w in waits]


# -- answers -------------------------------------------------------------------------
def test_an_answer_is_asked_for_once(outside: Outside, tmp_path: Path) -> None:
    outside.hits["x"] = [record("p1", "A paper")]
    first = S2(outside.world(), tmp_path / "cache").search("x", limit=5)
    again = S2(outside.world(), tmp_path / "cache").search("x", limit=5)
    assert first == again == outside.hits["x"]
    assert len(outside.asked) == 1


def test_a_search_reads_as_many_pages_as_it_needs(outside: Outside) -> None:
    outside.hits["x"] = [record(f"p{i}", "A paper") for i in range(250)]
    found = S2(outside.world()).search("x", limit=130, year="2019-")
    assert [p["paperId"] for p in found] == [f"p{i}" for i in range(130)]
    assert all("year=2019-" in address for address in outside.asked)


def test_a_lookup_finds_nothing_only_when_s2_says_so(outside: Outside) -> None:
    client = S2(outside.world())
    outside.papers["ARXIV:2601.00001"] = there = record("p1", "A paper")
    assert client.lookup(["2601.22484", "2601.00001"]) == [None, there]
    outside.goes_down_for("ARXIV:2601.22484")
    with pytest.raises(S2Error):
        _ = client.lookup(["2601.22484", "2601.00001"])


def test_an_id_that_nobody_typed_is_asked_for_once(
    outside: Outside, tmp_path: Path
) -> None:
    client = S2(outside.world(), tmp_path)
    outside.papers["DOI:10.1/there"] = there = record("p1", "A paper")
    both = ["DOI:10.1/there", "DOI:10.1/lost"]
    assert client.known(both) == {"DOI:10.1/there": there}
    assert client.known(both[::-1]) == {"DOI:10.1/there": there}
    assert len(outside.asked) == 1
    # Who types it may know that S2 has it by now.
    outside.papers["DOI:10.1/lost"] = found = record("p2", "Another paper")
    assert client.lookup(both) == [there, found]
    assert outside.posted == ["DOI:10.1/lost"]


def test_a_request_for_too_much_is_made_in_parts(
    outside: Outside, tmp_path: Path
) -> None:
    ids = [f"DOI:10.1/{n}" for n in range(301)]
    outside.papers = {i: record(i, f"The paper {i}") for i in ids}
    outside.fails(f"{ADDRESS}/paper/batch", lambda: refusal(400), times=2)
    assert S2(outside.world(), tmp_path).known(ids) == outside.papers
    # 301, then 151 of them, then these as 76 and 75, and the other 150.
    assert len(outside.asked) == 5


def test_a_refusal_says_why(outside: Outside) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.fails("x", lambda: refusal(400))
    outside.fails("y", lambda: refusal(403))
    client = S2(outside.world())
    with pytest.raises(S2Error, match=r"HTTP 400 for https:.*: no") as stop:
        _ = client.search("x", limit=1)
    assert stop.value.code == 400
    with pytest.raises(S2Error, match=r"rejected the API key from \$S2_") as stop:
        _ = client.search("y", limit=1)
    assert stop.value.code is None  # as any other request would fare


def test_what_s2_does_not_know_is_nothing_and_no_failure(
    outside: Outside, capsys: pytest.CaptureFixture[str]
) -> None:
    client = S2(outside.world())
    outside.fails("p1", lambda: refusal(404))
    assert _links(client, {"p1": 5, "p2": 5}) == {"p1": [], "p2": []}
    outside.fails(f"{ADDRESS}/paper/batch", lambda: refusal(400))
    assert client.batch(["ARXIV:2601.00001"]) == []
    err = capsys.readouterr().err
    assert "S2 has no such paper: HTTP 404" in err
    assert "S2 took none of 1 id(s): HTTP 400" in err


@pytest.mark.parametrize("code", [400, 403])
def test_any_other_refusal_of_a_paper_is_a_failure(outside: Outside, code: int) -> None:
    outside.fails("p1", lambda: refusal(code))
    with pytest.raises(S2Error) as stop:
        _ = _links(S2(outside.world()), {"p1": 5, "p2": 5})
    assert stop.value.code == code


# -- the links of many papers --------------------------------------------------------
def _links(
    client: S2, counts: dict[str, int], limit: int = 1000
) -> dict[str, list[str]]:
    """The ids of what cites each paper, asked for with these counts."""
    asked = [Links(pid, "citations", count) for pid, count in counts.items()]
    found = [each for some in client.links(asked, limit) for each in some]
    assert [links for links, _ in found] == asked
    return {links.paper: [p["paperId"] for p in papers] for links, papers in found}


def _cite(outside: Outside, size: int = 0, **counts: int) -> dict[str, list[str]]:
    """Let so many papers cite each of these, with an abstract of this size."""
    for pid, count in counts.items():
        outside.citations[pid] = [
            {"paperId": f"{pid}-{i}", "abstract": "x" * size} for i in range(count)
        ]
    return {pid: [f"{pid}-{i}" for i in range(n)] for pid, n in counts.items()}


def test_links_that_fit_in_one_answer_are_one_request(outside: Outside) -> None:
    counts = {"p1": 900, "p2": 0, "p3": 700, "p4": 1200, "p5": 900, "p6": 50}
    all_of_them = _cite(outside, **counts)
    found = _links(S2(outside.world()), counts)
    assert found == {**all_of_them, "p4": all_of_them["p4"][:1000]}
    asked = [address.partition("?")[0].rpartition("v1")[2] for address in outside.asked]
    # The fourth would not fit in a page, and the fifth not beside those before it.
    assert asked == ["/paper/batch", "/paper/p4/citations", "/paper/p5/citations"]


def test_links_are_handed_over_before_s2_is_asked_for_more(outside: Outside) -> None:
    counts = {"p1": 5, "p2": 5, "p3": 1200, "p4": 5, "p5": 5}
    _ = _cite(outside, **counts)
    asked = [Links(pid, "citations", count) for pid, count in counts.items()]
    seen = [
        ([links.paper for links, _ in some], len(outside.asked))
        for some in S2(outside.world()).links(asked, 1000)
    ]
    assert seen == [(["p1", "p2"], 1), (["p3", "p4", "p5"], 2)]


def test_links_are_handed_over_before_a_paper_takes_more_pages(
    outside: Outside, tmp_path: Path
) -> None:
    counts = {"p1": 5, "p2": 1200, "p3": 5}
    all_of_them = _cite(outside, **counts)
    client = S2(outside.world(), tmp_path)
    _ = _links(client, counts)  # the first page of each is kept
    asked = [Links(pid, "citations", count) for pid, count in counts.items()]
    before = len(outside.asked)
    answers = client.links(asked, 3000)
    assert [links.paper for links, _ in next(answers)] == ["p1"]
    assert len(outside.asked) == before
    rest = {
        links.paper: [p["paperId"] for p in found] for links, found in next(answers)
    }
    assert rest == {pid: all_of_them[pid] for pid in ("p2", "p3")}


@pytest.mark.parametrize("limit", [1, 3, 1200, 3000])
def test_the_limit_holds_for_each_paper(outside: Outside, limit: int) -> None:
    all_of_them = _cite(outside, p1=3, p2=1500, p3=5)
    # That so many cite the second now is not known yet.
    found = _links(S2(outside.world()), {"p1": 3, "p2": 9, "p3": 5}, limit)
    assert found == {pid: ids[:limit] for pid, ids in all_of_them.items()}


def test_no_link_is_lost_when_counts_were_wrong_and_s2_sends_only_some(
    outside: Outside,
) -> None:
    all_of_them = _cite(outside, p1=20, p2=9990, p3=30, p4=40, p5=0)
    found = _links(S2(outside.world()), dict.fromkeys(all_of_them, 0), 10_000)
    assert found == all_of_them


def test_no_link_is_lost_when_an_answer_would_be_too_large(outside: Outside) -> None:
    all_of_them = _cite(outside, size=6_000, **{f"p{i}": 500 for i in range(8)})
    client = S2(outside.world())
    assert _links(client, dict.fromkeys(all_of_them, 0)) == all_of_them
    # 24 MB: all eight and then four were too much, and two at a time went through.
    assert len(outside.asked) == 6


def test_what_s2_counts_and_does_not_send_is_not_asked_for_again(
    outside: Outside, tmp_path: Path
) -> None:
    all_of_them = _cite(outside, p1=5, p2=5, p3=5)
    outside.withheld, outside.overcounted = {"p2"}, {"p3"}
    counts = {"p1": 5, "p2": 5, "p3": 6}
    for _ in range(2):
        found = _links(S2(outside.world(), tmp_path), counts)
        assert found == {**all_of_them, "p2": []}
    assert len(outside.asked) == 1


def test_the_links_of_a_paper_are_asked_for_once_whatever_it_was_asked_with(
    outside: Outside, tmp_path: Path
) -> None:
    all_of_them = _cite(outside, p1=5, p2=0, p3=5)
    _ = _links(S2(outside.world(), tmp_path), {"p1": 5, "p2": 0})
    found = _links(S2(outside.world(), tmp_path), {"p3": 5, "p2": 0, "p1": 5})
    assert found == {pid: all_of_them[pid] for pid in ("p3", "p2", "p1")}
    assert len(outside.asked) == 2
    assert "/paper/p3/citations?" in outside.asked[1]


# -- the key -------------------------------------------------------------------------
def test_check_passes_with_a_key_s2_accepts(outside: Outside, runner: Runner) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.hits[PROBE] = [record("p1", "Attention Is All You Need", 2017)]
    done = runner.run("check")
    assert done.out == "OK: S2 accepts the key\n"
    assert outside.sent["x-api-key"] == KEY


@pytest.mark.parametrize(
    "text",
    [
        "{key}\n",
        "S2_API_KEY={key}\n",
        'export S2_API_KEY="{key}"\n',
        "# Semantic Scholar\nS2_API_KEY='{key}'\n",
    ],
)
def test_the_key_file_may_be_one_a_shell_could_source(
    outside: Outside, runner: Runner, text: str
) -> None:
    path = outside.home / ".config" / "s2" / "api_key"
    path.parent.mkdir(parents=True)
    _ = path.write_text(text.format(key=KEY))
    _ = runner.run("check")
    assert outside.sent["x-api-key"] == KEY


@pytest.mark.parametrize(
    ("key", "problem"),
    [
        ("", "no S2 API key"),
        (KEY + "%", "'%'"),
        (KEY + "é", "'é'"),
        (KEY + "\nexport", "'\\n'"),
        ("short", "length 5"),
    ],
)
def test_check_says_what_is_wrong_with_a_key_without_asking_s2(
    outside: Outside, runner: Runner, key: str, problem: str
) -> None:
    outside.env["S2_API_KEY"] = key
    done = runner.run("check", code=1)
    assert problem in done.err
    assert KEY not in done.err
    assert outside.asked == []
    place = re.search(r"is under '(.+)' in\n  (/.+\.md)$", done.err)
    assert place  # The README is installed with the skill, and has that heading.
    heading, readme = place.groups()
    assert re.search(
        rf"^#+ .*{heading}$", Path(readme).read_text("utf-8"), re.MULTILINE
    )


def test_a_key_that_cannot_be_right_stops_a_request_and_not_the_cache(
    outside: Outside, tmp_path: Path
) -> None:
    outside.hits["x"] = [record("p1", "A paper")]
    kept = S2(outside.world(), tmp_path).search("x", limit=1)
    outside.env["S2_API_KEY"] = KEY + "\nexport"
    client = S2(outside.world(), tmp_path)
    assert client.search("x", limit=1) == kept
    with pytest.raises(
        S2Error, match=r"key from \$S2_API_KEY .*\nHow to get a key"
    ) as stop:
        _ = client.search("y", limit=1)
    assert KEY not in str(stop.value)
    assert (len(outside.asked), outside.waits) == (1, [])


def test_check_tells_a_busy_s2_and_a_dead_line_from_a_bad_key(
    outside: Outside, runner: Runner
) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.fails(PROBE, lambda: refusal(429))
    done = runner.run("check", code=1)
    assert "It is busy, and nothing is wrong with your key" in done.err
    assert "Run this again later." in done.err
    assert "How to get a key" not in done.err
    outside.goes_down_for(PROBE)
    done = runner.run("check", code=1)
    assert "See whether this machine is online" in done.err
    assert "key" not in done.err


def test_whom_s2_refuses_without_a_key_is_told_to_get_one(outside: Outside) -> None:
    outside.fails("x", lambda: refusal(429))
    with pytest.raises(S2Error, match="without a key") as stop:
        _ = S2(outside.world()).search("x", limit=1)
    assert "How to get a key" in str(stop.value)


def test_check_fails_when_s2_refuses_the_key(outside: Outside, runner: Runner) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.fails(PROBE, lambda: refusal(403))
    done = runner.run("check", code=1)
    assert "FAIL: S2 rejected the API key from $S2_API_KEY (403)" in done.err
    assert "README.md" in done.err


@pytest.mark.parametrize(
    "error",
    [
        lambda: URLError("reset"),
        TimeoutError,
        ConnectionResetError,
        lambda: IncompleteRead(b""),
    ],
)
def test_a_broken_connection_is_tried_again(
    outside: Outside, error: Callable[[], Exception]
) -> None:
    outside.hits["x"] = [record("p1", "A paper")]
    outside.fails("x", error, times=2)
    assert len(S2(outside.world()).search("x", limit=1)) == 1


@pytest.mark.parametrize("garbled", [b"<html>busy", b"", b'"\xff"'])
def test_a_garbled_answer_is_asked_for_again_and_never_kept(
    outside: Outside, tmp_path: Path, garbled: bytes
) -> None:
    answers = iter([garbled, b'{"data": [{"paperId": "p1"}]}'])

    def fetch(_address: str, _data: bytes | None, _headers: Mapping[str, str]) -> bytes:
        return next(answers)

    world = replace(outside.world(), fetch=fetch)
    first = S2(world, tmp_path / "cache").search("x", limit=1)
    again = S2(world, tmp_path / "cache").search("x", limit=1)
    assert first == again == [{"paperId": "p1"}]


@pytest.mark.parametrize("half", [b"", b'{"data": [{"pap', b'{"data": "\xc3'])
def test_half_an_answer_left_by_an_older_run_is_asked_for_again(
    outside: Outside, tmp_path: Path, half: bytes
) -> None:
    outside.hits["x"] = [record("p1", "A paper")]
    first = S2(outside.world(), tmp_path).search("x", limit=1)
    (kept,) = tmp_path.glob("*.json")
    whole = kept.read_bytes()
    _ = kept.write_bytes(half)
    assert S2(outside.world(), tmp_path).search("x", limit=1) == first
    assert kept.read_bytes() == whole


def test_a_refusal_whose_text_is_cut_off_is_still_a_refusal(
    outside: Outside,
) -> None:
    unreadable = io.BufferedWriter(io.BytesIO())  # read() raises an OSError
    error = HTTPError("", 400, "", email.message.Message(), unreadable)
    outside.fails("x", lambda: error)
    with pytest.raises(S2Error, match="HTTP 400 for https://"):
        _ = S2(outside.world()).search("x", limit=1)
