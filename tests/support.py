"""What the tests stand on: a fake of everything outside, and a survey folder that is
used the way a person uses it, by running scripts and reading the files."""

from __future__ import annotations

import io
import itertools
import json
import sys
import urllib.parse
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, NoReturn, TypedDict, cast
from urllib.error import HTTPError, URLError

import pytest
from world import World

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from email.message import Message

Record = dict[str, object]

SCRIPTS = Path(__file__).parents[1] / "skills" / "paper-survey" / "scripts"
KEY = "k" * 40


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


class Outside:
    """Semantic Scholar, arXiv, GitHub and Hugging Face, and the clock. Fill in what
    they hold, hand `world` to a script, then look at what it did."""

    def __init__(self, home: Path) -> None:
        self.papers: dict[str, Record] = {}  # by any id S2 is asked for
        self.hits: dict[str, list[Record]] = {}  # by search query
        self.titles: dict[str, Record] = {}  # S2's best match, by title asked for
        self.references: dict[str, list[Record]] = {}  # by paperId
        self.citations: dict[str, list[Record]] = {}
        self.authors: dict[str, Record] = {}  # by authorId
        self.pages: dict[str, str] = {}  # arXiv HTML, by arXiv id
        self.sites: dict[str, Mapping[str, object]] = {}  # any other address
        self.garbled: set[str] = set()  # addresses that answer with something else
        self._broken: dict[str, Iterator[Callable[[], Exception]]] = {}
        self._meanwhile: dict[str, Callable[[], object]] = {}
        self.asked: list[str] = []  # every address, in order
        self.sent: Mapping[str, str] = {}  # the headers of the last request
        self.waits: list[float] = []
        self.clock: float = 1_800_000_000.0
        self.env: dict[str, str] = {}
        self.home: Path = home
        self.gh_login: str = ""

    def world(self) -> World:
        return World(
            env=self.env,
            home=self.home,
            fetch=self._fetch,
            gh_token=lambda: self.gh_login,
            now=lambda: self.clock,
            wait=self._wait,
        )

    def fails(
        self, what: str, error: Callable[[], Exception], times: int = 1_000
    ) -> None:
        """Make requests for `what` (a query, an id, "ID/citations" or an address)
        fail with `error`, that many times."""
        self._broken[what] = itertools.repeat(error, times)

    def goes_down_for(self, *names: str) -> None:
        for name in names:
            self.fails(name, lambda: URLError("down"))

    def meanwhile(self, name: str, act: Callable[[], object]) -> None:
        """Do something else while the first request for `name` is under way."""
        self._meanwhile[name] = act

    def recovers(self) -> None:
        self._broken.clear()

    def _wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.clock += seconds

    def _check(self, *names: str) -> None:
        for name in names:
            _ = self._meanwhile.pop(name, lambda: None)()
            error = next(self._broken.get(name, iter(())), None)
            if error:
                raise error()

    def _fetch(
        self, address: str, data: bytes | None, headers: Mapping[str, str]
    ) -> bytes:
        self.asked.append(address)
        self.sent = headers
        path, _, query = address.partition("?")
        self._check(path)
        if path.startswith("arxiv.org/html/"):
            page = self.pages.get(path.removeprefix("arxiv.org/html/"))
            return page.encode() if page else _missing(address)
        s2_path = path.removeprefix("api.semanticscholar.org/graph/v1")
        if s2_path == path:
            if path in self.garbled:
                return b"<html>Please wait"
            site = self.sites.get(path)
            return json.dumps(site).encode() if site else _missing(address)
        asked = dict(urllib.parse.parse_qsl(query))
        return json.dumps(self._s2(s2_path, asked, data)).encode()

    def _s2(self, path: str, asked: dict[str, str], data: bytes | None) -> object:
        if data:
            body = cast("dict[str, list[str]]", json.loads(data))
            known = self.papers if path == "/paper/batch" else self.authors
            return [known.get(i) for i in body["ids"]]
        name = asked.get("query") or urllib.parse.unquote(path.removeprefix("/paper/"))
        self._check(name, name.partition("/")[0])
        if path == "/paper/search":
            return _part(self.hits.get(name, []), asked)
        if path == "/paper/search/match":
            found = self.titles.get(name)
            return {"data": [found]} if found else _missing(path)
        pid, _, links = name.rpartition("/")
        if links == "references":
            cited = [{"citedPaper": p} for p in self.references.get(pid, [])]
            return _part(cited, asked)
        if links == "citations":
            citing = [{"citingPaper": p} for p in self.citations.get(pid, [])]
            return _part(citing, asked)
        return self.papers.get(name) or _missing(path)


def _part(
    rows: list[Record] | list[dict[str, Record]], asked: dict[str, str]
) -> Record:
    start = int(asked["offset"])
    end = start + int(asked["limit"])
    page: Record = {"data": rows[start:end]}
    if end < len(rows):
        page["next"] = end
    return page


def _missing(address: str) -> NoReturn:
    raise refusal(404, address=address)


def refusal(code: int, retry_after: str = "", address: str = "x") -> HTTPError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return HTTPError(
        address, code, "no", cast("Message", cast("object", headers)), io.BytesIO(b"no")
    )


class Result(NamedTuple):
    out: str
    err: str


_Ended = tuple[int, Result]  # the exit code, and what was printed
# The scripts that reach the network take the world to reach it through.
NETWORKED = ("atlas", "repos", "s2", "seed", "trace")


def _expect(code: int, command: str, ended: _Ended) -> Result:
    if ended[0] != code:
        pytest.fail(f"{command} ended with {ended[0]}: {ended[1]}")
    return ended[1]


class Runner:
    """Runs a script as its command line would: in a process of its own, or here
    if it must be handed a fake of the outside. A test fails when its script does,
    unless it says which exit `code` it expects.

    The current directory is an empty one of the test's own, for the test and the
    script alike."""

    def __init__(
        self,
        outside: Outside,
        capsys: pytest.CaptureFixture[str],
        pytester: pytest.Pytester,
    ) -> None:
        self.outside: Outside = outside
        self._capsys: pytest.CaptureFixture[str] = capsys
        self._pytester: pytest.Pytester = pytester

    def run(self, script: str, *argv: object, stdin: str = "", code: int = 0) -> Result:
        if script not in NETWORKED:
            return self.run_apart(
                SCRIPTS / f"{script}.py", *argv, stdin=stdin, code=code
            )
        args = [str(a) for a in argv]
        return _expect(code, f"{script}.py {args}", self._run_here(script, args))

    def run_apart(
        self, *argv: object, stdin: str = "", code: int = 0, **env: object
    ) -> Result:
        """`python3 ARGV...` in a process of its own, with these settings."""
        # pytest's own process runner: the lint rules refuse subprocess.run for a
        # command that is not a literal.
        command = [f"{name}={value}" for name, value in env.items()]
        command += [sys.executable, *map(str, argv)]
        done = self._pytester.run("/usr/bin/env", *command, stdin=stdin.encode())
        result = Result("\n".join(done.outlines), "\n".join(done.errlines))
        return _expect(code, f"{command}", (int(done.ret), result))

    def exit_code(self, *argv: object) -> int:
        """How `python3 ARGV...` ends in a process of its own."""
        done = self._pytester.run(sys.executable, *map(str, argv))
        return int(done.ret)

    def _run_here(self, script: str, args: list[str]) -> _Ended:
        main = cast(
            "Callable[[list[str], World], int]", vars(import_module(script))["main"]
        )
        _ = self._capsys.readouterr()
        try:
            ended = main(args, self.outside.world())
        except SystemExit as e:  # argparse refusing the arguments
            ended = int(e.code or 0)
        printed = self._capsys.readouterr()
        return ended, Result(printed.out, printed.err)


# A line of papers.jsonl, of what the tests look at. Not a class, since `pass` is
# a keyword.
Node = TypedDict(
    "Node",
    {
        "paperId": str,
        "title": str,
        "decision": str | None,
        "relevance": int | None,
        "pass": int,
        "thread": str | None,
        "round": int,
        "discovered_via": str,
        "aliases": list[str],
        "triage_rule": str,
        "traced_back": bool,
        "traced_fwd": bool,
        "hub_skipped": int,
        "added": str,
    },
)


class Trace(TypedDict):
    round: int
    hub_skipped: int
    sources: int
    skipped: int
    discovered: int
    new: int
    edges_added: int
    saturation: float
    no_refs: int
    arxiv_recovered: int


class Partial(TypedDict):
    finished: dict[str, dict[str, int]]


class Meta(TypedDict):
    """meta.json, of what the tests look at."""

    created: str
    target: str
    seed_queries: list[str]
    must_include: dict[str, str | None]
    fields: list[dict[str, str]]
    facets: dict[str, list[str]]
    threads: dict[str, dict[str, object]]
    traces: list[Trace]
    trace_partial: Partial
    auto_rules: list[dict[str, object]]


class Work(TypedDict):
    key: str
    thread: str
    title: str
    authors: str
    venue: str
    year: int
    month: int
    approx: bool
    people: list[str]
    short: str
    role: str
    background: bool
    fields: dict[str, str]
    facets: dict[str, str]


class Group(TypedDict):
    id: int
    label: str
    members: list[str]
    extended: list[str]
    works: list[str]
    threads: dict[str, int]
    thread: str
    affiliations: list[str]
    other: dict[str, object]


class Person(TypedDict):
    """Of which the page leaves out what nobody knows."""

    name: str
    works: list[str]
    papers: int
    group: int
    core: bool
    affiliations: list[str]
    hIndex: int
    paperCount: int
    url: str
    merge: str
    split: str


class Page(TypedDict):
    """What a built atlas holds, of what the tests look at."""

    id: str
    today: float
    papers: list[Work]
    edges: list[list[str]]
    threads: list[dict[str, str]]
    title: str
    eyebrow: str
    lede: str
    footer: str
    initial: str
    detail: list[str]
    shape: dict[str, object]
    ring: dict[str, object]
    filters: list[dict[str, list[str]]]
    badge: dict[str, object]
    cards: dict[str, list[dict[str, object]]]
    groups: list[Group]
    people: dict[str, Person]


def data_block(page: str) -> str:
    return page.split("const DATA = ", 1)[1].split(";\n</script>", 1)[0]


class Folder:
    """A survey folder. `run` runs a script on it; the rest reads and writes the
    files directly, because the folders people already have hold them just so."""

    def __init__(self, path: Path, runner: Runner) -> None:
        self.dir: Path = path
        self.outside: Outside = runner.outside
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

    def page(self) -> Page:
        """What the atlas shows."""
        data = data_block((self.dir / "atlas.html").read_text(encoding="utf-8"))
        return cast("Page", json.loads(data.replace("<\\/", "</")))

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
