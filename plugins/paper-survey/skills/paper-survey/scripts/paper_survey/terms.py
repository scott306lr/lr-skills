"""The key terms of a survey: what papers call the thing that its question is about.

They are given as words with a comma and a space between them, never as a query: s2.py
quotes and joins them."""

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
_OF_A_QUERY = re.compile(r"(?<!\S)(?:(?:or|OR|AND|NOT|\+)(?!\S)|[(-])")

# S2 looks for the stem of each word: "drafter" brings every draft (seen 2026-12). This
# is near enough to that to tell which name brings most.
_ENDING = re.compile(r"(?<=\w{3})(?:ings?|ers?|ed|es|e|s)$")


def names(text: str) -> tuple[str, ...]:
    """The names of one thing in a text such as "code smell, bad smell". Raises
    ValueError with what is wrong."""
    found = [" ".join(_QUOTES.sub(" ", part).split()) for part in _BETWEEN.split(text)]
    if not any(found) or any(map(_OF_A_QUERY.search, found)):
        msg = (
            "want the names of one thing with commas between them, such as 'code "
            f"smell, bad smell', got {text!r}; each is looked for as a phrase, and "
            "--narrow takes the names of a second thing"
        )
        raise ValueError(msg)
    return tuple(dict.fromkeys(filter(None, found)))


@dataclass(frozen=True)
class Terms:
    """A paper has to have one of `thing` in its title or abstract, and with `narrow`
    also one of these."""

    thing: tuple[str, ...]
    narrow: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        both = [
            " or ".join(f'"{name}"' for name in thing)
            for thing in (self.thing, self.narrow)
            if thing
        ]
        return both[0] if len(both) == 1 else f"({both[0]}) and ({both[1]})"

    def in_texts(self, texts: Collection[str]) -> list[tuple[str, int]]:
        """In how many of these texts each name is, the most common one first. Names
        that differ only in the endings of their words count as the first of them."""
        like: dict[str, str] = {}
        for name in (*self.thing, *self.narrow):
            stems = [re.escape(_ENDING.sub("", w)) for w in name.lower().split()]
            _ = like.setdefault(r"\w*\W+".join(stems), name)
        lowered = [text.lower() for text in texts]
        held = {
            name: sum(bool(re.search(rf"(?<!\w){stems}", text)) for text in lowered)
            for stems, name in like.items()
        }
        return Counter(held).most_common()

    @property
    def flags(self) -> list[str]:
        narrow = ["--narrow", ", ".join(self.narrow)] if self.narrow else []
        return ["--terms", ", ".join(self.thing), *narrow]
