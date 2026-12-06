"""
Contract tests for birdwatcher.session.pages.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.session.pages import (
    SOURCE_LIMIT,
    Block,
    course_pages,
    page_blocks,
    source_blocks,
)

PAGE = """---
title: A page
---
# Heading

First paragraph,
on two lines.

- a list
- of two

```python
x = 1

y = 2
```
Last line.
"""


def write(folder, path, text):
    file = folder / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def test_the_pages_are_the_sites_markdown_pages_as_the_checks_see_them(tmp_path):
    write(tmp_path, "docs/index.md", "# Home\n")
    write(tmp_path, "docs/Labs/Lab01.md", "# Lab\n")
    write(tmp_path, "docs/_site/copy.md", "# Built\n")  # Jekyll's output
    write(tmp_path, "docs/notes.txt", "not a page\n")
    write(tmp_path, "README.md", "outside the site folder\n")
    assert course_pages(tmp_path) == ["docs/Labs/Lab01.md", "docs/index.md"]


def test_a_page_is_split_into_blocks_with_their_lines(tmp_path):
    write(tmp_path, "docs/page.md", PAGE)
    blocks = page_blocks(tmp_path, "docs/page.md")
    assert [(b.start, b.end) for b in blocks] == [(4, 4), (6, 7), (9, 10), (12, 17)]
    assert blocks[1].text == "First paragraph,\non two lines."
    assert "y = 2" in blocks[3].text  # the code block is kept whole
    assert "Last line." in blocks[3].text  # no blank line after the fence


def test_a_page_that_is_not_there_has_no_blocks(tmp_path):
    assert page_blocks(tmp_path, "docs/missing.md") is None
    write(tmp_path, "docs/notes.txt", "text\n")
    assert page_blocks(tmp_path, "docs/notes.txt") is None
    assert page_blocks(tmp_path, "../outside.md") is None


SOURCE = (
    "function a() {\n  return 1;\n}\n\n\n// two blank lines above\nconst b = a();\n"
)


def test_a_source_file_is_split_at_blank_lines_keeping_every_line(tmp_path):
    write(tmp_path, "docs/js/app.js", SOURCE)
    blocks = source_blocks(tmp_path, "docs/js/app.js")
    assert [(b.start, b.end) for b in blocks] == [(1, 5), (6, 7)]
    assert blocks[0].text == "function a() {\n  return 1;\n}\n\n"  # blanks too


def test_a_source_file_keeps_its_first_lines_and_fences(tmp_path):
    write(tmp_path, "notes.txt", "---\nnot front matter\n```\n\nstill split\n")
    blocks = source_blocks(tmp_path, "notes.txt")
    assert [(b.start, b.end) for b in blocks] == [(1, 4), (5, 5)]


def test_a_source_files_blank_lines_go_with_the_block_above(tmp_path):
    # Lines of spaces are blank too; blank lines at the top open the first block.
    write(tmp_path, "a.py", "\n  \nx = 1\n\t\ny = 2\n")
    blocks = source_blocks(tmp_path, "a.py")
    assert [(b.start, b.end) for b in blocks] == [(1, 4), (5, 5)]


def test_a_source_file_of_blank_lines_is_one_block(tmp_path):
    write(tmp_path, "blank.py", " \n\n")
    assert [(b.start, b.end) for b in source_blocks(tmp_path, "blank.py")] == [(1, 2)]


def test_an_empty_source_file_has_no_blocks(tmp_path):
    write(tmp_path, "empty.css", "")
    assert source_blocks(tmp_path, "empty.css") == []


@pytest.mark.parametrize(
    ("path", "content"),
    [
        ("Labs/a.ipynb", '{"cells": []}'),  # a notebook: its notes only
        ("docs/logo.png", "\x89PNG\x00\x1a"),  # not text
        ("docs/big.js", "x" * (SOURCE_LIMIT + 1)),  # too long to read in a page
    ],
)
def test_some_files_cannot_be_shown_as_source(tmp_path, path, content):
    write(tmp_path, path, content)
    assert source_blocks(tmp_path, path) is None


def test_only_the_courses_own_files_are_shown_as_source(tmp_path):
    write(tmp_path, "course/docs/a.js", SOURCE)
    write(tmp_path, "outside.js", SOURCE)
    course = tmp_path / "course"
    assert source_blocks(course, "../outside.js") is None
    assert source_blocks(course, "docs") is None  # a folder
    assert source_blocks(course, "docs/missing.js") is None


@pytest.mark.parametrize(
    ("line", "held"), [(5, False), (6, True), (7, True), (None, False)]
)
def test_a_block_holds_its_own_lines(line, held):
    assert Block(6, 7, "x").holds(line) is held


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
