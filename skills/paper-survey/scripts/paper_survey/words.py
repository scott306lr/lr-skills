"""How much a text reads like the ones that belong, judged by its words alone.

A linear SVM on TF-IDF: a weight for each word, such that the texts that belong and
those that do not lie as far apart as can be. ASReview screens with it by default (ELAS
u5: asreview/models/models.py in github.com/asreview/asreview at commit 18ccb07f8e4e),
and its parameters are used here. It counts pairs of words too, which was not clearly
better and takes three times as long. evals/README.md has the comparison with naive
Bayes, which was here before.
"""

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
# The few that belong together weigh this much more than the many that do not.
_BALANCE = 9.242
# Learning ends after a round in which no example was off by more than this. That took
# at most 14 rounds, with 2 to 5000 examples from 17 surveys and reviews, and put no
# paper more than 7 places from where scikit-learn has it. Each round comes closer, so
# should the last one allowed come first, what was learned by then is used.
_CLOSE = 0.001
_MOST_ROUNDS = 100


class _Example(NamedTuple):
    words: dict[str, float]
    side: int  # 1 when it belongs, else -1
    slack: float  # the less it weighs, the more slack: 1 / (2 * its cost)


def likeness(
    texts: Sequence[str], like: Sequence[str], unlike: Sequence[str]
) -> list[float]:
    """For each of `texts`, how far its words put it on the side of `like` and not on
    that of `unlike`: a higher number is more like them. With only one of the two it is
    how near a text is to that one or how far from it, and with neither all are equal.
    The same texts in the same order get the same numbers each time, but for the last
    digits, which may differ between versions of Python."""
    rows = _tf_idf([*texts, *like, *unlike])
    # An example without a word says nothing.
    inside = [row for text in like if (row := rows[text])]
    outside = [row for text in unlike if (row := rows[text])]
    # All examples together cost as much as if each had a weight of 1.
    whole = 2 * _COST * (len(inside) + len(outside)) / (1 + _BALANCE)
    examples = [
        *(_Example(row, 1, len(inside) / (whole * _BALANCE)) for row in inside),
        *(_Example(row, -1, len(outside) / whole) for row in outside),
    ]
    evidence, start = _learn(examples)
    return [
        start + math.fsum(evidence.get(word, 0.0) * n for word, n in rows[text].items())
        for text in texts
    ]


def _learn(examples: Sequence[_Example]) -> tuple[dict[str, float], float]:
    """What each word says for a text that has it, and what is said of any text.

    Dual coordinate descent for the squared hinge loss (Hsieh et al. 2008, doi
    10.1145/1390156.1390208), as LIBLINEAR does it. The evidence is a sum of the
    examples, which take turns: each gets the share in it that is best while those of
    the others stay. What is said of any text is learned as one more word, which every
    text has. With examples of one side alone the evidence comes near their sum, or the
    opposite of it, so a survey can start from what was asked for."""
    evidence = {word: 0.0 for example in examples for word in example.words}
    of_any = 0.0
    shares = [0.0] * len(examples)
    for turn in range(_MOST_ROUNDS):
        off = 0.0
        for n in _by_lot(len(examples), turn):
            words, side, slack = examples[n]
            said = of_any + sum([evidence[word] * w for word, w in words.items()])
            steepness = 2 + slack  # 1 for the words, whose length is 1, and 1 for any
            missing = 1 - side * said - slack * shares[n]
            share = max(0.0, shares[n] + missing / steepness)
            change = side * (share - shares[n])
            if not change:
                continue
            off = max(off, abs(change) * steepness)
            shares[n] = share
            of_any += change
            for word, w in words.items():
                evidence[word] += change * w
        if off <= _CLOSE:
            break
    return evidence, of_any


def _by_lot(count: int, turn: int) -> list[int]:
    """The numbers below `count` in an order that looks like chance, another one each
    turn, and is the same everywhere. In an order that stays, whichever it is, learning
    takes hundreds of rounds."""
    return sorted(range(count), key=lambda n: sha256(b"%d %d" % (turn, n)).digest())


def _tf_idf(texts: Iterable[str]) -> dict[str, dict[str, float]]:
    """What each word weighs in each text: more when it is there often and in few other
    texts. Every text has length one, so a long one says no more than a short one."""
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
