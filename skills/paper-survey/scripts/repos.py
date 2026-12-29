#!/usr/bin/env python3
"""Live-check GitHub repos and Hugging Face models named in a survey: stars or
likes, last push or modification, archived, stale, renamed. Prints a markdown
table to paste into SUMMARY.md / web-sources.md.

  python3 repos.py owner/repo https://github.com/owner/other ...
  python3 repos.py --file repos.txt [--stale-days 365]
  python3 repos.py --from-notes DIR     # every github.com link in DIR/notes/*.md
  python3 repos.py https://huggingface.co/Qwen/Qwen3.5-35B-A3B   # HF model: likes, downloads, modified

Uses `gh api` when the gh CLI is installed and authenticated, else the public
REST API (set $GITHUB_TOKEN to lift its 60-requests/hour limit). Every row
carries the check date, because stars and pushes are volatile facts.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

_SLUG = re.compile(r"(?:github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/#?].*)?$")
_URL = re.compile(r"https?://(?:github\.com|huggingface\.co)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_HF = re.compile(r"huggingface\.co/(?!datasets/|spaces/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


def hf_fetch(model: str) -> dict:
    """HF model metadata via the public API, or {"error": ...}."""
    req = urllib.request.Request(f"https://huggingface.co/api/models/{model}")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": "not found" if e.code in (401, 404) else f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        return {"error": f"network: {e.reason}"}


def hf_row(model: str, info: dict, stale_days: int, today: str) -> str:
    if "error" in info:
        return f"| HF {model} | — | — | — | **{info['error']}** |"
    mod = (info.get("lastModified") or "")[:10]
    notes = [f"{info.get('downloads', 0):,} downloads/month"]
    if mod:
        age = (time.mktime(time.strptime(today, "%Y-%m-%d"))
               - time.mktime(time.strptime(mod, "%Y-%m-%d"))) / 86400
        if age > stale_days:
            notes.append(f"**stale** ({int(age // 30)} months since update)")
    if info.get("gated"):
        notes.append("gated")
    return (f"| [HF {model}](https://huggingface.co/{model}) | {info.get('likes', 0):,} likes | "
            f"{mod} | n/a | {'; '.join(notes)} |")


def slug(token: str) -> str | None:
    m = _SLUG.search(token.strip().rstrip("/)].,;"))
    if not m or m.group(1) in ("orgs", "topics", "search"):
        return None
    return f"{m.group(1)}/{m.group(2)}"


def fetch(repo: str) -> dict:
    """Repo metadata, or {"error": ...}."""
    if shutil.which("gh"):
        r = subprocess.run(["gh", "api", f"repos/{repo}"], capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout)
        if "Not Found" in r.stderr:
            return {"error": "not found"}
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}",
                                 headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": "not found" if e.code == 404 else f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        return {"error": f"network: {e.reason}"}


def row(repo: str, info: dict, stale_days: int, today: str) -> str:
    if "error" in info:
        return f"| {repo} | — | — | — | **{info['error']}** |"
    pushed = (info.get("pushed_at") or "")[:10]
    notes = []
    if info.get("archived"):
        notes.append("**archived**")
    if pushed:
        age = (time.mktime(time.strptime(today, "%Y-%m-%d"))
               - time.mktime(time.strptime(pushed, "%Y-%m-%d"))) / 86400
        if age > stale_days:
            notes.append(f"**stale** ({int(age // 30)} months since push)")
    full = info.get("full_name") or repo
    if full.lower() != repo.lower():
        notes.append(f"moved to {full}")
    return (f"| [{full}](https://github.com/{full}) | {info.get('stargazers_count', '?'):,} | "
            f"{pushed} | {'yes' if info.get('archived') else 'no'} | {'; '.join(notes)} |")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="live GitHub repo check for a survey")
    ap.add_argument("repos", nargs="*", help="owner/repo or github.com URLs")
    ap.add_argument("--file", help="one repo or URL per line")
    ap.add_argument("--from-notes", metavar="DIR", help="scan DIR/notes/*.md for github.com links")
    ap.add_argument("--stale-days", type=int, default=365)
    args = ap.parse_args(argv)

    tokens = list(args.repos)
    if args.file:
        tokens += [ln for ln in Path(args.file).read_text().splitlines() if ln.strip()]
    if args.from_notes:
        for fp in sorted((Path(args.from_notes) / "notes").glob("*.md")):
            tokens += _URL.findall(fp.read_text())
    repos, models, seen = [], [], set()
    for t in tokens:
        m = _HF.search(t)
        s = None if m else slug(t)
        key = ("hf:" + m.group(1)) if m else s
        if key and key.lower() not in seen:
            seen.add(key.lower())
            (models if m else repos).append(m.group(1) if m else s)
    if not repos and not models:
        print("no repos given", file=sys.stderr)
        return 1
    today = time.strftime("%Y-%m-%d")
    print(f"Checked live on {today} (stale = no push in {args.stale_days} days).\n")
    print("| Repo / model | Stars / likes | Last push / update | Archived | Note |")
    print("|---|---|---|---|---|")
    for r in repos:
        print(row(r, fetch(r), args.stale_days, today))
    for m in models:
        print(hf_row(m, hf_fetch(m), args.stale_days, today))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
