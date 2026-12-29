"""Live facts about GitHub repos and Hugging Face models: stars or likes, last push or
modification, archived, stale, renamed. They come as a markdown table to paste into a
note or a report, with the date of the check, because such facts change.

Uses $GITHUB_TOKEN, else the token of a logged-in gh CLI. With neither, or when
GitHub rejects the token, it allows 60 requests an hour.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, TypedDict, cast
from urllib.error import HTTPError

from paper_survey.folder import SurveyError
from paper_survey.world import NO_ANSWER, World, say, warn

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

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


def _stale(updated: str, today: date, event: str) -> list[str]:
    age = (today - date.fromisoformat(updated)).days if updated else 0
    return [f"**stale** ({age // 30} months since {event})"] * (age > _STALE_DAYS)


def _repo_row(repo: str, info: _Answer, today: date) -> Row:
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
            *_stale(pushed, today, "push"),
            *([f"moved to {name}"] if name.lower() != repo.lower() else []),
        ),
    )


def _model_row(model: str, info: _Answer, today: date) -> Row:
    modified = (info.get("lastModified") or "")[:10]
    return Row(
        name=f"HF {model}",
        url=f"https://huggingface.co/{model}",
        liked=f"{info.get('likes', 0):,} likes",
        updated=modified,
        archived="n/a",
        notes=(
            f"{info.get('downloads', 0):,} downloads/month",
            *_stale(modified, today, "update"),
            *(["gated"] if info.get("gated") else []),
        ),
    )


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
    """Print the table for repos and models, given by link or as owner/name."""
    found: dict[tuple[str, str], str] = {}  # one row per name, however it is spelled
    for text in given:
        name = named(text)
        if not name:
            msg = f"{text!r} is no GitHub repo or Hugging Face model"
            raise SurveyError(msg)
        _ = found.setdefault((name[0], name[1].lower()), name[1])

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
    say(f"Checked live on {today} (stale = no push in {_STALE_DAYS} days).\n")
    say("| Repo / model | Stars / likes | Last push / update | Archived | Note |")
    say("|---|---|---|---|---|")
    for (kind, _), name in sorted(found.items(), key=lambda item: item[0][0] != "repo"):
        if kind == "repo":
            info, problem = look_up(github, name, _GITHUB_ABSENT)
            row = _repo_row(name, info, today)
        else:
            info, problem = look_up(hugging_face, name, _HUGGING_FACE_ABSENT)
            row = _model_row(name, info, today)
        if problem:
            row = Row(row.name, notes=(f"**{problem}**",))
        say(row.markdown())
    return 0
