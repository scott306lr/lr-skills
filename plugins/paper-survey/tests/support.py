"""What the tests stand on: a fake of everything outside, and a survey folder that is
used the way a person uses it, by running survey.py and reading the files."""

from __future__ import annotations

import io
import itertools
import json
import re
import shlex
import sys
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, NoReturn, TypedDict, cast
from urllib.error import HTTPError, URLError

import pytest
from paper_survey import cli
from paper_survey.world import World

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping
    from email.message import Message

Record = dict[str, object]

SKILL = Path(__file__).parents[1] / "skills" / "paper-survey"
SCRIPTS = SKILL / "scripts"
SURVEY_PY = SCRIPTS / "survey.py"
KEY = "k" * 40
NOT_FOUND = 404
# What Semantic Scholar returns at most to one request for the links of many papers.
MOST_BYTES = 10_000_000
MOST_CITATIONS = 9999
BULK_PAGE = 1000
CROSSREF = "api.crossref.org/works"
TRACED = {"traced_back": True, "traced_fwd": True}  # of a paper, for `Folder.enter`


def record(
    pid: str,
    title: str,
    year: int = 2025,
    arxiv: str = "",
    cites: int = 10,
    doi: str = "",
    date: str | None = None,
    by: str = "Ada Lovelace",
) -> Record:
    """A paper as Semantic Scholar sends it. A `date` goes before the year."""
    ids = {"ArXiv": arxiv, "DOI": doi}
    return {
        "paperId": pid,
        "title": title,
        "year": int(date[:4]) if date else year,
        "publicationDate": date,
        "citationCount": cites,
        "authors": [
            {"authorId": "1", "name": by},
            {"authorId": "2", "name": "Alan Turing"},
        ],
        "abstract": f"Abstract of {title}.",
        "externalIds": {kind: ident for kind, ident in ids.items() if ident},
    }


def undated(pid: str, title: str, year: int = 2025, arxiv: str = "") -> Record:
    """A paper as the program held it before it asked for dates."""
    paper = record(pid, title, year, arxiv)
    del paper["publicationDate"]
    return paper


class Outside:
    """Semantic Scholar, Crossref, arXiv, GitHub and Hugging Face, and the clock. Fill
    in what they hold, hand `world` to a command, then look at what it did."""

    def __init__(self, home: Path) -> None:
        self.papers: dict[str, Record] = {}  # by any id S2 is asked for
        self.hits: dict[str, list[Record]] = {}  # by search query
        # What holds some terms, by the query that has them.
        self.holding: dict[str, list[Record]] = {}
        self.totals: dict[str, int] = {}  # what S2 says of how many, when it is off
        self.titles: dict[str, Record] = {}  # S2's best match, by title asked for
        self.references: dict[str, list[Record]] = {}  # by paperId
        self.citations: dict[str, list[Record]] = {}
        self.withheld: set[str] = set()  # papers whose links it counts and keeps back
        self.overcounted: set[str] = set()  # those with one link less than it counts
        self.authors: dict[str, Record] = {}  # by authorId
        # What Crossref has: by DOI in lower case, the entries of the reference list, or
        # None when the publisher sent none.
        self.deposited: dict[str, list[dict[str, str]] | None] = {}
        self.pages: dict[str, str] = {}  # arXiv HTML, by arXiv id
        self.sites: dict[str, Mapping[str, object]] = {}  # any other address
        self.garbled: set[str] = set()  # addresses that answer with something else
        self._broken: dict[str, Iterator[Callable[[], Exception]]] = {}
        self._meanwhile: dict[str, Callable[[], object]] = {}
        self.asked: list[str] = []  # every address, in order
        self.posted: list[str] = []  # the ids of the last request for many
        self.sent: Mapping[str, str] = {}  # the headers of the last request
        self.waits: list[float] = []
        self.clock: float = 1_800_000_000.0
        self.env: dict[str, str] = {}
        self.home: Path = home
        self.gh_login: str = ""

    def world(self, stdin: str = "") -> World:
        return World(
            read_input=lambda: stdin,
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
        if path == CROSSREF and path not in self.sites:
            return json.dumps(
                self._crossref(dict(urllib.parse.parse_qsl(query)))
            ).encode()
        s2_path = path.removeprefix("api.semanticscholar.org/graph/v1")
        if s2_path == path:
            if path in self.garbled:
                return b"<html>Please wait"
            site = self.sites.get(path)
            return json.dumps(site).encode() if site else _missing(address)
        asked = dict(urllib.parse.parse_qsl(query))
        return json.dumps(self._s2(s2_path, asked, data)).encode()

    def _crossref(self, asked: dict[str, str]) -> Record:
        """The works of a request with so many filters, in an order of its own."""
        filters = [each.partition(":") for each in asked["filter"].split(",")]
        if any(kind != "doi" or doi[:3] != "10." for kind, _, doi in filters):
            raise refusal(400)
        items: list[Record] = []
        for doi in sorted({doi.lower() for _, _, doi in filters} & {*self.deposited}):
            entries = self.deposited[doi]
            work: Record = {"DOI": doi.upper()}
            items.append(work if entries is None else {**work, "reference": entries})
        return {"status": "ok", "message": {"items": items[: int(asked["rows"])]}}

    def _linked(self, ids: list[str], ways: Collection[str]) -> list[Record | None]:
        """Papers with their links, as S2 sends them: at most so many citations in all,
        and it says nothing when it leaves some out."""
        room = MOST_CITATIONS
        records: list[Record | None] = []
        for pid in ids:
            try:
                self._check(pid, *(f"{pid}/{way}" for way in ways))
            except HTTPError as e:
                if e.code != NOT_FOUND:
                    raise
                records.append(None)
                continue
            sent: Record = {"paperId": pid}
            extra = pid in self.overcounted
            if "references" in ways:
                cited = self.references.get(pid, [])
                sent["referenceCount"] = len(cited) + extra
                sent["references"] = None if pid in self.withheld else cited
            if "citations" in ways:
                citing = self.citations.get(pid, [])
                sent["citationCount"] = len(citing) + extra
                sent["citations"] = None if pid in self.withheld else citing[:room]
                room -= len(citing[:room])
            records.append(sent)
        if len(json.dumps(records)) > MOST_BYTES:
            raise refusal(400)
        return records

    def _s2(self, path: str, asked: dict[str, str], data: bytes | None) -> object:
        if data:
            ids = cast("dict[str, list[str]]", json.loads(data))["ids"]
            self.posted = ids
            if path == "/author/batch":
                return [self.authors.get(i) for i in ids]
            fields = asked["fields"].split(",")
            ways = {field.partition(".")[0] for field in fields if "." in field}
            if ways:
                return self._linked(ids, ways)
            for i in ids:
                self._check(i)
            return [self.papers.get(i) for i in ids]
        name = asked.get("query") or urllib.parse.unquote(path.removeprefix("/paper/"))
        self._check(name, name.partition("/")[0])
        if path == "/paper/search":
            return _part(self.hits.get(name, []), asked)
        if path == "/paper/search/bulk":
            self._check(asked["sort"])
            page = _bulk(self.holding.get(name, []), asked["sort"])
            return {**page, "total": self.totals.get(name, page["total"])}
        if path == "/paper/search/match":
            found = self.titles.get(name)
            return {"data": [found]} if found else _missing(path)
        pid, _, links = name.rpartition("/")
        if pid in self.withheld:
            return {"data": None}
        if links == "references":
            cited = [{"citedPaper": p} for p in self.references.get(pid, [])]
            return _part(cited, asked)
        if links == "citations":
            citing = [{"citingPaper": p} for p in self.citations.get(pid, [])]
            return _part(citing, asked)
        return _missing(path)


def _part(
    rows: list[Record] | list[dict[str, Record]], asked: dict[str, str]
) -> Record:
    start = int(asked["offset"])
    end = start + int(asked["limit"])
    page: Record = {"data": rows[start:end]}
    if end < len(rows):
        page["next"] = end
    return page


def _bulk(papers: list[Record], sort: str) -> Record:
    """The first page of a bulk search. A paper without what it is sorted by is last."""
    field, _, way = sort.partition(":")
    if way != "desc":
        raise refusal(400)
    rows = sorted(papers, key=lambda p: str(p[field] or "").zfill(10), reverse=True)
    token = "more" if len(rows) > BULK_PAGE else None
    return {"total": len(rows), "token": token, "data": rows[:BULK_PAGE]}


def _missing(address: str) -> NoReturn:
    raise refusal(NOT_FOUND, address=address)


def refusal(code: int, retry_after: str = "", address: str = "x") -> HTTPError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return HTTPError(
        address, code, "no", cast("Message", cast("object", headers)), io.BytesIO(b"no")
    )


class Result(NamedTuple):
    out: str
    err: str


def commands_in(text: str) -> list[list[str]]:
    """The arguments of each command that a 'next:' line names."""
    lines = (ln for ln in text.splitlines() if ln.startswith("next: "))
    typed = [shlex.split(ln.removeprefix("next: "), comments=True) for ln in lines]
    if any(program != "survey.py" for program, *_ in typed):
        pytest.fail(f"a next: line that names another program: {typed}")
    return [argv for _, *argv in typed]


def check_command(argv: list[str]) -> None:
    """Fail the test when survey.py does not take these arguments."""
    try:
        _ = cli.parser().parse_args(argv)
    except SystemExit:
        pytest.fail(f"no such command line: survey.py {shlex.join(argv)}")


class Runner:
    """Runs survey.py, with a fake of the outside. A test fails when the command does,
    unless it says which exit `code` it expects, and when a 'next:' line names a command
    that does not exist.

    The current directory is an empty one of the test's own, for the test and the
    command alike."""

    def __init__(
        self,
        outside: Outside,
        capsys: pytest.CaptureFixture[str],
        pytester: pytest.Pytester,
    ) -> None:
        self.outside: Outside = outside
        self._capsys: pytest.CaptureFixture[str] = capsys
        self._pytester: pytest.Pytester = pytester

    def run(self, *argv: object, stdin: str = "", code: int = 0) -> Result:
        """`survey.py ARGV...`"""
        _ = self._capsys.readouterr()
        try:
            ended = cli.main([str(a) for a in argv], self.outside.world(stdin))
        except SystemExit as e:  # argparse refusing the arguments, or helping
            ended = int(e.code or 0)
        said = self._capsys.readouterr()
        done = Result(said.out, said.err)
        if ended != code:
            pytest.fail(f"survey.py {argv} ended with {ended}: {done}")
        for command in commands_in(done.out + done.err):
            check_command(command)
        return done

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
        if done.ret != code:
            pytest.fail(f"{command} ended with {done.ret}: {result}")
        return result

    def exit_code(self, *argv: object) -> int:
        """How `python3 ARGV...` ends in a process of its own."""
        done = self._pytester.run(sys.executable, *map(str, argv))
        return int(done.ret)


# A line of papers.jsonl, of what the tests look at. Not a class, since `pass` is
# a keyword.
Node = TypedDict(
    "Node",
    {
        "paperId": str,
        "title": str,
        "grade": int | None,
        "pass": int,
        "thread": str | None,
        "round": int,
        "discovered_via": str,
        "aliases": list[str],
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


class Partial(TypedDict):
    finished: dict[str, dict[str, int]]


class Meta(TypedDict):
    """meta.json, of what the tests look at."""

    created: str
    scope: str
    target: str
    criteria: list[str]
    seed_queries: list[str]
    searches: list[Record]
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
    authors: list[str]
    venue: str
    date: str
    t: float | None
    people: list[str]
    short: str
    role: str
    grade: int
    rank: dict[str, int]
    read: bool
    abstract: str
    tldr: str
    background: bool
    fields: dict[str, str]
    facets: dict[str, str]


class Group(TypedDict):
    id: int
    label: str
    members: list[str]
    extended: list[str]
    works: list[str]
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
    cuts: list[dict[str, object]]
    cut: int
    orders: list[dict[str, str]]
    shape: dict[str, object]
    ring: dict[str, object]
    filters: list[dict[str, list[str]]]
    badge: dict[str, object]
    cards: dict[str, list[dict[str, object]]]
    tables: dict[str, list[str]]
    web: list[str] | None
    groups: list[Group]
    people: dict[str, Person]


def data_block(page: str) -> str:
    return page.split("const DATA = ", 1)[1].split(";\n</script>", 1)[0]


class Folder:
    """A survey folder. `run` runs a command on it; the rest reads and writes the
    files directly, because the folders people already have hold them just so."""

    def __init__(self, path: Path, runner: Runner) -> None:
        self.dir: Path = path
        self.outside: Outside = runner.outside
        self._runner: Runner = runner

    def run(
        self, command: object, *argv: object, stdin: str = "", code: int = 0
    ) -> Result:
        """`survey.py COMMAND DIR ARGV...`"""
        return self._runner.run(command, self.dir, *argv, stdin=stdin, code=code)

    def listed(self, view: str, *flags: object) -> list[str]:
        """The papers a view lists, by the ids it shows and in its order."""
        out = self.run("show", view, *flags).out
        return re.findall(r"^(\w+)\|", out, re.MULTILINE)

    def judge(self, *lines: str, code: int = 0) -> Result:
        """Triage with these 'ID GRADE [THREAD]' lines."""
        return self.run("triage", stdin="\n".join(lines), code=code)

    def edit(self, note: str, *pairs: str, code: int = 0) -> Result:
        """Set these field=value pairs in the frontmatter of a note."""
        return self.run("note-set", stdin=shlex.join([note, *pairs]), code=code)

    def enter(self, *records: Record, **triage: object) -> None:
        """Put papers in the folder as if a search had found them and they had then
        been triaged so."""
        if "grade" in triage:
            triage = {"pass": 1, **triage}
        with (self.dir / "papers.jsonl").open("a", encoding="utf-8") as f:
            for r in records:
                names = [a["name"] for a in cast("list[dict[str, str]]", r["authors"])]
                blank = {"grade": None, "pass": 0, "thread": None}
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

    def looked_wide(self) -> None:
        """Put a wide search on record, today's for "thing". It is for tests of what
        comes after one: no paper is here from it, and unlike a real first one it counts
        for nothing in the rule that ends the search (`is_again`), which would shift
        every number that they are about."""
        today = self.outside.world().today()
        wide = {"terms": [["thing"], []], "date": today, "total": 9}
        wide |= {"is_all": True, "back_to": ""}
        made = {"query": "thing", "limit": 0, "years": "", "made_for": 0}
        row = {**made, "after_round": 0, "is_again": True, "wide": wide}
        self.set_meta(searches=[row])

    def page(self) -> Page:
        """What the atlas shows."""
        data = data_block((self.dir / "atlas.html").read_text(encoding="utf-8"))
        return cast("Page", json.loads(data))

    def files(self) -> dict[str, str]:
        """The text of every file a command may change."""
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
