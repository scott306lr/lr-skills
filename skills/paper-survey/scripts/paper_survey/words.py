"""How much a text reads like the ones that belong, judged by its words alone.

Naive Bayes on TF-IDF, which has a closed form: no fitting, no chance, nothing to tune
here. It is what ASReview screens with (ELAS u3), with its parameters, and with the
sublinear counts of its newer default (ELAS u5), which spare a list of stop words:
asreview/models/models.py in github.com/asreview/asreview at commit 18ccb07f8e4e.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

_WORD = re.compile(r"\w\w+")
_SMOOTHING = 3.822  # added to what each word weighs in either class
# The few that belong together weigh this much more than the many that do not.
_BALANCE = 1.2


def likeness(
    texts: Sequence[str], like: Sequence[str], unlike: Sequence[str]
) -> list[float]:
    """For each of `texts`, the evidence in its words that it belongs with `like` and
    not with `unlike` (log odds, so a higher number is more like them). With only one of
    the two it is how near a text is to that one or how far from it, and with neither
    all are equal."""
    rows = _tf_idf([*texts, *like, *unlike])
    # An example without a word says nothing.
    inside = [row for text in like if (row := rows[text])]
    outside = [row for text in unlike if (row := rows[text])]
    examples = len(inside) + len(outside)
    share = _BALANCE / (1 + _BALANCE)
    belongs = _sum(inside, examples * share)
    others = _sum(outside, examples * (1 - share))
    smoothed = _SMOOTHING * len({word for row in rows.values() for word in row})
    # Without a single word both sums are 0, and the 1 keeps their ratio defined.
    in_all = [max(1.0, sum(of.values()) + smoothed) for of in (others, belongs)]
    of_any = math.log(in_all[0] / in_all[1])  # the evidence of a word in neither
    evidence = {
        word: of_any
        + math.log(
            (belongs.get(word, 0.0) + _SMOOTHING) / (others.get(word, 0.0) + _SMOOTHING)
        )
        for word in belongs.keys() | others.keys()
    }
    return [
        math.fsum(evidence.get(word, of_any) * n for word, n in rows[text].items())
        for text in texts
    ]


def _tf_idf(texts: Iterable[str]) -> dict[str, dict[str, float]]:
    """What each word weighs in each text: more when it is there often and in few other
    texts. Every text has length one, so a long one says no more than a short one."""
    counts = {text: _counted(text) for text in set(texts)}
    texts_with = Counter(word for row in counts.values() for word in row)
    texts_in_all = sum(1 for row in counts.values() if row)
    rarity = {
        word: math.log((1 + texts_in_all) / (1 + n)) + 1
        for word, n in texts_with.items()
    }
    rows: dict[str, dict[str, float]] = {}
    for text, row in counts.items():
        weights = {word: (1 + math.log(n)) * rarity[word] for word, n in row.items()}
        length = math.sqrt(math.fsum(w * w for w in weights.values()))
        rows[text] = {word: w / length for word, w in weights.items()}
    return rows


def _counted(text: str) -> Counter[str]:
    words: list[str] = _WORD.findall(text.lower())
    return Counter(words)


def _sum(rows: Sequence[Mapping[str, float]], weight: float) -> dict[str, float]:
    """What each word weighs in these texts, which share `weight` equally."""
    total: dict[str, float] = {}
    for row in rows:
        for word, w in row.items():
            total[word] = total.get(word, 0.0) + w
    return {word: w * weight / len(rows) for word, w in total.items()}
