"""new_comments.py OLD < PATHS: name the comments that a change adds.

A comment may stay, move, or make way for one with no more lines in the same place. A
new one may hold a link, or be there for a tool. PATHS are the Python files that the
change leaves here, each ended by a NUL. OLD is a folder with those that it edits or
deletes, as they were.
"""

import io
import re
import sys
import tokenize
from collections import Counter
from collections.abc import Iterable, Iterator
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

TOOLS = "coding|cython|fmt|isort|mypy|pragma|pylint|pyright|ruff|type|yapf"
FOR_TOOLS = re.compile(rf"#(!|\s*(%%|-\*-|SPDX-|noqa\b|nosec\b|({TOOLS})\s*:))")
ADVICE = """
Say it with a name, a type or a test, or change the code so that it need not be said.
A cause outside this repo may stay with a link to it. Reasons and history go in the
commit message."""


class Comment(NamedTuple):
    text: str
    may_be_new: bool


class Source(NamedTuple):
    """Its comments are by the index of their line."""

    lines: list[bytes]
    comments: dict[int, Comment]


def _tokens(source: bytes) -> Iterator[tokenize.TokenInfo]:
    try:
        yield from tokenize.tokenize(io.BytesIO(source).readline)
    except (SyntaxError, tokenize.TokenError):
        return


def _blocks(source: bytes) -> Iterator[dict[int, str]]:
    """Each comment, by the indexes of its lines. Those on lines of their own, one below
    the other, are one comment."""
    block: dict[int, str] = {}
    for token in _tokens(source):
        if token.type != tokenize.COMMENT:
            continue
        at, column = token.start[0] - 1, token.start[1]
        stands_alone = not token.line[:column].strip()
        if not (stands_alone and at - 1 in block):
            yield block
            block = {}
        block[at] = token.string
        if not stands_alone:
            yield block
            block = {}
    yield block


def read(source: bytes) -> Source:
    comments: dict[int, Comment] = {}
    for block in _blocks(source):
        whole = " ".join(block.values())
        is_free = "://" in whole or whole.startswith("# ///")
        for at, text in block.items():
            comments[at] = Comment(text, is_free or bool(FOR_TOOLS.match(text)))
    return Source([line.strip() for line in source.split(b"\n")], comments)


def _ties_nothing(line: bytes) -> bool:
    return line in {b"", b"#"}


def new_comments(old: dict[str, Source], new: dict[str, Source]) -> list[str]:
    def count(files: dict[str, Source]) -> Counter[str]:
        return Counter(
            c.text for file in files.values() for c in file.comments.values()
        )

    more, fewer = count(new) - count(old), count(old) - count(new)
    found: list[str] = []
    for path, now in new.items():
        was = old.get(path, Source([], {}))
        matcher = SequenceMatcher(_ties_nothing, was.lines, now.lines)
        for tag, i, i_end, j, j_end in matcher.get_opcodes():
            if tag == "equal":
                continue
            here = [
                (at, now.comments[at]) for at in range(j, j_end) if at in now.comments
            ]
            added = [(at, c) for at, c in here if more[c.text] and not c.may_be_new]
            before = [was.comments[at] for at in range(i, i_end) if at in was.comments]
            if len(added) > sum(fewer[c.text] > 0 for c in before):
                found += [f"{path}:{at + 1}: {c.text}" for at, c in added]
    return found


def _read_files(root: Path, paths: Iterable[str]) -> dict[str, Source]:
    files = {path: root / path for path in paths}
    return {
        p: read(f.read_bytes())
        for p, f in files.items()
        if f.is_file() and not f.is_symlink()
    }


def main() -> None:
    before = Path(sys.argv[1])
    old = [str(file.relative_to(before)) for file in before.rglob("*")]
    new = sys.stdin.read().split("\0")
    if found := new_comments(_read_files(before, old), _read_files(Path(), new)):
        _ = sys.stdout.write("\n".join(["New comments:", *found]) + ADVICE + "\n")


if __name__ == "__main__":
    main()
