from new_comments import new_comments, read


def refused(old: dict[str, str], new: dict[str, str]) -> list[str]:
    before = {path: read(text.encode()) for path, text in old.items()}
    after = {path: read(text.encode()) for path, text in new.items()}
    return new_comments(before, after)


def test_a_new_comment_is_refused_where_it_stands() -> None:
    new = {"a.py": "A = 1\nB = 2  # why\n"}
    assert refused({"a.py": "A = 1\n"}, new) == ["a.py:2: # why"]


def test_an_old_comment_may_stay_or_move() -> None:
    old = {"a.py": "# Old.\nA = 1\n", "b.py": "B = 1\n"}
    assert not refused(old, {"a.py": "B = 0\n# Old.\nA = 2\n"})
    assert not refused(
        old, {"a.py": "A = 1\n", "b.py": "def b():\n    # Old.\n    b()\n"}
    )
    assert not refused({"a.py": old["a.py"]}, {"renamed.py": old["a.py"]})


def test_a_copy_of_a_comment_is_new() -> None:
    old = {"a.py": "# Old.\nA = 1\n"}
    assert len(refused(old, {"a.py": "# Old.\nA = 1\n# Old.\nB = 1\n"})) == 1


def test_a_comment_may_be_replaced_by_one_with_no_more_lines() -> None:
    old = {"a.py": "# One\n# two.\nA = 1\n"}
    assert not refused(old, {"a.py": "# Better.\nA = 1\n"})
    assert not refused(old, {"a.py": "# Better\n# still.\nA = 1\n"})
    assert len(refused(old, {"a.py": "# Now\n# it is\n# three.\nA = 1\n"})) == 3


def test_an_empty_line_in_a_comment_does_not_split_it() -> None:
    old = "# a\n#\n# b\n# c\nA = 1\n"
    assert not refused({"a.py": old}, {"a.py": "# x\n# y\n#\n# z\nA = 1\n"})


def test_a_comment_that_goes_does_not_pay_for_one_elsewhere() -> None:
    old = "# Measured: 3 s.\nA = 1\nB = 2\nC = 3\n"
    new = "A = 1\nB = 2\n# Set C.\nC = 3\n"
    assert refused({"a.py": old}, {"a.py": new}) == ["a.py:3: # Set C."]


def test_a_comment_that_moves_makes_no_room() -> None:
    old = "# Old.\nA = 1\nB = 2\n"
    new = "# New.\nA = 1\nB = 2\n# Old.\n"
    assert refused({"a.py": old}, {"a.py": new}) == ["a.py:1: # New."]


def test_a_link_covers_the_lines_of_its_own_comment() -> None:
    linked = "# One per 3 s,\n# says https://example.com\nA = 1\n"
    assert not refused({}, {"a.py": linked})
    assert refused({}, {"a.py": linked.replace("A = 1", "A = 1  # why")})
    assert refused({}, {"a.py": f"B = 1  # why\n{linked}"})


def test_what_a_tool_reads_may_be_new() -> None:
    for text in (
        "#!/usr/bin/env python3",
        "# -*- coding: utf-8 -*-",
        "# %% load",
        "# fmt: skip",
        "# noqa: F401",
        "# type: ignore",
        '# /// script\n# dependencies = ["rich"]\n# ///',
    ):
        assert not refused({}, {"a.py": f"{text}\nA = 1\n"}), text
    assert refused({}, {"a.py": "# type of paper\nA = 1\n"})


def test_only_comments_count() -> None:
    assert not refused({}, {"a.py": 'A = "# text"\nB = """\n# text\n"""\n'})


def test_code_that_does_not_parse_is_left_to_the_linter() -> None:
    assert not refused({}, {"a.py": "A = (\n"})
