"""What the tests stand on: a survey folder that is used the way a person uses it, by
running scripts and reading the files."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NamedTuple, TypedDict, cast

import pytest

Record = dict[str, object]

SCRIPTS = Path(__file__).parents[1] / "skills" / "paper-survey" / "scripts"


def record(
    pid: str, title: str, year: int = 2025, arxiv: str = "", cites: int = 10
) -> Record:
    """A paper as Semantic Scholar sends it."""
    return {
        "paperId": pid,
        "title": title,
        "year": year,
        "citationCount": cites,
        "authors": [
            {"authorId": "1", "name": "Ada Lovelace"},
            {"authorId": "2", "name": "Alan Turing"},
        ],
        "abstract": f"Abstract of {title}.",
        "externalIds": {"ArXiv": arxiv} if arxiv else {},
    }


class Result(NamedTuple):
    out: str
    err: str


class Runner:
    """Runs a script as its command line would, in a process of its own. A test
    fails when its script does, unless it says which exit `code` it expects.

    The current directory is an empty one of the test's own, for the test and the
    script alike."""

    def __init__(self, pytester: pytest.Pytester) -> None:
        self._pytester: pytest.Pytester = pytester

    def run(self, script: str, *argv: object, stdin: str = "", code: int = 0) -> Result:
        args = [str(a) for a in argv]
        # pytest's own process runner: the lint rules refuse subprocess.run for a
        # command that is not a literal.
        done = self._pytester.run(
            sys.executable, SCRIPTS / f"{script}.py", *args, stdin=stdin.encode()
        )
        result = Result("\n".join(done.outlines), "\n".join(done.errlines))
        if done.ret != code:
            pytest.fail(f"{script}.py {args} ended with {done.ret}: {result}")
        return result


# A line of papers.jsonl, of what the tests look at. Not a class, since `pass` is
# a keyword.
Node = TypedDict(
    "Node",
    {
        "paperId": str,
        "decision": str | None,
        "relevance": int | None,
        "pass": int,
        "thread": str | None,
        "aliases": list[str],
        "triage_rule": str,
        "traced_back": bool,
        "traced_fwd": bool,
    },
)


class Meta(TypedDict):
    """meta.json, of what the tests look at."""

    created: str
    target: str
    seed_queries: list[str]
    fields: list[dict[str, str]]
    facets: dict[str, list[str]]
    threads: dict[str, dict[str, object]]
    auto_rules: list[dict[str, object]]


class Folder:
    """A survey folder. `run` runs a script on it; the rest reads and writes the
    files directly, because the folders people already have hold them just so."""

    def __init__(self, path: Path, runner: Runner) -> None:
        self.dir: Path = path
        self._runner: Runner = runner

    def run(self, script: str, *argv: object, stdin: str = "", code: int = 0) -> Result:
        """`SCRIPT.py DIR ARGV...`"""
        return self._runner.run(script, self.dir, *argv, stdin=stdin, code=code)

    def store(
        self, command: object, *argv: object, stdin: str = "", code: int = 0
    ) -> Result:
        """`store.py COMMAND DIR ARGV...`"""
        return self._runner.run(
            "store", command, self.dir, *argv, stdin=stdin, code=code
        )

    def notes(
        self, command: str, *argv: object, stdin: str = "", code: int = 0
    ) -> Result:
        """`notes.py COMMAND DIR ARGV...`"""
        return self._runner.run(
            "notes", command, self.dir, *argv, stdin=stdin, code=code
        )

    def enter(self, *records: Record, **triage: object) -> None:
        """Put papers in the folder as if a search had found them and they had then
        been triaged so."""
        if "decision" in triage:
            triage = {"pass": 1, **triage}
        with (self.dir / "papers.jsonl").open("a", encoding="utf-8") as f:
            for r in records:
                names = [a["name"] for a in cast("list[dict[str, str]]", r["authors"])]
                blank = {"relevance": None, "decision": None, "pass": 0, "thread": None}
                found = {"role": "seed", "discovered_via": "search:q", "round": 0}
                node = {**r, "authors": names, **blank, **found, **triage}
                _ = f.write(json.dumps(node) + "\n")

    def cite(self, *edges: tuple[str, str]) -> None:
        """Record (citing, cited) pairs."""
        with (self.dir / "edges.jsonl").open("a", encoding="utf-8") as f:
            for src, dst in edges:
                _ = f.write(json.dumps({"src": src, "dst": dst, "rel": "cites"}) + "\n")

    def cache(self, name: str, answer: object) -> None:
        """Leave an answer of S2 where a run that got it would have."""
        text = json.dumps(answer, ensure_ascii=False)
        _ = (self.dir / ".cache" / name).write_text(text, encoding="utf-8")

    def papers(self) -> dict[str, Node]:
        nodes = cast("list[Node]", self._rows("papers.jsonl"))
        return {n["paperId"]: n for n in nodes}

    def edges(self) -> list[tuple[str, str]]:
        rows = cast("list[dict[str, str]]", self._rows("edges.jsonl"))
        return sorted((row["src"], row["dst"]) for row in rows)

    def _rows(self, name: str) -> list[object]:
        with (self.dir / name).open(encoding="utf-8") as f:
            return [cast("object", json.loads(line)) for line in f]

    def meta(self) -> Meta:
        text = (self.dir / "meta.json").read_text(encoding="utf-8")
        return cast("Meta", json.loads(text))

    def set_meta(self, **changes: object) -> None:
        text = json.dumps({**self.meta(), **changes}, ensure_ascii=False)
        _ = (self.dir / "meta.json").write_text(text, encoding="utf-8")

    def files(self) -> dict[str, str]:
        """The text of every file a script may change."""
        return {
            path.name: path.read_text(encoding="utf-8")
            for path in [*self.dir.glob("*.json*"), *(self.dir / "notes").glob("*")]
        }

    def note(self, pid: str) -> Path:
        """The note about a paper."""
        (path,) = [
            path
            for path in (self.dir / "notes").glob("@*.md")
            if f"\ns2id: {pid}\n" in path.read_text(encoding="utf-8")
        ]
        return path
