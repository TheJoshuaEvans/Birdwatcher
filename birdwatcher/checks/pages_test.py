"""
Contract tests for birdwatcher.checks.pages.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.checks.pages import (
    CODE,
    FENCE,
    FRONT,
    TEXT,
    front_matter,
    line_kinds,
    page_links,
    prose_lines,
    read_page,
    site_pages,
)

PAGE = """---
title: "Lab 5: ANNs"
author: Brian Bird
---
<h1>Lab 5</h1>
Python
```python
x = 1
```
Done.
"""


def test_site_pages_skip_jekyll_and_hidden_folders(tmp_path):
    for path in ("A.md", "Labs/B.md", "_includes/C.md", ".github/D.md", "Labs/x.txt"):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in site_pages(tmp_path)] == [
        "A.md",
        "Labs/B.md",
    ]


def test_site_pages_skip_the_folders_jekyll_skips(tmp_path):
    for path in ("A.md", "node_modules/pkg/README.md", "vendor/gem/B.md", "Labs/C.md"):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in site_pages(tmp_path)] == [
        "A.md",
        "Labs/C.md",
    ]


def test_saved_copies_of_other_sites_pages_are_not_site_pages(tmp_path):
    for path in (
        "Notes/Article.html",  # saved with its assets beside it
        "Notes/Article_files/frame.html",
        "Labs/Rubric.htm",
        "Labs/Rubric.fld/sheet.html",  # Microsoft Office's way
        "Notes/Own.html",
    ):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    pages = site_pages(tmp_path, suffixes=(".html", ".htm"))
    assert [p.relative_to(tmp_path).as_posix() for p in pages] == ["Notes/Own.html"]


def test_site_pages_can_include_other_kinds_of_page(tmp_path):
    for path in ("A.md", "Labs/B.html", "_layouts/C.html", "Labs/x.txt"):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    pages = site_pages(tmp_path, suffixes=(".md", ".html"))
    assert [p.relative_to(tmp_path).as_posix() for p in pages] == [
        "A.md",
        "Labs/B.html",
    ]


def test_read_page_uses_newlines_only(tmp_path):
    page = tmp_path / "A.md"
    page.write_bytes(b"one\r\ntwo\r\n")
    assert read_page(page) == "one\ntwo\n"


def test_line_kinds_tell_front_matter_fences_code_and_text_apart():
    kinds = [kind for kind, _ in line_kinds(PAGE)]
    assert kinds == [FRONT] * 4 + [TEXT, TEXT, FENCE, CODE, FENCE, TEXT, TEXT]


def test_a_fence_inside_a_list_item_may_be_indented_deeper():
    text = (
        '1. Add this:\n\n      ```html\n      <link href="a.css">\n      ```\n\nDone.\n'
    )
    assert [kind for kind, _ in line_kinds(text)] == [
        TEXT,
        TEXT,
        FENCE,
        CODE,
        FENCE,
        TEXT,
        TEXT,
        TEXT,
    ]


def test_an_unclosed_fence_runs_to_the_end():
    kinds = [kind for kind, _ in line_kinds("text\n```\ncode\nmore")]
    assert kinds == [TEXT, FENCE, CODE, CODE]


def test_a_longer_fence_needs_a_matching_closer():
    kinds = [kind for kind, _ in line_kinds("````\n```\nstill code\n````\nprose")]
    assert kinds == [FENCE, CODE, CODE, FENCE, TEXT]


def test_prose_lines_keep_line_numbers():
    lines = prose_lines(PAGE)
    assert len(lines) == PAGE.count("\n") + 1
    assert lines[4] == "<h1>Lab 5</h1>" and lines[7] == "" and lines[9] == "Done."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (PAGE, {"title": '"Lab 5: ANNs"', "author": "Brian Bird"}),
        ("---\n---\nbody", {}),
        ("no front matter\n---\n", None),
        ("---\ntitle: A\n  nested: x\n- item\n---\n", {"title": "A"}),
    ],
    ids=["keys", "empty-block", "none", "nested-ignored"],
)
def test_front_matter_reads_top_level_keys(text, expected):
    assert front_matter(text) == expected


@pytest.mark.parametrize(
    ("line", "targets"),
    [
        ("See [the lab](Labs/Lab05.md) now.", ["Labs/Lab05.md"]),
        ('[Docs](https://example.com/a "Title")', ["https://example.com/a"]),
        ("[Spaced](<My Page.md>)", ["My Page.md"]),
        ("![A chart](Images/chart.png)", ["Images/chart.png"]),
        ("[![badge](b.svg)](https://ci.example)", ["b.svg", "https://ci.example"]),
        ("[ref]: https://example.com/ref", ["https://example.com/ref"]),
        ('<a href="Page.html#top">x</a>', ["Page.html#top"]),
        ("<img src='Images/a.png' alt='a'>", ["Images/a.png"]),
        ("[one](a.md) and [two](b.md)", ["a.md", "b.md"]),
    ],
    ids=[
        "link",
        "titled",
        "angle-brackets",
        "image",
        "image-in-link",
        "reference",
        "href",
        "src",
        "two",
    ],
)
def test_page_links_finds_links_and_images(line, targets):
    assert page_links(f"Intro\n{line}\n") == [(2, target) for target in targets]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[^1]: In Keras, layers are objects.\n", []),
        ("[^2]: See [the guide](guide.md).\n", [(1, "guide.md")]),
        ("Use `[x](not-a-link.md)` in code.\n", []),
        ("```\n[x](in-a-fence.md)\n```\n", []),
        ("---\nlink: '[x](front.md)'\n---\n", []),
        ("Plain [brackets] and (parentheses).\n", []),
    ],
    ids=[
        "footnote",
        "link-in-footnote",
        "inline-code",
        "fence",
        "front-matter",
        "plain",
    ],
)
def test_page_links_leaves_out_what_is_not_a_link(text, expected):
    assert page_links(text) == expected


# The link checks ask about every page on every check: each answer must follow
# the text asked about, whatever was asked before.


def test_page_links_follows_a_changed_text():
    assert page_links("[a](one.md)\n") == [(1, "one.md")]
    assert page_links("[a](two.md)\n") == [(1, "two.md")]


def test_page_links_reads_the_same_text_as_html_or_markdown_apart():
    text = '[a](one.md) <a href="two.html">b</a>\n'
    assert page_links(text) == [(1, "one.md"), (1, "two.html")]
    assert page_links(text, html=True) == [(1, "two.html")]
    assert page_links(text) == [(1, "one.md"), (1, "two.html")]


def test_page_links_answers_can_be_changed_by_the_caller():
    links = page_links("[a](one.md)\n")
    links.append((9, "mine"))
    assert page_links("[a](one.md)\n") == [(1, "one.md")]


@pytest.mark.parametrize(
    ("line", "html"),
    [
        ('<a href="https://code.visualstudio.com ">VS Code</a>', False),
        ('<a href="https://code.visualstudio.com ">VS Code</a>', True),
        ('<a href=" https://code.visualstudio.com\t">VS Code</a>', True),
        ("[VS Code](<https://code.visualstudio.com >)", False),
    ],
    ids=["in-markdown", "in-html", "both-sides", "angled"],
)
def test_page_links_drop_spaces_around_a_target_as_browsers_do(line, html):
    assert page_links(f"{line}\n", html=html) == [(1, "https://code.visualstudio.com")]


def test_page_links_in_html_leave_out_code_examples():
    text = (
        '<pre class="md-fences">&lt;link href="mobile.css"&gt;\n'
        '<span>&lt;img src="x.png"&gt;</span></pre>\n'
        '<p>Use <code>href="landscape.css"</code> or <a href="real.html">this</a></p>\n'
    )
    assert page_links(text, html=True) == [(3, "real.html")]


def test_page_links_in_html_reads_only_attributes_outside_styles_and_scripts():
    text = (
        "<style>\n"
        '[contenteditable="true"]:active, a { color: red }\n'
        "a { background: url(skip.png) }\n"
        "</style>\n"
        '<p>[Not](markdown.md) <a href="Page.html">x</a></p>\n'
        '<script>var s = "<img src=\'skip.png\'>";</script> <img src="a.png">\n'
        "```\n"
        '<a href="after-backticks.html">y</a>\n'
    )
    assert page_links(text, html=True) == [
        (5, "Page.html"),
        (6, "a.png"),
        (8, "after-backticks.html"),
    ]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
