"""Live facts about GitHub repos and Hugging Face models: stars or likes, last push or
modification, archived, stale, renamed. Each comes as one line of markdown that can
stand alone, as the answer in a note or in the list of a report, with the date of the
check, because such facts change.

Uses $GITHUB_TOKEN, else the token of a logged-in gh CLI. With neither, or when
GitHub rejects the token, it allows 60 requests an hour.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import TYPE_CHECKING, TypedDict, cast
from urllib.error import HTTPError

from paper_survey.folder import SurveyError
from paper_survey.world import NO_ANSWER, World, say, warn

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

_NAME = r"[A-Za-z0-9_.-]+"
_OWNER = r"[A-Za-z0-9_-]+"  # on GitHub, where a dot is a sign of another site's address
_GITHUB = r"(?:https?://)?(?:www\.)?github\.com/|git@github\.com:"
# Hugging Face keeps other things than models under names that look like an owner.
_NOT_MODELS = "datasets|spaces|papers|collections|docs|blog"
_MODEL = re.compile(rf"huggingface\.co/(?!(?:{_NOT_MODELS})/)({_NAME}/{_NAME})")
_TOKEN = re.compile(r"[!-~]+")
_REPO = re.compile(rf"(?:{_GITHUB})?({_OWNER})/({_NAME}?)(?:\.git)?(?:[/#?].*)?")
_NO_OWNERS = ("orgs", "topics", "search")
# What each site answers for a name it does not have. From GitHub, 401 is about the
# token.
_UNAUTHORIZED, _NOT_FOUND = 401, 404
_STALE_DAYS = 365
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


def _line(name: str, facts: Sequence[str], today: date) -> str:
    return f"{name}: {', '.join(facts) or 'found'} (checked {today})"


def _changed(event: str, updated: str, today: date) -> list[str]:
    """When it last changed, and whether that is long ago."""
    if not updated:
        return []
    age = (today - date.fromisoformat(updated)).days
    stale = f"**stale** ({age // 30} months since {event})"
    return [f"last {event} {updated}", *([stale] if age > _STALE_DAYS else [])]


def _repo_line(repo: str, info: _Answer, today: date) -> str:
    stars = info.get("stargazers_count")
    name = info.get("full_name") or repo
    facts = [
        *([] if stars is None else [f"{stars:,} stars"]),
        *_changed("push", (info.get("pushed_at") or "")[:10], today),
        *(["**archived**"] if info.get("archived") else []),
        *([f"moved here from {repo}"] if name.lower() != repo.lower() else []),
    ]
    return _line(f"[{name}](https://github.com/{name})", facts, today)


def _model_line(model: str, info: _Answer, today: date) -> str:
    likes, downloads = info.get("likes"), info.get("downloads")
    facts = [
        *([] if likes is None else [f"{likes:,} likes"]),
        *([] if downloads is None else [f"{downloads:,} downloads a month"]),
        *_changed("update", (info.get("lastModified") or "")[:10], today),
        *(["gated"] if info.get("gated") else []),
    ]
    return _line(f"[HF {model}](https://huggingface.co/{model})", facts, today)


def named(text: str) -> tuple[str, str] | None:
    """("model" or "repo", "owner/name") for a link or an owner/name, or None."""
    if "huggingface.co/" in text:
        model = _MODEL.search(text)
        return ("model", model.group(1)) if model else None
    repo = _REPO.fullmatch(text.strip().rstrip("/)].,;"))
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


def repos(world: World, given: Iterable[str]) -> int:
    """Print a line for each repo and model, given by link or as owner/name. What is
    neither is reported and does not keep the others from being asked for."""
    found: dict[tuple[str, str], str] = {}  # one line per name, however it is spelled
    refused: list[str] = []
    for text in given:
        name = named(text)
        if name:
            _ = found.setdefault((name[0], name[1].lower()), name[1])
        else:
            refused.append(f"{text!r} is no GitHub repo or Hugging Face model")

    token = source = ""
    if any(kind == "repo" for kind, _ in found):
        token, source = github_token(world)
    if token and not _TOKEN.fullmatch(token):
        msg = (
            f"the GitHub token from {source} holds a character that no token has: a "
            "space, a line break or one that is not ASCII. Set it again, or unset it."
        )
        raise SurveyError(msg)
    github = ask_github(world, token, source)

    def hugging_face(name: str) -> bytes:
        return world.fetch(f"huggingface.co/api/models/{name}", None, {})

    today = date.fromisoformat(world.today())
    for (kind, _), name in sorted(found.items(), key=lambda item: item[0][0] != "repo"):
        if kind == "repo":
            info, problem = look_up(github, name, _GITHUB_ABSENT)
            line = _repo_line(name, info, today)
        else:
            info, problem = look_up(hugging_face, name, _HUGGING_FACE_ABSENT)
            line = _model_line(name, info, today)
        if problem:
            site = "" if kind == "repo" else "HF "
            line = _line(f"{site}{name}", [f"**{problem}**"], today)
        say(line)
    for problem in refused:
        warn(problem)
    return 1 if refused else 0
