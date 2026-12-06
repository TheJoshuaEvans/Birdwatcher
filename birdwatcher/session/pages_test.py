"""
Contract tests for birdwatcher.session.pages.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.session.pages import Block, course_pages, page_blocks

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


@pytest.mark.parametrize(
    ("line", "held"), [(5, False), (6, True), (7, True), (None, False)]
)
def test_a_block_holds_its_own_lines(line, held):
    assert Block(6, 7, "x").holds(line) is held


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
