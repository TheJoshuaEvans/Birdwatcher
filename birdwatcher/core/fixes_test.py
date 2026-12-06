"""
Contract tests for birdwatcher.core.fixes.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.core.findings import Edit, Fix
from birdwatcher.core.fixes import (
    FixError,
    TextEdit,
    apply_fix,
    edit_strings,
    undo_fix,
)

ORIGINAL = "# Café\r\n[a](#bad) and [b](#bad)\r\n[c](#bad)\r\nlast line, no newline"
FIX = Fix(line=2, before="#bad", after="#good")


def write(tmp_path, text=ORIGINAL):
    file = tmp_path / "Page.md"
    file.write_bytes(text.encode("utf-8"))
    return file


def test_apply_replaces_the_first_occurrence_on_that_line_only(tmp_path):
    file = write(tmp_path)
    apply_fix(file, FIX)
    expected = ORIGINAL.replace("[a](#bad)", "[a](#good)")
    assert file.read_bytes() == expected.encode("utf-8")


def test_lines_are_counted_by_newlines_only(tmp_path):
    # A Unicode line separator inside a line must not shift the line count.
    file = write(tmp_path, "intro still line one\n[a](#bad)\n")
    apply_fix(file, Fix(line=2, before="#bad", after="#good"))
    assert file.read_text(encoding="utf-8") == "intro still line one\n[a](#good)\n"


def test_undo_restores_the_file_exactly(tmp_path):
    file = write(tmp_path)
    apply_fix(file, FIX)
    undo_fix(file, FIX)
    assert file.read_bytes() == ORIGINAL.encode("utf-8")


@pytest.mark.parametrize(
    ("fix", "where"),
    [
        (Fix(line=9, before="#bad", after="#good"), "9"),
        (Fix(line=1, before="#bad", after="#good"), "#bad"),
    ],
    ids=["no-such-line", "text-not-on-line"],
)
def test_apply_refuses_when_the_file_has_changed(tmp_path, fix, where):
    file = write(tmp_path)
    with pytest.raises(FixError, match=where):
        apply_fix(file, fix)
    assert file.read_bytes() == ORIGINAL.encode("utf-8")


def test_undo_refuses_when_the_line_changed_since_the_fix(tmp_path):
    file = write(tmp_path)
    with pytest.raises(FixError, match="#good"):
        undo_fix(file, FIX)
    assert file.read_bytes() == ORIGINAL.encode("utf-8")


TWO_LINES = Fix(1, "Python", "", also=(Edit(3, "```", "```python"),))


def test_a_fix_with_further_edits_changes_every_line(tmp_path):
    file = tmp_path / "Page.md"
    file.write_bytes(b"Python\r\n\r\n```\r\nx = 1\r\n```\r\n")
    apply_fix(file, TWO_LINES)
    assert file.read_bytes() == b"\r\n\r\n```python\r\nx = 1\r\n```\r\n"
    undo_fix(file, TWO_LINES)
    assert file.read_bytes() == b"Python\r\n\r\n```\r\nx = 1\r\n```\r\n"


def test_a_fix_with_further_edits_is_all_or_nothing(tmp_path):
    file = tmp_path / "Page.md"
    original = b"Python\n\n~~~\nx = 1\n~~~\n"  # line 3 no longer holds ```
    file.write_bytes(original)
    with pytest.raises(FixError):
        apply_fix(file, TWO_LINES)
    assert file.read_bytes() == original


# Exact-search replacements (edit_strings)


def replaced(text, edits):
    """Make the replacements as an editor's exact search would, in "\\n"
    text, refusing any `old` that does not occur exactly once."""
    text = text.replace("\r\n", "\n")
    for edit in edits:
        first = text.find(edit.old)
        assert first >= 0, f"{edit.old!r} is not in the file"
        assert text.find(edit.old, first + 1) < 0, f"{edit.old!r} is not unique"
        text = text[:first] + edit.new + text[first + len(edit.old) :]
    return text


def fixed(tmp_path, text, fix):
    """What apply_fix writes, in "\\n" text."""
    file = write(tmp_path, text)
    apply_fix(file, fix)
    return file.read_bytes().decode("utf-8").replace("\r\n", "\n")


EDITED_FILES = [
    ("one\ntwo teh three\nfour\n", Fix(2, "teh", "the")),
    (ORIGINAL, FIX),
    ("teh start\nsay teh now\n", Fix(2, "teh", "the")),
    ("x\nteh\ny\nteh\nz\n", Fix(4, "teh", "the")),
    ("a\r\nsame\r\nb\r\nsame\r\nc", Fix(4, "same", "other")),
    (
        "Python\n```\nprint(1)\n```\n",
        Fix(1, "Python", "", also=(Edit(2, "```", "```python"),)),
    ),
    ("one two one two\n", Fix(1, "one", "1", also=(Edit(1, "two", "2"),))),
]


@pytest.mark.parametrize(("text", "fix"), EDITED_FILES)
def test_replacements_give_what_the_fix_writes(tmp_path, text, fix):
    assert replaced(text, edit_strings(text, fix)) == fixed(tmp_path, text, fix)


def test_a_change_unique_in_the_file_is_just_the_change():
    edits = edit_strings("one\ntwo teh three\nfour\n", Fix(2, "teh", "the"))
    assert edits == (TextEdit("teh", "the"),)


def test_a_repeated_change_takes_in_enough_of_its_line_to_be_unique():
    [edit] = edit_strings(ORIGINAL, FIX)
    assert "#bad" in edit.old
    assert "\n" not in edit.old
    assert edit.old in "[a](#bad) and [b](#bad)"


def test_a_repeated_line_takes_in_its_neighbours():
    [edit] = edit_strings("x\nteh\ny\nteh\nz\n", Fix(4, "teh", "the"))
    assert "\n" in edit.old


def test_lines_in_a_replacement_are_joined_as_editors_show_them():
    [edit] = edit_strings("a\r\nsame\r\nb\r\nsame\r\nc", Fix(4, "same", "other"))
    assert "\r" not in edit.old + edit.new


def test_edits_of_one_line_are_one_replacement():
    fix = Fix(1, "one", "1", also=(Edit(1, "two", "2"),))
    assert len(edit_strings("one two one two\n", fix)) == 1


def test_edits_of_two_lines_are_two_replacements_in_order():
    fix = Fix(1, "Python", "", also=(Edit(3, "```", "```python"),))
    text = "Python\nprose\n```\nprint(1)\n```\n"
    edits = edit_strings(text, fix)
    assert len(edits) == 2
    assert text.index(edits[0].old) < text.index(edits[1].old)


@pytest.mark.parametrize(
    "fix", [Fix(9, "teh", "the"), Fix(2, "gone", "x")], ids=["no line", "no text"]
)
def test_a_fix_that_no_longer_applies_has_no_replacements(fix):
    with pytest.raises(FixError):
        edit_strings("one\ntwo teh three\n", fix)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
