"""Live-check GitHub repos and Hugging Face models named in a survey: stars or
likes, last push or modification, archived, stale, renamed. Prints a markdown
table to paste into SUMMARY.md / web-sources.md.

  python3 repos.py owner/repo https://github.com/owner/other ...
  python3 repos.py --file repos.txt [--stale-days 365]
  python3 repos.py --from-notes DIR     # every repo link in the survey's notes
  python3 repos.py https://huggingface.co/Qwen/Qwen3.5-35B-A3B   # HF model

Uses $GITHUB_TOKEN, else the token of a logged-in gh CLI. With neither, or when
GitHub rejects the token, it allows 60 requests an hour. Every row carries the
check date, because stars and pushes are volatile facts.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, cast
from urllib.error import HTTPError

from folder import Survey, SurveyError
from world import NO_ANSWER, World, say, warn

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

_NAME = r"[A-Za-z0-9_.-]+"
_URL = re.compile(rf"https?://(?:github\.com|huggingface\.co)/{_NAME}/{_NAME}")
# Hugging Face keeps other things than models under names that look like an owner.
_NOT_MODELS = "datasets|spaces|papers|collections|docs|blog"
_MODEL = re.compile(rf"huggingface\.co/(?!(?:{_NOT_MODELS})/)({_NAME}/{_NAME})")
_TOKEN = re.compile(r"[!-~]+")
_REPO = re.compile(rf"(?:github\.com/)?({_NAME})/({_NAME}?)(?:\.git)?(?:[/#?].*)?$")
_NO_OWNERS = ("orgs", "topics", "search")
# What each site answers for a name it does not have. From GitHub, 401 is about the
# token.
_UNAUTHORIZED, _NOT_FOUND = 401, 404
_GITHUB_ABSENT = (_NOT_FOUND,)
_HUGGING_FACE_ABSENT = (_UNAUTHORIZED, _NOT_FOUND)


class _Answer(TypedDict, total=False):
    """What GitHub and Hugging Face say, of what is used here."""

    full_name: str
    stargazers_count: int
    pushed_at: str | None
    archived: bool
    likes: int
    downloads: int
    lastModified: str | None
    gated: bool | str


@dataclass(frozen=True)
class Row:
    """One line of the table, from what a site said about one name."""

    name: str
    url: str = ""
    liked: str = "—"
    updated: str = "—"
    archived: str = "—"
    notes: tuple[str, ...] = ()

    def markdown(self) -> str:
        name = f"[{self.name}]({self.url})" if self.url else self.name
        cells = (name, self.liked, self.updated, self.archived, "; ".join(self.notes))
        return f"| {' | '.join(cells)} |"


def _stale(updated: str, today: date, stale_days: int, event: str) -> list[str]:
    age = (today - date.fromisoformat(updated)).days if updated else 0
    return [f"**stale** ({age // 30} months since {event})"] * (age > stale_days)


def repo_row(repo: str, info: _Answer, stale_days: int, today: date) -> Row:
    stars = info.get("stargazers_count")
    pushed = (info.get("pushed_at") or "")[:10]
    name = info.get("full_name") or repo
    archived = info.get("archived", False)
    return Row(
        name=name,
        url=f"https://github.com/{name}",
        liked="—" if stars is None else f"{stars:,}",
        updated=pushed,
        archived="yes" if archived else "no",
        notes=(
            *(["**archived**"] if archived else []),
            *_stale(pushed, today, stale_days, "push"),
            *([f"moved to {name}"] if name.lower() != repo.lower() else []),
        ),
    )


def model_row(model: str, info: _Answer, stale_days: int, today: date) -> Row:
    modified = (info.get("lastModified") or "")[:10]
    return Row(
        name=f"HF {model}",
        url=f"https://huggingface.co/{model}",
        liked=f"{info.get('likes', 0):,} likes",
        updated=modified,
        archived="n/a",
        notes=(
            f"{info.get('downloads', 0):,} downloads/month",
            *_stale(modified, today, stale_days, "update"),
            *(["gated"] if info.get("gated") else []),
        ),
    )


def named(text: str) -> tuple[str, str] | None:
    """("model" or "repo", "owner/name") for a link or an owner/name, or None."""
    if "huggingface.co/" in text:
        model = _MODEL.search(text)
        return ("model", model.group(1)) if model else None
    repo = _REPO.search(text.strip().rstrip("/)].,;"))
    if not repo or repo.group(1) in _NO_OWNERS:
        return None
    return "repo", f"{repo.group(1)}/{repo.group(2)}"


def github_token(world: World) -> tuple[str, str]:
    """The token and where it came from. The token is "" when there is none."""
    token = world.env.get("GITHUB_TOKEN", "").strip()
    return (token, "$GITHUB_TOKEN") if token else (world.gh_token(), "gh")


def ask_github(world: World, token: str, source: str) -> Callable[[str], bytes]:
    """A function from the name of a repo to what GitHub says about it. It uses the
    token until GitHub rejects it, then none."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def ask(name: str) -> bytes:
        address = f"api.github.com/repos/{name}"
        try:
            return world.fetch(address, None, headers)
        except HTTPError as e:
            if e.code != _UNAUTHORIZED or not headers.pop("Authorization", None):
                raise
            warn(
                f"GitHub rejected the token from {source}: renew it. Going on",
                "without one, at 60 requests an hour.",
            )
        return world.fetch(address, None, headers)

    return ask


def look_up(
    ask: Callable[[str], bytes], name: str, absent: Collection[int]
) -> tuple[_Answer, str]:
    """What a site answers, and what went wrong ("" when nothing did). `absent`: the
    status codes that mean it has no such name."""
    try:
        answer = cast("_Answer", json.loads(ask(name)))
    except HTTPError as e:
        return {}, "not found" if e.code in absent else f"HTTP {e.code}"
    except NO_ANSWER as e:
        return {}, f"network: {e}"
    return answer, ""


class _Args(Protocol):
    repos: list[str]
    file: str | None
    from_notes: str | None
    stale_days: int


def main(argv: list[str], world: World) -> int:
    ap = argparse.ArgumentParser(description="live GitHub repo check for a survey")
    _ = ap.add_argument("repos", nargs="*", help="owner/repo or github.com URLs")
    _ = ap.add_argument("--file", help="one repo or URL per line")
    _ = ap.add_argument(
        "--from-notes", metavar="DIR", help="scan a survey's notes for repo links"
    )
    _ = ap.add_argument("--stale-days", type=int, default=365)
    args = cast("_Args", cast("object", ap.parse_args(argv)))

    texts = list(args.repos)
    if args.file:
        texts += Path(args.file).read_text(encoding="utf-8").splitlines()
    if args.from_notes:
        try:
            survey = Survey.open(Path(args.from_notes), world)
        except SurveyError as e:
            warn(str(e))
            return 1
        for path in sorted(survey.files.notes.glob("*.md")):
            links = _URL.finditer(path.read_text(encoding="utf-8"))
            texts += [link.group() for link in links]
    found: dict[tuple[str, str], str] = {}  # one row per name, however it is spelled
    for kind, name in filter(None, map(named, texts)):
        _ = found.setdefault((kind, name.lower()), name)
    if not found:
        warn("no repos given")
        return 1

    token = source = ""
    if any(kind == "repo" for kind, _ in found):
        token, source = github_token(world)
    if token and not _TOKEN.fullmatch(token):
        warn(
            f"the GitHub token from {source} holds a character that no token has:",
            "a space, a line break or one that is not ASCII. Set it again, or",
            "unset it.",
        )
        return 1
    github = ask_github(world, token, source)

    def hugging_face(name: str) -> bytes:
        return world.fetch(f"huggingface.co/api/models/{name}", None, {})

    today = date.fromisoformat(world.today())
    say(f"Checked live on {today} (stale = no push in {args.stale_days} days).\n")
    say("| Repo / model | Stars / likes | Last push / update | Archived | Note |")
    say("|---|---|---|---|---|")
    for (kind, _), name in sorted(found.items(), key=lambda item: item[0][0] != "repo"):
        if kind == "repo":
            info, problem = look_up(github, name, _GITHUB_ABSENT)
            row = repo_row(name, info, args.stale_days, today)
        else:
            info, problem = look_up(hugging_face, name, _HUGGING_FACE_ABSENT)
            row = model_row(name, info, args.stale_days, today)
        if problem:
            row = Row(row.name, notes=(f"**{problem}**",))
        say(row.markdown())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], World()))
