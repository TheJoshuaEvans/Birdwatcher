"""
Applying and undoing fixes in course files.

A fix edits one line of one file and nothing else: the file keeps its
encoding (UTF-8), its line endings and every other character.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import os
from dataclasses import dataclass
from pathlib import Path


class FixError(Exception):
    """A fix (or its undo) cannot be applied because the file has changed: the
    line is gone or no longer holds the expected text. The message says which."""


@dataclass(frozen=True)
class TextEdit:
    """
    A replacement an editor can make by exact search, such as a coding
    agent's edit tool: `old` occurs exactly once in the file.

    Attributes:
        old (str): The text to find.
        new (str): What it becomes.
    """

    old: str
    new: str


def edit_strings(text, fix):
    """
    A fix as exact-search replacements. Each `old` holds a changed line's
    change and as little around it as makes it occur exactly once in the
    file: a word or more of the line first, then the whole line, then
    neighbouring lines. Edits of one line become one replacement. Making the
    replacements one after another gives what apply_fix writes. Replacements
    that span lines use "\\n" line breaks, as editors show a file; one-line
    replacements never hold a line's "\\r".

    Args:
        text (str): The file's text, as read (any line endings).
        fix (Fix): The fix.

    Returns:
        tuple[TextEdit, ...]: The replacements, in the file's order.

    Raises:
        FixError: The fix no longer applies (as apply_fix would refuse it).
    """
    lines = text.split("\n")
    edits = _edits(fix)
    _check_applies(lines, edits, "The file")
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    windows = []
    for index, new_line in sorted(_changed_lines(lines, edits).items()):
        old_line = lines[index]
        same_start = _common_prefix(old_line, new_line)
        same_end = _common_prefix(
            old_line[same_start:][::-1], new_line[same_start:][::-1]
        )
        start = starts[index] + same_start
        end = starts[index] + len(old_line) - same_end
        change = (start, end, new_line[same_start : len(new_line) - same_end])
        # Start from the fix's own words ("teh"), not just the changed letters
        # ("eh"), so the replacement reads as the fix does.
        for line, old, _ in edits:
            if line - 1 == index:
                at = starts[index] + old_line.find(old)
                start, end = min(start, at), max(end, at + len(old))
        first, last = _unique_window(text, lines, starts, index, start, end)
        windows.append((first, last, [change]))
    merged = []
    for first, last, changes in windows:
        if merged and first < merged[-1][1]:
            before = merged[-1]
            merged[-1] = (before[0], max(before[1], last), before[2] + changes)
        else:
            merged.append((first, last, changes))
    return tuple(_text_edit(text, *window) for window in merged)


def _occurs_once(text, piece):
    first = text.find(piece)
    return first >= 0 and text.find(piece, first + 1) < 0


def _common_prefix(one, other):
    size = 0
    while size < min(len(one), len(other)) and one[size] == other[size]:
        size += 1
    return size


def _unique_window(text, lines, starts, index, start, end):
    """The smallest (start, end) around a line's change whose text occurs once:
    a word more on each side at a time, then whole lines around it."""
    low = starts[index]
    high = low + len(lines[index].removesuffix("\r"))
    while not (start < end and _occurs_once(text, text[start:end])):
        if start == low and end == high:
            break
        start, end = _word_before(text, start, low), _word_after(text, end, high)
    else:
        return start, end
    first = last = index
    while True:
        start = starts[first]
        end = starts[last] + len(lines[last].removesuffix("\r"))
        whole_file = first == 0 and last == len(lines) - 1
        if whole_file or (start < end and _occurs_once(text, text[start:end])):
            return start, end
        first, last = max(first - 1, 0), min(last + 1, len(lines) - 1)


def _word_before(text, start, low):
    while start > low and text[start - 1].isspace():
        start -= 1
    while start > low and not text[start - 1].isspace():
        start -= 1
    return start


def _word_after(text, end, high):
    while end < high and text[end].isspace():
        end += 1
    while end < high and not text[end].isspace():
        end += 1
    return end


def _text_edit(text, first, last, changes):
    old = new = text[first:last]
    for start, end, replacement in sorted(changes, reverse=True):
        new = new[: start - first] + replacement + new[end - first :]
    return TextEdit(old.replace("\r\n", "\n"), new.replace("\r\n", "\n"))


def apply_fix(file, fix):
    """
    Apply a fix: replace the first occurrence of fix.before on fix.line with
    fix.after, and likewise for each edit in fix.also. Every line is checked
    before any is changed, so a fix applies wholly or not at all.

    Args:
        file (Path): The finding's file.
        fix (Fix): The fix.

    Raises:
        FixError: The file has no such line, or the line does not contain
            fix.before. The file is then left unchanged.
    """
    _replace_lines(Path(file), _edits(fix))


def undo_fix(file, fix):
    """
    Undo a fix: replace the first occurrence of fix.after on fix.line with
    fix.before, and likewise for each edit in fix.also, wholly or not at all.

    Args:
        file (Path): The finding's file.
        fix (Fix): The fix that was applied.

    Raises:
        FixError: The file has no such line, or the line does not contain
            fix.after (it changed since the fix). The file is then left
            unchanged.
    """
    _replace_lines(Path(file), _edits(fix, undo=True))


def _edits(fix, undo=False):
    """A fix's (line, old, new) replacements: its own line, then `also`;
    undoing swaps old and new."""
    edits = [(fix.line, fix.before, fix.after)]
    edits += [(edit.line, edit.before, edit.after) for edit in fix.also]
    return [(line, new, old) for line, old, new in edits] if undo else edits


def _check_applies(lines, edits, name):
    """Raise FixError unless every edit's line exists and holds its old text."""
    for line, old, _ in edits:
        if not 1 <= line <= len(lines):
            raise FixError(f"{name} has no line {line} any more.")
        if old not in lines[line - 1]:
            raise FixError(f"Line {line} of {name} no longer contains '{old}'.")


def _changed_lines(lines, edits):
    """{line index: the line after its edits, made in order}."""
    changed = {}
    for line, old, new in edits:
        changed[line - 1] = changed.get(line - 1, lines[line - 1]).replace(old, new, 1)
    return changed


def _replace_lines(file, edits):
    # Bytes in and out, so line endings and encoding come back exactly as found.
    # Lines are split on "\n" only (as the checks count them): splitlines()
    # would also split on form feeds and Unicode line separators.
    lines = file.read_bytes().decode("utf-8").split("\n")
    _check_applies(lines, edits, file.name)  # before anything changes: all or nothing
    for index, new_line in _changed_lines(lines, edits).items():
        lines[index] = new_line
    # Write beside the file, then swap it in, so a failure never leaves half a file.
    temporary = file.with_name(f".{file.name}.birdwatcher-fix")
    temporary.write_bytes("\n".join(lines).encode("utf-8"))
    os.replace(temporary, file)
