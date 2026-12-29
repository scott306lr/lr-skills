"""The key terms of a survey: what a paper on its question calls the thing that the
question is about.

Nobody writes the query language of S2 here. Whoever gives terms gives words with a
comma and a space between them, and s2.py quotes and joins these. So no quote is left
open, and what looks like a query and would find something else is refused."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection

# A comma inside of a name has no space after it, as in "2,4-D".
_BETWEEN = re.compile(r",(?=\s|$)|\|")
_QUOTES = re.compile('["\u201c\u201d]')
# What only a query has: a word or a sign that joins two terms, and one that opens a
# group or takes a term away. "C++", "A* search" and "poly(lactic acid)" are terms.
_OF_A_QUERY = re.compile(r"(?<!\S)(?:(?:or|OR|AND|NOT|\+)(?!\S)|[(-])")

# S2 looks for the stem of each word, so "drafter" brings every draft (seen 2026-12).
# This is near enough to it to tell which name brings most.
_ENDING = re.compile(r"(?<=\w{3})(?:ings?|ers?|ed|es|e|s)$")


def names(text: str) -> tuple[str, ...]:
    """The names of one thing, from a text with commas between them. Quotes and the "|"
    of a query mean the same here, so they do no harm. Raises ValueError with what is
    wrong."""
    found = [" ".join(_QUOTES.sub(" ", part).split()) for part in _BETWEEN.split(text)]
    if not any(found) or any(map(_OF_A_QUERY.search, found)):
        msg = (
            "want the names of one thing with commas between them, such as 'code "
            f"smell, bad smell', got {text!r}; each is looked for as a phrase, and "
            "--and takes the names of a second thing"
        )
        raise ValueError(msg)
    return tuple(dict.fromkeys(filter(None, found)))


@dataclass(frozen=True)
class Terms:
    """What a paper has to have in its title or abstract: a name of the thing that the
    question is about, and one of a second thing if the question joins two."""

    thing: tuple[str, ...]
    second: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        """In words, for people."""
        both = [
            " or ".join(f'"{name}"' for name in thing)
            for thing in (self.thing, self.second)
            if thing
        ]
        return both[0] if len(both) == 1 else f"({both[0]}) and ({both[1]})"

    def in_texts(self, texts: Collection[str]) -> list[tuple[str, int]]:
        """In how many of these texts each name is, the most common one first. Of names
        that differ in the endings of their words it has only the first."""
        like: dict[str, str] = {}
        for name in (*self.thing, *self.second):
            stems = [re.escape(_ENDING.sub("", w)) for w in name.lower().split()]
            _ = like.setdefault(r"\w*\W+".join(stems), name)
        held = {
            name: sum(bool(re.search(rf"(?<!\w){stems}", text)) for text in texts)
            for stems, name in like.items()
        }
        return Counter(held).most_common()

    @property
    def flags(self) -> list[str]:
        """What `seed` takes for them."""
        second = ["--and", ", ".join(self.second)] if self.second else []
        return ["--terms", ", ".join(self.thing), *second]
