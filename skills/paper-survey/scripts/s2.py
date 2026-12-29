"""Semantic Scholar Graph API client: stdlib only, on-disk cache, backoff.

Key resolution order:
  1. $S2_API_KEY
  2. ~/.config/s2/api_key   (a bare key or a dotenv-style `S2_API_KEY=...` line;
                             whitespace-stripped)
  3. keyless (public endpoint; rate-limited past use for a survey, so `check`
     fails without a key)

Responses are cached under <cache_dir>/<sha1>.json keyed by method+url+body,
so re-runs never refetch. Delete the cache dir to force a refresh.

A key that cannot be right is never sent: the first answer that is not in the
cache fails with what is wrong with it. No message ever holds the key.

Rate: S2 gives a key 1 request per second across all endpoints and requires
exponential backoff on 429 (semanticscholar.org/product/api, read 2026-11).
Every request, from every process on this machine, takes its turn at one
gate file, and a 429 or a server error (5xx) holds the gate shut for the
backoff, so concurrent scripts share the one budget and back off together.

Usable as a library (import s2) or a CLI for ad-hoc probing:
  python3 s2.py search "speculative decoding" --limit 5
  python3 s2.py paper 649def34f8be52c8b66281af98ae884c09aef38b
  python3 s2.py check          # verify there is a key and it returns 200
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import re
import sys
import urllib.parse
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Protocol, TypedDict, cast
from urllib.error import HTTPError

from world import NO_ANSWER, World, save_text, say, warn

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

ADDRESS = "api.semanticscholar.org/graph/v1"

# Fields we pull for every paper node. Kept in one place so the store schema
# and every fetch stay in sync.
PAPER_FIELDS = (
    "paperId,title,year,abstract,venue,publicationVenue,citationCount,"
    "referenceCount,influentialCitationCount,authors,externalIds,url,tldr"
)
# The /references and /citations endpoints reject `tldr` (400). Use a
# tldr-free set there; the abstract still comes through for Pass-1 triage.
LINKED_FIELDS = PAPER_FIELDS.replace(",tldr", "")
AUTHOR_FIELDS = "name,affiliations,hIndex,paperCount,url"

# A key allows 1 request per second; be a hair slower.
TURN_SECONDS = 1.1
# Eight attempts back off for up to ~3 minutes in all: S2 was seen to 429 a keyed
# client for longer than the half minute six attempts covered.
MAX_TRIES = 8
LONGEST_BACKOFF = 60
MALFORMED, FORBIDDEN, NOT_FOUND = 400, 403, 404
BUSY = (429, 503)
SERVER_ERROR = 500  # and all above it


# The records S2 sends, named as it names them. A field nobody asked for is
# missing, so read any but paperId with .get().
class S2Author(TypedDict):
    authorId: str | None
    name: str | None


class S2Paper(TypedDict):
    paperId: str
    title: str | None
    year: int | None
    abstract: str | None
    venue: str | None
    citationCount: int | None
    referenceCount: int | None
    influentialCitationCount: int | None
    authors: list[S2Author] | None
    externalIds: dict[str, str] | None
    url: str | None
    tldr: dict[str, str] | None


class S2Profile(TypedDict):
    authorId: str | None
    name: str | None
    affiliations: list[str] | None
    hIndex: int | None
    paperCount: int | None
    url: str | None


class _SearchPage(TypedDict, total=False):
    data: list[S2Paper]
    next: int


class _LinkPage(TypedDict, total=False):
    data: list[dict[str, S2Paper | None]]
    next: int


class S2Error(RuntimeError):
    """A request without an answer. `code` is the HTTP status when S2 refused this one,
    and None when the next request would fare no better: the retry budget ran out
    (rate limit, network) or the key is wrong."""

    def __init__(self, msg: str, code: int | None = None) -> None:
        super().__init__(msg)
        self.code: int | None = code


# -- the key ---------------------------------------------------------------
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{20,64}")
_NOT_IN_A_KEY = re.compile(r"[^A-Za-z0-9_-]")
_ASSIGNMENT = re.compile(
    r"""^\s*(?:export\s+)?S2_API_KEY\s*=\s*(['"]?)(.*?)\1\s*$""", re.MULTILINE
)


def key_file(world: World) -> Path:
    return world.home / ".config" / "s2" / "api_key"


def load_api_key(world: World) -> tuple[str, str]:
    """The key and where it came from. The key is "" when there is none."""
    key = world.env.get("S2_API_KEY", "").strip()
    if key:
        return key, "$S2_API_KEY"
    path = key_file(world)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    # Either a bare key or a line a shell could source.
    line = _ASSIGNMENT.search(text)
    return (line.group(2) if line else text).strip(), str(path)


def key_problem(key: str, source: str) -> str | None:
    """Describe why a key cannot be valid, or None if its shape is plausible.
    S2 keys use letters, digits, '-' and '_'; anything else is usually paste debris
    (zsh's '%' no-newline marker, quotes, a trailing 'export ...')."""
    if not key or _KEY_SHAPE.fullmatch(key):
        return None
    bad = sorted({m.group() for m in _NOT_IN_A_KEY.finditer(key)})
    if bad:
        return (
            f"key from {source} contains the character(s) "
            f"{', '.join(repr(c) for c in bad)}; S2 keys use only letters a-z, "
            "digits, '-' and '_'"
        )
    return f"key from {source} has length {len(key)}; S2 keys are 20-64 characters"


# -- identifiers and waits -------------------------------------------------
_ARXIV_REF = re.compile(
    r"(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/|arxiv:)?"
    r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?$",
    re.IGNORECASE,
)
_DOI_REF = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$", re.IGNORECASE
)


def paper_ref(ident: str) -> str:
    """The id S2's paper endpoint takes for an arXiv id or URL ('2606.13705',
    'arXiv:2606.13705v2', 'hep-th/9901001', 'https://arxiv.org/abs/…'), a DOI
    or its URL ('10.1000/x', 'doi:10.1000/x', 'https://doi.org/10.1000/x'), or
    anything it already understands (a paperId, 'CorpusId:…', 'ACL:…')."""
    ident = ident.strip()
    m = _ARXIV_REF.match(ident)
    if m:
        return f"ARXIV:{m.group(1)}"
    m = _DOI_REF.match(ident)
    if m:
        return f"DOI:{m.group(1)}"
    return ident


def _seconds_asked(retry_after: str | None, now: float) -> float:
    """What a Retry-After header asks for, in either of its forms (seconds or an
    HTTP-date). NaN when it is absent or unreadable."""
    if not retry_after:
        return math.nan
    try:
        return float(retry_after)
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(retry_after).timestamp() - now
    except (TypeError, ValueError):
        return math.nan


def retry_wait(attempt: int, retry_after: str | None, now: float) -> float:
    """Seconds to wait before retry `attempt` (0-based): what the server's
    Retry-After asks, else exponential backoff; either way between 2 and 60, so
    one request stays inside the retry budget."""
    asked = _seconds_asked(retry_after, now)
    if math.isnan(asked):
        asked = 2 ** (attempt + 1)
    return min(max(asked, 2), LONGEST_BACKOFF)


def _cached_answer(path: Path) -> object | None:
    """The answer kept there, or None when there is none or only half of one, as a
    run that was killed could once leave behind."""
    try:
        return cast("object", json.loads(path.read_text(encoding="utf-8")))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return None


# -- the client ------------------------------------------------------------
class S2:
    def __init__(
        self, world: World, cache_dir: Path | None = None, tries: int = MAX_TRIES
    ) -> None:
        """Without a `cache_dir` nothing is kept. `tries` is how often a request is
        sent before it counts as unanswered; the wait doubles each time."""
        self._tries: int = tries
        self._world: World = world
        self._cache_dir: Path | None = cache_dir
        self._key: str
        self._key_source: str
        self._key, self._key_source = load_api_key(world)

    def _at_gate(self, hold: float = 0.0) -> None:
        """Take this request's turn at the shared gate: wait until the time in
        the gate file, then move it one turn on. With `hold`, wait for nothing and
        push the time at least `hold` seconds out instead (a 429's backoff),
        which every waiting process then sits through."""
        gate = self._world.home / ".cache" / "s2" / "next_request"
        gate.parent.mkdir(parents=True, exist_ok=True)
        with gate.open("a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # held while waiting: one turn at a time
            _ = f.seek(0)
            try:
                next_ok = float(f.read() or 0)
            except ValueError:
                next_ok = 0.0
            now = self._world.now()
            if hold:
                next_ok = max(next_ok, now + hold)
            else:
                # a time far ahead is a stale or foreign value, not a wait to honour
                wait = min(next_ok - now, LONGEST_BACKOFF + TURN_SECONDS)
                if wait > 0:
                    self._world.wait(wait)
                next_ok = self._world.now() + TURN_SECONDS
            _ = f.seek(0)
            _ = f.truncate()
            _ = f.write(repr(next_ok))

    def _refusal(self, e: HTTPError, address: str) -> S2Error:
        """The error for an answer that no retry will change."""
        if e.code == FORBIDDEN and self._key:
            msg = (
                f"S2 rejected the API key from {self._key_source} (403): "
                "re-issue or re-paste it"
            )
            return S2Error(msg)
        msg = f"HTTP {e.code} for https://{address}"
        with contextlib.suppress(*NO_ANSWER):  # its text may be cut off
            msg += f": {e.read().decode(errors='replace')[:200]}"
        return S2Error(msg, code=e.code)

    def _request(
        self, path: str, params: Mapping[str, str | int], body: object = None
    ) -> object:
        """S2's answer, from the cache when it has given one before."""
        address = f"{ADDRESS}{path}?{urllib.parse.urlencode(params)}"
        cached = None
        if self._cache_dir:
            sent = json.dumps(body, sort_keys=True) if body else ""
            request = f"{'POST' if body else 'GET'} https://{address} {sent}"
            name = hashlib.sha1(request.encode(), usedforsecurity=False).hexdigest()
            cached = self._cache_dir / f"{name}.json"
            answer = _cached_answer(cached)
            if answer is not None:
                return answer

        problem = key_problem(self._key, self._key_source)
        if problem:
            msg = f"{problem}. Fix the key, then re-run."
            raise S2Error(msg)
        data = json.dumps(body).encode() if body else None
        headers = {"Accept": "application/json"}
        if data:
            headers["Content-Type"] = "application/json"
        if self._key:
            headers["x-api-key"] = self._key
        for attempt in range(self._tries):
            self._at_gate()
            now = self._world.now()
            try:
                text = self._world.fetch(address, data, headers).decode()
                answer = cast("object", json.loads(text))
            except HTTPError as e:
                if e.code not in BUSY and e.code < SERVER_ERROR:
                    raise self._refusal(e, address) from e
                what = "rate-limited" if e.code in BUSY else "server error"
                trouble = f"[{e.code}] {what}"
                backoff = retry_wait(attempt, e.headers.get("Retry-After"), now)
            except NO_ANSWER as e:
                trouble = f"network error {e!r}"
                backoff = retry_wait(attempt, None, now)
            else:
                if cached:
                    save_text(cached, text)
                return answer
            # hold the gate even after the last attempt: whoever asks next, this
            # process or another, starts no sooner
            self._at_gate(hold=backoff)
            warn(
                f"  {trouble}, next request in {backoff:g}s",
                f"({attempt + 1}/{self._tries})",
            )
        msg = f"exhausted {self._tries} retries for https://{address}"
        raise S2Error(msg)

    def search(self, query: str, limit: int, year: str | None = None) -> list[S2Paper]:
        """Relevance search. `year` accepts S2 ranges like '2019-' or '2018-2022'."""
        out: list[S2Paper] = []
        while len(out) < limit:
            params: dict[str, str | int] = {
                "query": query,
                "limit": min(limit - len(out), 100),
                "offset": len(out),
                "fields": PAPER_FIELDS,
            }
            if year:
                params["year"] = year
            page = cast("_SearchPage", self._request("/paper/search", params))
            data = page.get("data") or []
            out.extend(data)
            if not page.get("next") or not data:
                break
        return out

    def paper(self, pid: str) -> S2Paper:
        path = f"/paper/{urllib.parse.quote(pid, safe=':/')}"
        answer = self._request(path, {"fields": PAPER_FIELDS})
        return cast("S2Paper", answer)

    def lookup(self, ident: str) -> S2Paper | None:
        """The record for an arXiv id, DOI or S2 id (see paper_ref), or None
        when S2 has no such paper."""
        try:
            return self.paper(paper_ref(ident))
        except S2Error as e:
            if e.code == NOT_FOUND:
                return None
            raise

    def _batch(
        self, path: str, ids: Sequence[str], fields: str, size: int
    ) -> Iterator[object]:
        """POST ids `size` at a time, yielding a record per id S2 knows."""
        for i in range(0, len(ids), size):
            body = {"ids": ids[i : i + size]}
            try:
                answer = self._request(path, {"fields": fields}, body)
            except S2Error as e:
                if e.code != MALFORMED:
                    raise
                # Of what we send only the ids vary, so S2 can make nothing of them,
                # and will not the next time.
                warn(f"  S2 took none of {len(body['ids'])} id(s): {e}")
                continue
            yield from filter(None, cast("list[object]", answer or []))

    def batch(self, ids: Sequence[str], fields: str = PAPER_FIELDS) -> list[S2Paper]:
        """Records for many papers at once; ids S2 does not know are dropped."""
        return cast(
            "list[S2Paper]", list(self._batch("/paper/batch", ids, fields, 500))
        )

    def author_batch(self, ids: Sequence[str]) -> list[S2Profile]:
        """Profiles for many author ids at once; unknown ids are dropped."""
        return cast(
            "list[S2Profile]",
            list(self._batch("/author/batch", ids, AUTHOR_FIELDS, 1000)),
        )

    def match(self, title: str) -> S2Paper | None:
        """S2's single best title match, or None (S2 answers 404 for no match, and
        400 for a title it cannot search). Callers should still compare titles: the
        match is S2's guess."""
        params = {"query": title, "fields": PAPER_FIELDS}
        try:
            page = cast("_SearchPage", self._request("/paper/search/match", params))
        except S2Error as e:
            if e.code in (MALFORMED, NOT_FOUND):
                return None
            raise
        data = page.get("data") or []
        return data[0] if data and data[0].get("paperId") else None

    def _linked(self, path: str, inner: str, limit: int) -> Iterator[S2Paper]:
        """Page through /references or /citations, yielding the inner papers: none
        when S2 no longer has the paper."""
        got = 0
        while got < limit:
            params: dict[str, str | int] = {
                "fields": LINKED_FIELDS,
                "limit": min(limit - got, 1000),
                "offset": got,
            }
            try:
                page = cast("_LinkPage", self._request(path, params))
            except S2Error as e:
                if e.code != NOT_FOUND:
                    raise
                warn(f"  S2 has no such paper: {e}")
                return
            data = page.get("data") or []
            for row in data:
                p = row.get(inner)
                if p and p.get("paperId"):
                    yield p
            got += len(data)
            if not page.get("next") or not data:
                break

    def references(self, pid: str, limit: int = 1000) -> Iterator[S2Paper]:
        """Papers THIS paper cites (backward)."""
        return self._linked(f"/paper/{pid}/references", "citedPaper", limit)

    def citations(self, pid: str, limit: int = 1000) -> Iterator[S2Paper]:
        """Papers that cite THIS paper (forward)."""
        return self._linked(f"/paper/{pid}/citations", "citingPaper", limit)


def cached_records(cache_dir: Path) -> Iterator[S2Paper | S2Profile]:
    """Every record of a paper and every profile of an author in the answers cached
    there, whatever request brought it. The same one may come up more than once, with
    different fields."""
    for path in sorted(cache_dir.glob("*.json")):
        answer = _cached_answer(path)
        rows = [answer]
        if isinstance(answer, list):
            rows = cast("list[object]", answer)
        elif isinstance(answer, dict) and "paperId" not in answer:
            page = cast("dict[str, object]", answer)
            rows = cast("list[object]", page.get("data") or [])
        links = [cast("dict[str, S2Paper]", r) for r in rows if isinstance(r, dict)]
        for link in links:
            itself = cast("S2Paper", cast("object", link))
            for record in (itself, link.get("citedPaper"), link.get("citingPaper")):
                if record and (record.get("paperId") or "authorId" in record):
                    yield record


# -- CLI -------------------------------------------------------------------
def check(world: World) -> int:
    """Say whether S2 accepts the key, and if not, why."""
    key, _ = load_api_key(world)
    if not key:
        # A survey makes thousands of requests; the keyless pool answers
        # most of them 429.
        warn(
            f"FAIL: no S2 API key. Put one in $S2_API_KEY or {key_file(world)}",
            "(free: semanticscholar.org/product/api), then re-run check.",
        )
        return 1
    try:
        found = S2(world).search("attention is all you need", limit=1)
    except S2Error as e:
        warn(f"FAIL: {e}")
        return 1
    if found:
        say(
            f"OK (with key): got {len(found)} result(s);",
            f"e.g. {found[0].get('title')!r} ({found[0].get('year')})",
        )
    else:
        say("OK (with key) but empty")
    return 0


class _Args(Protocol):
    cmd: str
    query: str
    limit: int
    year: str | None
    id: str


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="Semantic Scholar probe")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("search")
    _ = sp.add_argument("query")
    _ = sp.add_argument("--limit", type=int, default=5)
    _ = sp.add_argument("--year")
    pp = sub.add_parser("paper")
    _ = pp.add_argument("id")
    _ = sub.add_parser("check")
    args = cast("_Args", cast("object", ap.parse_args(argv)))

    if args.cmd == "check":
        return check(world)
    client = S2(world)  # no cache for probes
    try:
        if args.cmd == "search":
            for p in client.search(args.query, limit=args.limit, year=args.year):
                cites = p.get("citationCount") or 0
                say(f"{p.get('year')}  {cites:>6}  {p.get('title')}")
        else:
            say(json.dumps(client.paper(args.id), indent=2))
    except S2Error as e:
        warn(f"FAIL: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
