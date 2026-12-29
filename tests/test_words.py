from __future__ import annotations

import pytest
from paper_survey.words import likeness

TEXTS = [
    "Speculative decoding of large language models",
    "Speculative sampling, and sampling again",
    "Vision transformers for medical images",
    "Ein Überblick",
]
LIKE = [
    "Fast decoding with speculative sampling",
    "Draft models for language models",
]
UNLIKE = [
    "Medical images and transformers",
    "A survey of vision",
    "Images images images",
]


def test_the_evidence_is_that_of_a_reference_implementation() -> None:
    # From scikit-learn 1.10: TfidfVectorizer(sublinear_tf=True) on all nine texts, then
    # MultinomialNB(alpha=3.822, fit_prior=False), with the examples weighted as
    # asreview/models/balancers.py does for a ratio of 1.2.
    expected = [0.13633109, 0.05104111, -0.23370365, -0.03676243]
    assert likeness(TEXTS, LIKE, UNLIKE) == pytest.approx(expected, abs=1e-8)


def best(scores: list[float]) -> str:
    return TEXTS[scores.index(max(scores))]


def test_examples_of_one_kind_are_enough() -> None:
    assert best(likeness(TEXTS, ["decoding"], [])) == TEXTS[0]
    against = likeness(TEXTS, [], ["speculative sampling", "language", "überblick"])
    assert best(against) == TEXTS[2]


@pytest.mark.parametrize("example", [[], [""], ["?", " "]])
def test_without_a_word_to_learn_from_all_are_equal(example: list[str]) -> None:
    assert likeness(TEXTS, example, []) == [0.0] * len(TEXTS)


def test_an_example_without_a_word_changes_nothing() -> None:
    told = likeness(TEXTS, [*LIKE, ""], ["?", *UNLIKE])
    assert told == pytest.approx(likeness(TEXTS, LIKE, UNLIKE))


def test_a_text_without_a_word_is_neither_like_nor_unlike() -> None:
    assert likeness(["", "..."], LIKE, UNLIKE) == [0.0, 0.0]
    assert likeness([""], [""], ["?"]) == [0.0]
