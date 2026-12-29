from __future__ import annotations

import email.utils
import json
from typing import TYPE_CHECKING

import pytest
from s2 import S2, S2Error, paper_ref, retry_wait

from tests.support import KEY, Outside, record, refusal

if TYPE_CHECKING:
    from pathlib import Path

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


def test_a_retry_waits_as_long_as_the_server_asks_else_backs_off() -> None:
    now = 1_800_000_000.0
    soon = email.utils.formatdate(now + 30, usegmt=True)
    assert retry_wait(0, "7", now) == 7
    assert retry_wait(0, soon, now) == 30
    assert retry_wait(0, "600", now) == 60
    assert [retry_wait(n, None, now) for n in range(7)] == [2, 4, 8, 16, 32, 60, 60]
    assert retry_wait(2, "soon", now) == 8


@pytest.mark.parametrize("odd", ["-5", "0", "nan", "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_a_retry_waits_two_seconds_at_least(odd: str) -> None:
    assert retry_wait(0, odd, 1_800_000_000.0) == 2


# -- the turns every process takes ---------------------------------------------------
def test_clients_share_one_request_a_second(outside: Outside) -> None:
    ours, theirs = S2(outside.world()), S2(outside.world())
    _ = ours.search("x", limit=1)
    assert outside.waits == []
    _ = theirs.search("x", limit=1)
    assert outside.waits == [pytest.approx(1.1)]


@pytest.mark.parametrize("code", [429, 503])
def test_a_refusal_for_haste_holds_back_every_client(
    outside: Outside, code: int
) -> None:
    outside.fails("x", lambda: refusal(code, retry_after="7"))
    with pytest.raises(S2Error) as stop:
        _ = S2(outside.world()).search("x", limit=1)
    assert stop.value.code is None
    assert outside.waits == [pytest.approx(7)] * 7  # between eight tries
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
    assert client.lookup("2601.22484") is None
    outside.goes_down_for("ARXIV:2601.22484")
    with pytest.raises(S2Error):
        _ = client.lookup("2601.22484")


def test_a_refusal_says_why(outside: Outside) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.fails("p1", lambda: refusal(400))
    outside.fails("p2", lambda: refusal(403))
    client = S2(outside.world())
    with pytest.raises(S2Error, match=r"HTTP 400 for https:.*: no") as stop:
        _ = client.paper("p1")
    assert stop.value.code == 400
    with pytest.raises(S2Error, match=r"rejected the API key from \$S2_API_KEY"):
        _ = client.paper("p2")


# -- the key -------------------------------------------------------------------------
def test_check_passes_with_a_key_s2_accepts(outside: Outside, runner: Runner) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.hits[PROBE] = [record("p1", "Attention Is All You Need", 2017)]
    done = runner.run("s2", "check")
    assert "OK (with key): got 1 result(s)" in done.out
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
    _ = runner.run("s2", "check")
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
    done = runner.run("s2", "check", code=1)
    assert problem in done.err
    assert KEY not in done.err
    assert outside.asked == []


def test_a_key_that_cannot_be_right_stops_a_request_and_not_the_cache(
    outside: Outside, tmp_path: Path
) -> None:
    outside.hits["x"] = [record("p1", "A paper")]
    kept = S2(outside.world(), tmp_path).search("x", limit=1)
    outside.env["S2_API_KEY"] = KEY + "\nexport"
    client = S2(outside.world(), tmp_path)
    assert client.search("x", limit=1) == kept
    with pytest.raises(S2Error, match=r"key from \$S2_API_KEY .*Fix the key") as stop:
        _ = client.search("y", limit=1)
    assert KEY not in str(stop.value)
    assert (len(outside.asked), outside.waits) == (1, [])


def test_check_fails_when_s2_refuses_the_key(outside: Outside, runner: Runner) -> None:
    outside.env["S2_API_KEY"] = KEY
    outside.fails(PROBE, lambda: refusal(403))
    done = runner.run("s2", "check", code=1)
    assert "FAIL: S2 rejected the API key" in done.err


def test_a_probe_s2_refuses_says_why(outside: Outside, runner: Runner) -> None:
    done = runner.run("s2", "paper", "no such/id é", code=1)
    assert "HTTP 404" in done.err
    assert "/paper/no%20such/id%20%C3%A9?" in outside.asked[0]


def test_probes_print_what_s2_says(outside: Outside, runner: Runner) -> None:
    outside.hits["routing"] = [record("p1", "A paper on routing")]
    outside.papers["p1"] = record("p1", "A paper on routing")
    assert (
        "2025      10  A paper on routing" in runner.run("s2", "search", "routing").out
    )
    outside.hits["new"] = [{**record("p2", "Just out"), "citationCount": None}]
    assert "2025       0  Just out" in runner.run("s2", "search", "new").out
    _ = runner.run("s2", "search", "routing", "--limit", 3, "--year", "2019-")
    assert "&limit=3&" in outside.asked[-1]
    assert outside.asked[-1].endswith("&year=2019-")
    assert json.loads(runner.run("s2", "paper", "p1").out) == outside.papers["p1"]
