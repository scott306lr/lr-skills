"""The folder of a survey, and the one way to change it.

Every change is one `Survey.change`, which reads the folder afresh and saves all of the
change or none. So two commands can work on one folder, and a run that dies leaves the
survey as it was before or after a change. The modules that know more of a survey are
one_work, searches, rounds, ranking and reading. Only these touch the raw `Contents`: a
command calls them, and never `change` or `contents`.
"""

from __future__ import annotations

import fcntl
import json
import math
import shutil
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, cast

from paper_survey.frame import Config, Frames, config_in, put_config
from paper_survey.older import bring_up_to_date
from paper_survey.papers import IN_SURVEY, as_paper
from paper_survey.world import next_step

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Collection,
        Generator,
        Iterable,
        Iterator,
        Mapping,
    )
    from pathlib import Path

    from paper_survey.frame import FrameChange
    from paper_survey.papers import Paper, Record
    from paper_survey.world import World

Citation = tuple[str, str]  # (citing paper, cited paper)
_SHORT = 8


class SurveyError(Exception):
    """What was asked cannot be done to this survey. The message is for the user."""


@dataclass(frozen=True)
class Connection:
    """How a paper is tied to those in the survey through citations."""

    citing: int  # how many papers in the survey cite it
    # By Adamic/Adar: a tie counts for less the more its cited paper is cited.
    weight: float


@dataclass(frozen=True)
class Files:
    # Holds only what can be had again, by asking, listing or sending it once more.
    cache: Path
    notes: Path
    web_sources: Path
    summary: Path
    atlas_config: Path
    atlas_page: Path


_PAPERS, _EDGES, _META = "papers.jsonl", "edges.jsonl", "meta.json"


class _Edge(TypedDict):
    src: str
    dst: str
    rel: str


class _Meta(TypedDict, total=False):
    must_include: dict[str, str | None]
    traces: list[object]
    searches: list[object]


@dataclass
class Contents:
    """What papers.jsonl, edges.jsonl and meta.json hold, to be changed in place, and
    only so in `Survey.change`. Papers come and go by its methods, which keep `owner`
    right."""

    papers: dict[str, Record]
    citations: dict[Citation, _Edge]
    meta: dict[str, object]
    _node_of: dict[str, str] | None = None

    @property
    def _known_meta(self) -> _Meta:
        return cast("_Meta", cast("object", self.meta))

    @property
    def frames(self) -> Frames:
        return Frames(self.meta)

    @property
    def named(self) -> dict[str, str | None]:
        """The ids that the user named, each to that of its paper; None for one that S2
        lacks."""
        return self._known_meta.get("must_include") or {}

    @property
    def rounds_made(self) -> int:
        return len(self._known_meta.get("traces") or [])

    @property
    def searches_made(self) -> int:
        return len(self._known_meta.get("searches") or [])

    @property
    def owner(self) -> dict[str, str]:
        """Every id that a paper is known by, its own or an alias, to its node's id."""
        if self._node_of is None:
            self._node_of = {pid: pid for pid in self.papers}
            for pid, r in self.papers.items():
                for alias in r.get("aliases") or []:
                    _ = self._node_of.setdefault(alias, pid)
        return self._node_of

    def record(self, pid: str) -> Record:
        """The line of the paper that has this id, its own or an alias. Raises
        SurveyError when none does."""
        node = self.owner.get(pid)
        if node is None:
            msg = f"no paper of the survey has the id {pid!r}"
            raise SurveyError(msg)
        return self.papers[node]

    def add(self, r: Record) -> None:
        self.papers[r["paperId"]] = r
        self.owner[r["paperId"]] = r["paperId"]

    def add_alias(self, r: Record, pid: str) -> None:
        r["aliases"] = [*(r.get("aliases") or []), pid]
        self.owner[pid] = r["paperId"]

    def remove(self, pids: Collection[str], into: str = "") -> None:
        """Take these papers out. Their citations go over to `into`, which has their ids
        for aliases by now. Without it there must be none. Only for `Nodes.remove`,
        which also forgets by what marks they are known."""
        for pid in pids:
            del self.papers[pid]
        self._node_of = None
        if into:
            self.move_citations(dict.fromkeys(pids, into))

    def cite(self, citing: str, cited: str) -> None:
        if citing != cited:
            edge: _Edge = {"src": citing, "dst": cited, "rel": "cites"}
            _ = self.citations.setdefault((citing, cited), edge)

    def move_citations(self, owner: Mapping[str, str]) -> None:
        edges = list(self.citations.values())
        self.citations = {}
        for e in edges:
            pair = owner.get(e["src"], e["src"]), owner.get(e["dst"], e["dst"])
            if pair[0] != pair[1]:
                moved: _Edge = {**e, "src": pair[0], "dst": pair[1]}
                _ = self.citations.setdefault(pair, moved)

    def grade(self, pid: str, grade: int) -> None:
        """Every grade that someone or a rule gives goes through here, as this notes
        what the paper was judged for."""
        r, frames = self.papers[pid], self.frames
        r["grade"], r["graded_for"] = grade, frames.now
        frames.note_grade()

    @property
    def last_drawn(self) -> int:
        return max((r.get("drawn") or 0 for r in self.papers.values()), default=0)

    def text(self) -> dict[str, str]:
        """The text of each file, by its name."""
        # A stable order keeps the diffs small when the folder is under version control.
        rows = sorted(
            self.papers.values(),
            key=lambda r: (
                -(r.get("grade") or 0),
                -(r.get("citationCount") or 0),
                r["paperId"],
            ),
        )
        return {
            _PAPERS: _lines(rows),
            _EDGES: _lines(self.citations.values()),
            _META: json.dumps(self.meta, indent=2, ensure_ascii=False),
        }


def _lines(rows: Iterable[object]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _rows(text: str) -> Iterator[object]:
    # Not splitlines(): that also splits at a U+2028 or U+0085 inside a text.
    return (cast("object", json.loads(ln)) for ln in text.split("\n") if ln.strip())


class Survey:
    """One survey folder. Wherever a method takes the id of a paper, the id of a
    record folded into it will do. A method that is given an unknown id raises
    SurveyError and changes nothing."""

    def __init__(self, folder: Path, world: World) -> None:
        """Use `Survey.open` or `Survey.init`."""
        self.dir: Path = folder
        self.files: Files = Files(
            cache=folder / ".cache",
            notes=folder / "notes",
            web_sources=folder / "web-sources.md",
            summary=folder / "SUMMARY.md",
            atlas_config=folder / "atlas.json",
            atlas_page=folder / "atlas.html",
        )
        self._staged: Path = folder / ".commit"
        self._world: World = world
        self._contents: Contents = Contents({}, {}, {})
        self._papers: dict[str, Paper] = {}
        self._owner: dict[str, str] = {}
        self._ids_starting: Counter[str] = Counter()
        self._outside: frozenset[str] = frozenset()

    @classmethod
    def open(cls, folder: Path, world: World) -> Survey:
        """The survey in `folder`, as it is now; only a change through this object
        brings it up to date. Raises SurveyError when there is none."""
        survey = cls(folder, world)
        if not survey._exists():
            start = next_step("starts one", "init", folder, "--question", "...")
            msg = f"there is no survey in {folder}\n{start}"
            raise SurveyError(msg)
        try:
            with survey._lock():
                _ = survey._load()
        except OSError:  # a folder that we may only read has no place for a lock
            _ = survey._load()
        return survey

    @classmethod
    def init(
        cls,
        folder: Path,
        world: World,
        revise: Callable[[Config], Config],
        *,
        reworded: bool = False,
    ) -> Survey:
        """Create a survey, or extend the one that is there. `revise` turns the present
        config (an empty one for a new survey) into the wanted one. If it raises,
        nothing is created or changed. `reworded` says that the question, scope,
        target and criteria mean the same as before, so that no grade comes in doubt."""
        survey = cls(folder, world)
        if not survey._exists():
            _ = revise(Config())
        for part in (survey.files.cache, survey.files.notes):
            part.mkdir(parents=True, exist_ok=True)
        with survey.change() as c:
            _ = c.meta.setdefault("created", world.today())
            was = config_in(c.meta)
            config = revise(was)
            put_config(c.meta, config)
            if any(r.get("grade") for r in c.papers.values()):
                c.frames.note_change(was, config, world.today(), reworded=reworded)
            _ = c.meta.setdefault("traces", [])
        return survey

    @property
    def config(self) -> Config:
        return config_in(self._contents.meta)

    @property
    def papers(self) -> Mapping[str, Paper]:
        return self._papers

    @property
    def citations(self) -> Collection[Citation]:
        return self._contents.citations.keys()

    @property
    def contents(self) -> Contents:
        """To be read only: `change` gives the ones to write to."""
        return self._contents

    @property
    def today(self) -> str:
        """In the form 2026-01-31."""
        return self._world.today()

    @property
    def frontier(self) -> list[Paper]:
        return [p for p in self.inside if p.grade is None]

    @property
    def rest(self) -> list[Paper]:
        """The part of the frontier that may be set aside."""
        named = {p.id for p in self.must_include.values() if p}
        return [p for p in self.frontier if not p.reading_pass and p.id not in named]

    @property
    def outside(self) -> list[Paper]:
        """Papers from outside the years of the survey, but for those that the user
        named. They wait for no grade. One that has a grade keeps it, and it counts
        again when the years change."""
        return [p for p in self._papers.values() if self.is_outside(p)]

    def is_outside(self, paper: Paper) -> bool:
        return paper.id in self._outside

    @property
    def inside(self) -> list[Paper]:
        return [p for p in self._papers.values() if not self.is_outside(p)]

    def graded(self, lowest: int) -> list[Paper]:
        return [p for p in self.inside if (p.grade or 0) >= lowest]

    def includes(self, paper: Paper) -> bool:
        return (paper.grade or 0) >= IN_SURVEY and not self.is_outside(paper)

    @property
    def left_out(self) -> list[Paper]:
        return [p for p in self.inside if p.grade is not None and p.grade < IN_SURVEY]

    @property
    def must_include(self) -> dict[str, Paper | None]:
        """The papers the user named, by the id given; None for one S2 lacks."""
        named = self._contents.named
        return {ident: self.get(pid) if pid else None for ident, pid in named.items()}

    @property
    def frame_changes(self) -> list[FrameChange]:
        graded_for = [p.graded_for for p in self.graded(1)]
        return self._contents.frames.changes(graded_for)

    @property
    def to_regrade(self) -> list[Paper]:
        """The papers whose grade was given for a frame that means something else than
        the present one."""
        holds = self._contents.frames.holds
        return [p for p in self.graded(1) if not holds(p.graded_for)]

    def hold_grades(self) -> None:
        """Let every grade given so far count for the present frame."""
        with self.change() as c:
            c.frames.let_hold({p.graded_for for p in self.to_regrade})

    def get(self, paper_id: str) -> Paper | None:
        return self._papers.get(self._owner.get(paper_id, ""))

    def find(self, token: str) -> Paper:
        """The one paper whose id is or starts with what the user typed."""
        exact = self.get(token)
        if exact:
            return exact
        hits = {node for pid, node in self._owner.items() if pid.startswith(token)}
        if len(hits) == 1:
            return self._papers[hits.pop()]
        if hits:
            msg = f"{len(hits)} papers have an id that starts with {token!r}: give more"
        else:
            msg = f"no paper of the survey has the id {token!r}"
        raise SurveyError(msg)

    def step_to_define(self, tid: str) -> str:
        return next_step("defines it", "init", self.dir, "--thread", f"{tid}:NAME")

    def find_all(self, tokens: Iterable[str]) -> list[Paper]:
        papers, errors = self.find_each(tokens)
        if errors:
            raise SurveyError("\n".join(errors))
        return papers

    def find_each(self, tokens: Iterable[str]) -> tuple[list[Paper], list[str]]:
        found: dict[str, Paper] = {}
        errors: list[str] = []
        for token in tokens:
            try:
                paper = self.find(token)
            except SurveyError as e:
                errors.append(str(e))
            else:
                found[paper.id] = paper
        return list(found.values()), errors

    def short_id(self, paper: Paper) -> str:
        """The start of its id when that is enough for `find`, else all of it."""
        start = paper.id[:_SHORT]
        return start if self._ids_starting[start] == 1 else paper.id

    def connections(self) -> dict[str, Connection]:
        inside = {p.id for p in self.graded(IN_SURVEY)}
        citing = Counter[str]()
        weight = dict.fromkeys(self._papers, 0.0)
        for source, cited in self.citations:
            if source not in self._papers or cited not in self._papers:
                continue
            # The floor keeps the tie finite, as the logarithm of 1 is 0.
            tie = 1.0 / math.log(max(self._papers[cited].cites, 3))
            citing[cited] += source in inside
            for one, other in ((source, cited), (cited, source)):
                if one in inside:
                    weight[other] += tie
        return {pid: Connection(citing[pid], weight[pid]) for pid in self._papers}

    def _exists(self) -> bool:
        # The staged file first: if another process is just moving it, it is in place.
        return any((d / _PAPERS).is_file() for d in (self._staged, self.dir))

    def _path(self, name: str) -> Path:
        staged = self._staged / name
        return staged if staged.is_file() else self.dir / name

    @contextmanager
    def _lock(self) -> Generator[None]:
        self.files.cache.mkdir(parents=True, exist_ok=True)
        with (self.files.cache / "lock").open("a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def _load(self) -> dict[str, str]:
        text = {
            name: path.read_text(encoding="utf-8")
            for name in (_PAPERS, _EDGES, _META)
            if (path := self._path(name)).is_file()
        }
        lines = cast("Iterator[dict[str, object]]", _rows(text.get(_PAPERS, "")))
        edges = cast("Iterator[_Edge]", _rows(text.get(_EDGES, "")))
        meta = cast("dict[str, object]", json.loads(text.get(_META, "{}")))
        self._contents = Contents(
            papers={r["paperId"]: r for r in bring_up_to_date(lines, meta)},
            citations={(e["src"], e["dst"]): e for e in edges},
            meta=meta,
        )
        self._publish()
        # Older folders cite a work under an id that was folded into another.
        self._contents.move_citations(self._owner)
        return text

    def _publish(self) -> None:
        self._papers = {pid: as_paper(r) for pid, r in self._contents.papers.items()}
        self._owner = dict(self._contents.owner)
        years = self.config.years
        named = {p.id for p in self.must_include.values() if p}
        self._outside = frozenset(
            pid
            for pid, p in self._papers.items()
            if pid not in named and not years.take(p.dates)
        )
        self._ids_starting = Counter(pid[:_SHORT] for pid in self._owner)

    @contextmanager
    def change(self) -> Generator[Contents]:
        """The one way to write: change the contents given, and they are saved at
        the end of the block, unless it raised. Inside the block `papers` and what
        builds on it show the folder as it was at the start."""
        with self._lock():
            self._move_staged()
            before = self._load()
            waited = {pid for p in self.rest for pid in (p.id, *p.aliases)}
            try:
                yield self._contents
                self._publish()
                if last_drawn := self._contents.last_drawn:
                    for p in self.rest:
                        if waited.isdisjoint((p.id, *p.aliases)):
                            self._contents.papers[p.id]["after_drawn"] = last_drawn
                after = self._contents.text()
                self._save({n: t for n, t in after.items() if t != before.get(n)})
            except BaseException:
                _ = self._load()
                raise

    def _save(self, files: Mapping[str, str]) -> None:
        """Replace all of these files or none. The change happens when the draft is
        renamed to `_staged`: from then on `_path` takes a staged file before the one it
        is to replace, until this run or the next change has moved it into place."""
        if not files:
            return
        draft = self.dir / ".commit.draft"
        shutil.rmtree(draft, ignore_errors=True)  # of a run that died
        draft.mkdir()
        for name, text in files.items():
            _ = (draft / name).write_text(text, encoding="utf-8")
        _ = draft.rename(self._staged)
        self._move_staged()

    def _move_staged(self) -> None:
        if self._staged.is_dir():
            for new in list(self._staged.iterdir()):
                _ = new.replace(self.dir / new.name)
            self._staged.rmdir()
