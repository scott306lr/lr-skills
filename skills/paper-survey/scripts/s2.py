#!/usr/bin/env python3
"""Semantic Scholar Graph API client — stdlib only, on-disk cache, backoff.

Key resolution order:
  1. $S2_API_KEY
  2. ~/.config/s2/api_key   (a bare key or a dotenv-style `S2_API_KEY=...` line;
                             whitespace-stripped; `check` rejects other debris)
  3. keyless (public endpoint; rate-limited past use for a survey, so `check`
     fails without a key)

Responses are cached under <cache_dir>/<sha1>.json keyed by method+url+body,
so re-runs never refetch. Delete the cache dir to force a refresh.

Rate: S2 gives a key 1 request per second across all endpoints and requires
exponential backoff on 429 (semanticscholar.org/product/api, read 2026-11).
Every request, from every process on this machine, takes its turn at one
gate file (RATE_FILE), and a 429 holds the gate shut for the backoff, so
concurrent scripts share the one budget and back off together.

Usable as a library (import s2) or a CLI for ad-hoc probing:
  python3 s2.py search "speculative decoding" --limit 5
  python3 s2.py paper 649def34f8be52c8b66281af98ae884c09aef38b
  python3 s2.py check          # verify there is a key and it returns 200
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterator, Optional

BASE = "https://api.semanticscholar.org/graph/v1"

# Fields we pull for every paper node. Kept in one place so the store schema
# and every fetch stay in sync.
PAPER_FIELDS = (
    "paperId,title,year,abstract,venue,publicationVenue,citationCount,"
    "referenceCount,influentialCitationCount,authors,externalIds,url,tldr"
)
# The /references and /citations endpoints reject `tldr` (400). Use a
# tldr-free set there; the abstract still comes through for Pass-1 triage.
LINKED_FIELDS = PAPER_FIELDS.replace(",tldr", "")


KEY_FILE = Path.home() / ".config" / "s2" / "api_key"
# Holds the time the next request may start; shared by every process.
RATE_FILE = Path.home() / ".cache" / "s2" / "next_request"
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{20,64}")


def key_source() -> str:
    """Where load_api_key() takes the key from, for error messages."""
    if (os.environ.get("S2_API_KEY") or "").strip():
        return "$S2_API_KEY"
    return str(KEY_FILE)


def load_api_key() -> Optional[str]:
    key = os.environ.get("S2_API_KEY")
    if key and key.strip():
        return key.strip()
    if KEY_FILE.is_file():
        k = _key_from_file_text(KEY_FILE.read_text())
        if k:
            return k
    return None


_ASSIGNMENT = re.compile(r"""^\s*(?:export\s+)?S2_API_KEY\s*=\s*(['"]?)(.*?)\1\s*$""", re.M)


def _key_from_file_text(text: str) -> str:
    """The key in a key file: a bare key, or a dotenv-style `[export ]S2_API_KEY=value`
    line (optionally quoted), so the same file can be sourced by a shell."""
    m = _ASSIGNMENT.search(text)
    return m.group(2).strip() if m else text.strip()


def key_problem(key: Optional[str]) -> Optional[str]:
    """Describe why a key cannot be valid, or None if its shape is plausible.
    S2 keys use letters, digits, '-' and '_'; anything else is usually paste debris
    (zsh's '%' no-newline marker, quotes, a trailing 'export ...')."""
    if not key or _KEY_SHAPE.fullmatch(key):
        return None
    bad = sorted({c for c in key if not (c.isalnum() or c in "-_")})
    if bad:
        return (f"key from {key_source()} contains non-alphanumeric character(s) "
                f"{', '.join(repr(c) for c in bad)}; S2 keys use only letters, digits, '-' and '_'")
    return f"key from {key_source()} has length {len(key)}; S2 keys are 20-64 characters"


class S2Error(RuntimeError):
    """A request S2 did not answer. `code` is the HTTP status, None when the
    retry budget ran out (rate limit, network)."""

    def __init__(self, msg: str, code: Optional[int] = None):
        super().__init__(msg)
        self.code = code


_ARXIV_REF = re.compile(
    r"(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/|arxiv:)?"
    r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?$", re.I)
_DOI_REF = re.compile(r"(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$", re.I)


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


def retry_wait(attempt: int, retry_after: Optional[str]) -> float:
    """Seconds to wait before retry `attempt` (0-based): what the server's
    Retry-After asks (seconds or an HTTP-date), else exponential backoff;
    either way between 2 and 60, so one request stays inside the retry budget."""
    asked = None
    if retry_after:
        try:
            asked = float(retry_after)
        except ValueError:
            try:
                asked = parsedate_to_datetime(retry_after).timestamp() - time.time()
            except (TypeError, ValueError):
                pass
    if asked is None or asked != asked:   # absent, unparseable or NaN
        asked = 2 ** (attempt + 1)
    return min(max(asked, 2), 60)


class S2:
    def __init__(self, cache_dir: Optional[Path] = None, delay: float = 1.1,
                 max_retries: int = 8, quiet: bool = False):
        self.key = load_api_key()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        # A key allows 1 req/s; be a hair slower. Eight attempts back off for
        # up to ~3 minutes in all: S2 was seen to 429 a keyed client for longer
        # than the half minute six attempts covered.
        self.delay = delay
        self.max_retries = max_retries
        self.quiet = quiet

    # -- low-level ---------------------------------------------------------
    def _cache_path(self, ckey: str) -> Optional[Path]:
        if not self.cache_dir:
            return None
        h = hashlib.sha1(ckey.encode()).hexdigest()
        return self.cache_dir / f"{h}.json"

    def _log(self, msg: str) -> None:
        if not self.quiet:
            print(msg, file=sys.stderr, flush=True)

    def _gate(self, hold: float = 0.0) -> None:
        """Take this request's turn at the shared gate: wait until the time in
        RATE_FILE, then move it `delay` on. With `hold`, wait for nothing and
        push the time at least `hold` seconds out instead (a 429's backoff),
        which every waiting process then sits through."""
        RATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(RATE_FILE, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)   # held while sleeping: one turn at a time
            f.seek(0)
            try:
                next_ok = float(f.read() or 0)
            except ValueError:
                next_ok = 0.0
            now = time.time()
            if hold:
                next_ok = max(next_ok, now + hold)
            else:
                # a time far ahead is a stale or foreign value, not a wait to honour
                wait = min(next_ok - now, 60 + self.delay)
                if wait > 0:
                    time.sleep(wait)
                next_ok = time.time() + self.delay
            f.seek(0)
            f.truncate()
            f.write(repr(next_ok))

    def _request(self, method: str, url: str, body: Optional[dict] = None,
                 use_cache: bool = True) -> dict:
        ckey = f"{method} {url} {json.dumps(body, sort_keys=True) if body else ''}"
        cp = self._cache_path(ckey) if use_cache else None
        if cp and cp.is_file():
            return json.loads(cp.read_text())

        data = json.dumps(body).encode() if body is not None else None

        for attempt in range(self.max_retries):
            self._gate()
            headers = {"Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if self.key:
                headers["x-api-key"] = self.key
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    payload = json.loads(resp.read().decode())
                if cp:
                    cp.write_text(json.dumps(payload))
                return payload
            except urllib.error.HTTPError as e:
                if e.code in (429, 503):
                    # hold the gate even after the last attempt: whoever asks
                    # next, this process or another, starts no sooner
                    backoff = retry_wait(attempt, (e.headers or {}).get("Retry-After"))
                    self._gate(hold=backoff)
                    self._log(f"  [{e.code}] rate-limited, next request in {backoff:g}s "
                              f"({attempt + 1}/{self.max_retries})")
                    continue
                detail = e.read().decode(errors="replace")[:200]
                if e.code == 403 and self.key:
                    hint = key_problem(self.key) or "re-issue or re-paste it"
                    raise S2Error(f"S2 rejected the API key from {key_source()} (403): {hint}",
                                  code=403) from e
                raise S2Error(f"HTTP {e.code} for {url}: {detail}", code=e.code) from e
            except urllib.error.URLError as e:
                backoff = retry_wait(attempt, None)
                self._gate(hold=backoff)
                self._log(f"  network error {e.reason!r}, next request in {backoff:g}s")
        raise S2Error(f"exhausted {self.max_retries} retries for {url}")

    def _get(self, path: str, params: dict, use_cache: bool = True) -> dict:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        return self._request("GET", f"{BASE}{path}?{qs}", use_cache=use_cache)

    # -- high-level --------------------------------------------------------
    def search(self, query: str, limit: int = 50, fields: str = PAPER_FIELDS,
               year: Optional[str] = None, offset: int = 0) -> list[dict]:
        """Relevance search. `year` accepts S2 ranges like '2019-' or '2018-2022'."""
        out: list[dict] = []
        remaining = limit
        while remaining > 0:
            page = min(remaining, 100)
            r = self._get("/paper/search", {
                "query": query, "limit": page, "offset": offset,
                "fields": fields, "year": year,
            })
            data = r.get("data") or []
            out.extend(data)
            offset += len(data)
            remaining -= len(data)
            if not r.get("next") or not data:
                break
        return out

    def paper(self, pid: str, fields: str = PAPER_FIELDS) -> dict:
        return self._get(f"/paper/{pid}", {"fields": fields})

    def lookup(self, ident: str, fields: str = PAPER_FIELDS) -> Optional[dict]:
        """The record for an arXiv id, DOI or S2 id (see paper_ref), or None
        when S2 has no such paper."""
        try:
            return self.paper(urllib.parse.quote(paper_ref(ident), safe=":/"), fields)
        except S2Error as e:
            if e.code == 404:
                return None
            raise

    def batch(self, ids: list[str], fields: str = PAPER_FIELDS) -> list[dict]:
        """Hydrate up to 500 ids per call. Returns records aligned to ids
        (None entries — unresolved ids — are dropped)."""
        out: list[dict] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            qs = urllib.parse.urlencode({"fields": fields})
            r = self._request("POST", f"{BASE}/paper/batch?{qs}", body={"ids": chunk})
            out.extend([p for p in (r or []) if p])
        return out

    def author_batch(self, ids: list[str],
                     fields: str = "name,affiliations,hIndex,paperCount,url") -> list[dict]:
        """Hydrate up to 1000 author ids per call (None entries dropped)."""
        out: list[dict] = []
        for i in range(0, len(ids), 1000):
            qs = urllib.parse.urlencode({"fields": fields})
            r = self._request("POST", f"{BASE}/author/batch?{qs}", body={"ids": ids[i:i + 1000]})
            out.extend([a for a in (r or []) if a])
        return out

    def match(self, title: str, fields: str = PAPER_FIELDS) -> Optional[dict]:
        """S2's single best title match, or None (S2 answers 404 for no match).
        Callers should still compare titles: the match is S2's guess."""
        try:
            r = self._get("/paper/search/match", {"query": title, "fields": fields})
        except S2Error:
            return None
        data = r.get("data") or []
        return data[0] if data and data[0].get("paperId") else None

    def _linked(self, pid: str, kind: str, inner: str, fields: str,
                limit: int) -> Iterator[dict]:
        """Paginate /references or /citations, yielding the inner paper dicts."""
        offset = 0
        got = 0
        while got < limit:
            page = min(limit - got, 1000)
            r = self._get(f"/paper/{pid}/{kind}",
                          {"fields": fields, "limit": page, "offset": offset})
            data = r.get("data") or []
            for row in data:
                p = row.get(inner)
                if p and p.get("paperId"):
                    yield p
            got += len(data)
            offset += len(data)
            if not r.get("next") or not data:
                break

    def references(self, pid: str, fields: str = LINKED_FIELDS,
                   limit: int = 1000) -> Iterator[dict]:
        """Papers THIS paper cites (backward)."""
        return self._linked(pid, "references", "citedPaper", fields, limit)

    def citations(self, pid: str, fields: str = LINKED_FIELDS,
                  limit: int = 1000) -> Iterator[dict]:
        """Papers that cite THIS paper (forward)."""
        return self._linked(pid, "citations", "citingPaper", fields, limit)


# -- CLI -------------------------------------------------------------------
def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Semantic Scholar probe")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("search")
    sp.add_argument("query")
    sp.add_argument("--limit", type=int, default=5)
    sp.add_argument("--year")
    pp = sub.add_parser("paper")
    pp.add_argument("id")
    sub.add_parser("check")
    args = ap.parse_args(argv)

    client = S2()  # no cache for probes
    if args.cmd == "check":
        problem = key_problem(client.key)
        if problem:
            # A malformed key always 403s; say what is wrong with it up front.
            print(f"FAIL: {problem}. Fix the key, then re-run check.", file=sys.stderr)
            return 1
        if not client.key:
            # A survey makes thousands of requests; the keyless pool answers
            # most of them 429.
            print(f"FAIL: no S2 API key. Put one in $S2_API_KEY or {KEY_FILE} "
                  f"(free: semanticscholar.org/product/api), then re-run check.",
                  file=sys.stderr)
            return 1
        try:
            r = client.search("attention is all you need", limit=1)
            if r:
                print(f"OK (with key): got {len(r)} result(s); "
                      f"e.g. {r[0].get('title')!r} ({r[0].get('year')})")
            else:
                print("OK (with key) but empty")
            return 0
        except S2Error as e:
            print(f"FAIL: {e}", file=sys.stderr)
            return 1
    if args.cmd == "search":
        for p in client.search(args.query, limit=args.limit, year=args.year):
            print(f"{p.get('year')}  {p.get('citationCount'):>6}  {p.get('title')}")
        return 0
    if args.cmd == "paper":
        print(json.dumps(client.paper(args.id), indent=2))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
