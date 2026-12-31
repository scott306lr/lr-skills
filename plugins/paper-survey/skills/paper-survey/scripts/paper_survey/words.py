"""How much a text reads like the ones that belong, judged by its words alone.

A linear SVM on TF-IDF, with the parameters that ASReview screens with by default (ELAS
u5: asreview/models/models.py in github.com/asreview/asreview at commit
18ccb07f8e4e)."""

from __future__ import annotations

import math
import re
from collections import Counter
from hashlib import sha256
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

_WORD = re.compile(r"\w\w+")
_COST = 0.024  # of an example on the wrong side of the gap, or in it
_BALANCE = 9.242  # all that belong together weigh so much, and all others 1
_TOLERANCE = 0.001
_MOST_ROUNDS = 100


class _Example(NamedTuple):
    words: dict[str, float]
    side: int  # 1 when it belongs, else -1
    slack: float  # 1 / (2 * its cost)


def likeness(
    texts: Sequence[str], like: Sequence[str], unlike: Sequence[str]
) -> list[float]:
    """For each of `texts`, how much more its words are those of `like` than those of
    `unlike`. Either of these may be empty, and with both empty all get the same number.
    The same texts in the same order get the same numbers each time, but for the last
    digits, which may differ between versions of Python."""
    rows = _tf_idf([*texts, *like, *unlike])
    inside = [row for text in like if (row := rows[text])]
    outside = [row for text in unlike if (row := rows[text])]
    # All examples together cost as much as if each had a weight of 1.
    whole = 2 * _COST * (len(inside) + len(outside)) / (1 + _BALANCE)
    examples = [
        *(_Example(row, 1, len(inside) / (whole * _BALANCE)) for row in inside),
        *(_Example(row, -1, len(outside) / whole) for row in outside),
    ]
    weights, intercept = _learn(examples)
    return [
        intercept
        + math.fsum(weights.get(word, 0.0) * n for word, n in rows[text].items())
        for text in texts
    ]


def _learn(examples: Sequence[_Example]) -> tuple[dict[str, float], float]:
    """The weight of each word, and the intercept.

    Dual coordinate descent for the squared hinge loss (Hsieh et al. 2008, doi
    10.1145/1390156.1390208), as LIBLINEAR does it. The intercept is learned as one more
    word, which every text has."""
    weights = {word: 0.0 for example in examples for word in example.words}
    intercept = 0.0
    shares = [0.0] * len(examples)
    for turn in range(_MOST_ROUNDS):
        off = 0.0
        for n in _by_lot(len(examples), turn):
            words, side, slack = examples[n]
            said = intercept + sum([weights[word] * w for word, w in words.items()])
            # The 2 is 1 for the words, whose length is 1, and 1 for the intercept.
            steepness = 2 + slack
            missing = 1 - side * said - slack * shares[n]
            share = max(0.0, shares[n] + missing / steepness)
            change = side * (share - shares[n])
            if not change:
                continue
            off = max(off, abs(change) * steepness)
            shares[n] = share
            intercept += change
            for word, w in words.items():
                weights[word] += change * w
        if off <= _TOLERANCE:
            break
    return weights, intercept


def _by_lot(count: int, turn: int) -> list[int]:
    """The numbers below `count`, shuffled anew each turn and yet the same everywhere.
    In one order that stays, whichever it is, learning takes hundreds of rounds."""
    return sorted(range(count), key=lambda n: sha256(b"%d %d" % (turn, n)).digest())


def _tf_idf(texts: Iterable[str]) -> dict[str, dict[str, float]]:
    """The weight of each word in each text. Every text has length 1."""
    counts = {text: _counted(text) for text in dict.fromkeys(texts)}
    texts_with = Counter(word for row in counts.values() for word in row)
    texts_in_all = sum(1 for row in counts.values() if row)
    rarity = {
        word: math.log((1 + texts_in_all) / (1 + n)) + 1
        for word, n in texts_with.items()
    }
    rows: dict[str, dict[str, float]] = {}
    for text, row in counts.items():
        weights = {word: (1 + math.log(n)) * rarity[word] for word, n in row.items()}
        length = math.hypot(*weights.values())
        rows[text] = {word: w / length for word, w in weights.items()}
    return rows


def _counted(text: str) -> Counter[str]:
    words: list[str] = _WORD.findall(text.lower())
    return Counter(words)
