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


def test_the_scores_are_those_of_a_reference_implementation() -> None:
    # From scikit-learn 1.10: TfidfVectorizer(sublinear_tf=True) on all nine texts, then
    # LinearSVC(C=0.024, tol=1e-12, max_iter=100_000), with the examples weighted as
    # asreview/models/balancers.py does for a ratio of 9.242.
    expected = [0.20093047, 0.17496802, 0.14522097, 0.14131734]
    assert likeness(TEXTS, LIKE, UNLIKE) == pytest.approx(expected, abs=1e-4)


def test_an_example_that_is_clear_already_teaches_no_more() -> None:
    # From the same reference. "cat dog" is past the edge of the gap: it has no share.
    like = ["cat", "dog", "cat dog"]
    unlike = [f"train {n}00" for n in range(200)]
    texts = [*like, "cat train", "ship", *unlike]
    expected = [0.788254, 0.788254, 1.044964, 0.736823, 0.167652]
    assert likeness(texts, like, unlike)[:5] == pytest.approx(expected, abs=1e-3)


def test_the_order_of_the_examples_changes_nothing() -> None:
    scores = likeness(TEXTS, LIKE, UNLIKE)
    turned = likeness(TEXTS, LIKE[::-1], UNLIKE[::-1])
    assert turned == pytest.approx(scores, abs=1e-4)


def test_a_text_that_is_an_example_of_both_is_between_the_two() -> None:
    both = "Images of fast decoding"
    texts = [LIKE[0], both, UNLIKE[2]]
    liked, of_both, unliked = likeness(texts, [*LIKE, both], [*UNLIKE, both])
    assert liked > of_both > unliked


def best(scores: list[float]) -> str:
    return TEXTS[scores.index(max(scores))]


def test_examples_of_one_kind_are_enough() -> None:
    near = likeness(TEXTS, ["decoding"], [])
    assert best(near) == TEXTS[0]
    assert near[1] == near[2] == near[3]
    against = likeness(TEXTS, [], ["speculative sampling", "language", "überblick"])
    assert best(against) == TEXTS[2]


@pytest.mark.parametrize("example", [[], [""], ["?", " "]])
def test_without_a_word_to_learn_from_all_are_equal(example: list[str]) -> None:
    assert likeness(TEXTS, example, []) == [0.0] * len(TEXTS)


def test_an_example_without_a_word_changes_nothing() -> None:
    told = likeness(TEXTS, [*LIKE, ""], ["?", *UNLIKE])
    assert told == pytest.approx(likeness(TEXTS, LIKE, UNLIKE))


def test_texts_without_a_known_word_are_all_equal() -> None:
    [some, *others] = likeness(["", "...", "Zebra crossing"], LIKE, UNLIKE)
    assert others == [some, some]
    assert likeness([""], [""], ["?"]) == [0.0]
