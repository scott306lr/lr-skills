"""What a survey asks, and so what its papers are judged against: the part of meta.json
that a person writes with `init`, and what became of it.

A grade is given for the question, scope, target and criteria of the day, which together
are the frame. When they change it stays, but it is in doubt, and so is all else that
rests on them. So each frame that a grade was given for stays on record, and whatever
rests on one keeps its place in `Frames`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.dates import years_in

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping


@dataclass(frozen=True)
class Thread:
    name: str
    sub: str = ""


@dataclass(frozen=True)
class Facet:
    values: tuple[str, ...]
    rule: str = ""  # how a reader picks the value


@dataclass(frozen=True)
class Years:
    """From when to when papers belong in the survey. None is no limit on that side."""

    first: int | None = None
    last: int | None = None

    @classmethod
    def read(cls, text: str) -> Years:
        """Years as S2 has them: 2019-, -2022, 2018-2022 or 2020, and "" for no limit.
        Raises ValueError for anything else."""
        first, dash, last = (part.strip() for part in text.partition("-"))
        if odd := [year for year in (first, last) if not re.fullmatch(r"\d{4}|", year)]:
            msg = f"{odd[0]!r} is no year"
            raise ValueError(msg)
        limits = [int(year) if year else None for year in (first, last)]
        years = cls(*limits) if dash else cls(limits[0], limits[0])
        if years.first and years.last and years.first > years.last:
            msg = f"{years.first} is after {years.last}"
            raise ValueError(msg)
        return years

    @property
    def text(self) -> str:
        """What `read` takes for these."""
        if self.first and self.first == self.last:
            return str(self.first)
        if self == Years():
            return ""
        return f"{self.first or ''}-{self.last or ''}"

    def __contains__(self, year: int | None) -> bool:
        """Whether a paper of this year may belong. One without a year may."""
        return year is None or (self.first or year) <= year <= (self.last or year)

    def take(self, dates: Iterable[str]) -> bool:
        """Whether a work with these dates may belong. One of them is enough, as a
        preprint and what came of it are often a year apart."""
        return any(year in self for year in years_in(dates) or (None,))


@dataclass(frozen=True)
class Config:
    """What the survey is about and what its deep reads record."""

    question: str = ""
    scope: str = ""  # what belongs in the survey and what does not
    years: Years = Years()
    target: str = ""  # the system or experiment the survey serves
    criteria: tuple[str, ...] = ()  # what makes a paper matter to the user
    # name -> what to answer
    fields: Mapping[str, str] = field(default_factory=dict[str, str])
    facets: Mapping[str, Facet] = field(default_factory=dict[str, Facet])
    threads: Mapping[str, Thread] = field(default_factory=dict[str, Thread])

    @property
    def aims(self) -> list[tuple[str, str]]:
        """What to judge a paper against, each line with its name. The years are none of
        it: the program goes by them, and no grade is in doubt when they change."""
        lines = [("question", self.question)]
        lines += [("scope", self.scope), ("target", self.target)]
        lines += [("criterion", criterion) for criterion in self.criteria]
        return [(name, " ".join(text.split())) for name, text in lines if text]

    def no_thread(self, tid: str) -> str:
        """The problem with a thread the survey does not have; "" with one it has."""
        if tid in self.threads:
            return ""
        has = ", ".join(self.threads) or "none"
        return f"no thread {tid!r}: the survey has {has}, so define it first"


@dataclass(frozen=True)
class FrameChange:
    """A change of what papers are judged against, made after some had a grade."""

    date: str
    parts: tuple[str, ...]  # of question, scope, target and criteria
    older_grades: int  # that are from before it, now
    in_doubt: int  # how many of these are to be given again


# -- as meta.json has it -------------------------------------------------------------
class _Frame(TypedDict):
    """What papers were judged against for a time."""

    date: str  # since when, but for the first
    aims: list[list[str]]  # as in `Config.aims`, sorted
    # A number that it shares with those that mean the same: a grade given for one of
    # them holds for all.
    means: int
    is_used: bool  # someone or a rule gave a grade for it


class _Thread(TypedDict, total=False):
    name: str
    sub: str


class _Meta(TypedDict, total=False):
    question: str
    scope: str
    years: str  # as `Years.read` takes them
    target: str
    criteria: list[str]
    fields: list[dict[str, str]]
    facets: dict[str, list[str]]
    facet_rules: dict[str, str]
    threads: dict[str, _Thread]
    # The last one is what counts now. There are none until the first change after a
    # grade.
    frames: list[_Frame]


def _part_of(meta: dict[str, object]) -> _Meta:
    return cast("_Meta", cast("object", meta))


def config_in(meta: dict[str, object]) -> Config:
    """What this meta.json asks."""
    m = _part_of(meta)
    rules = m.get("facet_rules") or {}
    return Config(
        question=m.get("question") or "",
        scope=m.get("scope") or "",
        years=Years.read(m.get("years") or ""),
        target=m.get("target") or "",
        criteria=tuple(m.get("criteria") or ()),
        fields={f["name"]: f.get("help") or "" for f in m.get("fields") or []},
        facets={
            name: Facet(tuple(values), rules.get(name) or "")
            for name, values in (m.get("facets") or {}).items()
        },
        threads={
            tid: Thread(t.get("name") or tid, t.get("sub") or "")
            for tid, t in (m.get("threads") or {}).items()
        },
    )


def put_config(meta: dict[str, object], config: Config) -> None:
    """Record what `config` changes, and leave the rest as it is written: a key that
    is not there, and one that nobody here knows."""
    m, was = _part_of(meta), config_in(meta)
    if "question" not in m or config.question != was.question:
        m["question"] = config.question
    if config.scope != was.scope:
        m["scope"] = config.scope
    if config.years != was.years:
        m["years"] = config.years.text
    if config.target != was.target:
        m["target"] = config.target
    if config.criteria != was.criteria:
        m["criteria"] = list(config.criteria)
    if [*config.fields.items()] != [*was.fields.items()]:
        rows = {f["name"]: f for f in m.get("fields") or []}
        m["fields"] = [
            {**rows.get(name, {}), "name": name, "help": help_text}
            for name, help_text in config.fields.items()
        ]
    if config.facets != was.facets:
        m["facets"] = {n: list(f.values) for n, f in config.facets.items()}
        rules = dict(m.get("facet_rules") or {})
        for name, facet in config.facets.items():
            if facet.rule or name in rules:
                rules[name] = facet.rule
        if rules:
            m["facet_rules"] = rules
    if config.threads != was.threads:
        old = m.get("threads") or {}
        m["threads"] = {
            tid: old[tid] if t == was.threads.get(tid) else _thread_row(t, old.get(tid))
            for tid, t in config.threads.items()
        }


def _thread_row(t: Thread, old: _Thread | None) -> _Thread:
    return {**(old or {}), "name": t.name, "sub": t.sub}


def _as_said(config: Config) -> list[list[str]]:
    """What papers are judged against, the same in whatever order the criteria are."""
    return sorted([name, text] for name, text in config.aims)


def _parts(was: _Frame, now: _Frame) -> tuple[str, ...]:
    """What of question, scope, target and criteria is not the same in both."""
    old, new = was["aims"], now["aims"]
    lines = [line for line in old if line not in new]
    lines += [line for line in new if line not in old]
    changed = {"criteria" if name == "criterion" else name for name, _ in lines}
    parts = ("question", "scope", "target", "criteria")
    return tuple(part for part in parts if part in changed)


class Frames:
    """What papers were judged against, one after the other, in a meta.json. A place in
    it is a number to note beside what goes by the frame of the day."""

    def __init__(self, meta: dict[str, object]) -> None:
        self._meta: _Meta = _part_of(meta)

    @property
    def _all(self) -> list[_Frame]:
        return self._meta.get("frames") or []

    @property
    def now(self) -> int:
        """The place of what papers are judged against now."""
        return max(0, len(self._all) - 1)

    def holds(self, place: int) -> bool:
        """Whether what was judged by the frame in this place still counts."""
        frames = self._all
        return not frames or frames[place]["means"] == frames[-1]["means"]

    def note_grade(self) -> None:
        """Note that someone or a rule gave a grade for the present one."""
        if frames := self._all:
            frames[-1]["is_used"] = True

    def note_change(
        self, was: Config, now: Config, date: str, *, reworded: bool
    ) -> None:
        """Put on record that papers are judged against something else from now on, when
        some have a grade already. What comes back means what it did before. `reworded`
        says that it means the same as what it takes the place of."""
        aims = _as_said(now)
        if aims == _as_said(was):
            return
        first: _Frame = {
            "date": "",
            "aims": _as_said(was),
            "means": 0,
            "is_used": True,
        }
        frames = self._meta.setdefault("frames", [first])
        before = next((f["means"] for f in frames if f["aims"] == aims), None)
        means = 1 + max(f["means"] for f in frames) if before is None else before
        if reworded:
            means = frames[-1]["means"]
            for frame in frames:
                if frame["means"] == before:
                    frame["means"] = means
        frames.append({"date": date, "aims": aims, "means": means, "is_used": False})

    def let_hold(self, places: Iterable[int]) -> None:
        """Say that what was judged by the frames in these places counts again."""
        frames = self._all
        meant = {frames[place]["means"] for place in places}
        for frame in frames:
            if frame["means"] in meant:
                frame["means"] = frames[-1]["means"]

    def changes(self, graded_for: Collection[int]) -> list[FrameChange]:
        """The changes since the first grade, the first one first, when there are grades
        for these places. What nobody gave a grade for before it changed again counts as
        never said."""
        frames = self._all
        last = len(frames) - 1
        used = [n for n, frame in enumerate(frames) if frame["is_used"] or n == last]
        return [
            FrameChange(
                # Since when it was said, though something else came in between.
                date=next(
                    f["date"]
                    for f in frames[was + 1 : now + 1]
                    if f["aims"] == frames[now]["aims"]
                ),
                parts=_parts(frames[was], frames[now]),
                older_grades=sum(place < now for place in graded_for),
                in_doubt=sum(
                    place < now and not self.holds(place) for place in graded_for
                ),
            )
            for was, now in pairwise(used)
            if frames[was]["aims"] != frames[now]["aims"]
        ]
