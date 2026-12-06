"""
Contract tests for birdwatcher.ui.web.render.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
import sys

import pytest

from birdwatcher.core.findings import Edit, Finding, Fix, Severity
from birdwatcher.session.pages import Block
from birdwatcher.ui.web.render import (
    fixed_lines,
    marked_line,
    render_markdown,
    render_page,
    render_source,
)

FIXED = Finding("links", Severity.ERROR, "a.md", 3, "m", Fix(3, "#old", "#new"))


def test_markdown_is_rendered():
    html = render_markdown(
        "# Title\n\nSome *words*.\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    )
    assert "<h1>Title</h1>" in html
    assert "<em>words</em>" in html
    assert "<table>" in html


@pytest.mark.parametrize(
    "hostile",
    [
        "<script>alert(1)</script>",
        '<img src="x.png" onerror="alert(1)">',
        "[click](javascript:alert(1))",
        '<iframe src="https://example.org"></iframe>',
    ],
)
def test_rendered_pages_cannot_run_anything(hostile):
    html = render_markdown(f"Before.\n\n{hostile}\n\nAfter.")
    for danger in ("<script", "onerror", "javascript:", "<iframe"):
        assert danger not in html
    assert "After." in html


def test_a_line_is_escaped_with_its_problem_marked():
    assert marked_line("see <b>[x](#bad)</b>", (11, 15)) == (
        "see &lt;b&gt;[x](<mark>#bad</mark>)&lt;/b&gt;"
    )
    assert marked_line("a < b", None) == "a &lt; b"


def test_a_fix_shows_the_whole_line_with_only_the_change_marked():
    before, after = fixed_lines(["one", "two", "[go](#old) & on"], FIXED)
    assert before == ["[go](<del>#old</del>) &amp; on"]
    assert after == ["[go](<ins>#new</ins>) &amp; on"]


def test_an_applied_fix_is_found_by_its_new_text():
    lines = ["one", "two", "[go](#new) & on"]  # the file now holds the fix
    before, after = fixed_lines(lines, FIXED)
    assert before == ["[go](<del>#old</del>) &amp; on"]
    assert after == ["[go](<ins>#new</ins>) &amp; on"]


def test_a_fix_elsewhere_or_without_its_text_shows_no_lines():
    assert fixed_lines(["one", "two", "nothing here"], FIXED) is None
    other_line = Finding(
        "links", Severity.ERROR, "a.md", 2, "m", Fix(3, "#old", "#new")
    )
    assert fixed_lines(["one", "two", "[go](#old)"], other_line) is None
    assert fixed_lines(["one"], FIXED) is None  # the file is shorter now


LABEL = Finding(
    "labels",
    Severity.WARNING,
    "a.md",
    1,
    "m",
    Fix(1, "Bash", "", also=(Edit(2, "```", "```bash"),)),
)


def test_a_fix_over_several_lines_shows_each_old_line_then_each_new_one():
    before, after = fixed_lines(["Bash", "```", "echo hi", "```"], LABEL)
    assert before == ["<del>Bash</del>", "<del>```</del>"]
    assert after == ["<ins></ins>", "<ins>```bash</ins>"]


def test_an_applied_fix_that_emptied_its_line_still_shows():
    before, after = fixed_lines(["", "```bash", "echo hi", "```"], LABEL)
    assert before == ["<del>Bash</del>", "<del>```</del>"]
    assert after == ["<ins></ins>", "<ins>```bash</ins>"]


# A whole page, as the course's site shows it (kramdown, plus the site's own
# scripts for [TOC] and Mermaid)


def page(*texts):
    return [Block(n, n, text) for n, text in enumerate(texts, start=1)]


def image_sources(html):
    return re.findall(r'<img[^>]*\bsrc="([^"]*)"', str(html))


@pytest.mark.parametrize(
    ("written", "served"),
    [
        ("Images/a.png", "/course-file/docs/Notes/Images/a.png"),
        ("../Images/a.png", "/course-file/docs/Images/a.png"),
        ("./b.webp", "/course-file/docs/Notes/b.webp"),
        ("Images/my%20pic.png", "/course-file/docs/Notes/Images/my%20pic.png"),
    ],
)
def test_a_pages_own_images_come_from_the_course(written, served):
    [html] = render_page(page(f"![a picture]({written})"), "docs/Notes/Page.md")
    assert image_sources(html) == [served]


def test_html_images_come_from_the_course_too():
    [html] = render_page(page('<img src="Images/a.png" alt="x">'), "docs/Notes/Page.md")
    assert image_sources(html) == ["/course-file/docs/Notes/Images/a.png"]


@pytest.mark.parametrize(
    "written",
    ["https://example.org/a.png", "/Images/a.png", "../../../outside.png"],
    ids=["other site", "site root", "outside the course"],
)
def test_other_images_are_left_as_they_are(written):
    [html] = render_page(page(f"![a]({written})"), "docs/Page.md")
    assert image_sources(html) == [written]


def test_without_a_page_images_are_left_as_they_are():
    [html] = render_page(page("![a](Images/a.png)"))
    assert image_sources(html) == ["Images/a.png"]


def link_targets(html):
    return re.findall(r'<a[^>]*\bhref="([^"]*)"', str(html))


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("B.md", "/files/?page=docs/Notes/B.md"),
        ("B.md#a-section", "/files/?page=docs/Notes/B.md#a-section"),
        ("../Labs/Lab%201.md", "/files/?page=docs/Labs/Lab+1.md"),
        ("data/a.pdf", "/course-file/docs/Notes/data/a.pdf"),
        ("#here", "#here"),
        ("https://example.org/B.md", "https://example.org/B.md"),
        ("/B.md", "/B.md"),
        ("../../../outside.md", "../../../outside.md"),
    ],
    ids=[
        "page",
        "section",
        "other folder",
        "other file",
        "this page",
        "other site",
        "site root",
        "outside the course",
    ],
)
def test_a_pages_links_to_the_course_open_in_files(written, shown):
    [html] = render_page(page(f"[a link]({written})"), "docs/Notes/Page.md")
    assert link_targets(html) == [shown]


def test_html_links_to_the_course_open_in_files_too():
    [html] = render_page(page('<a href="B.md#x">b</a>'), "docs/Notes/Page.md")
    assert link_targets(html) == ["/files/?page=docs/Notes/B.md#x"]


def list_depths(html):
    """The nesting depth of each list item, in order."""
    depths, depth = [], 0
    for tag in re.findall(r"</?(?:ul|ol|li)\b", str(html)):
        if tag in ("<ul", "<ol"):
            depth += 1
        elif tag in ("</ul", "</ol"):
            depth -= 1
        elif tag == "<li":
            depths.append(depth)
    return depths


@pytest.mark.parametrize("indent", [2, 3, 4], ids=["2 spaces", "3 spaces", "4 spaces"])
def test_list_items_nest_as_on_the_site_at_any_indent(indent):
    pad = " " * indent
    text = f"- one\n{pad}- one a\n{pad}{pad}- one a i\n{pad}- one b\n- two"
    [html] = render_page(page(text))
    assert list_depths(html) == [1, 2, 3, 2, 1]


def test_an_indented_code_block_that_starts_with_a_dash_stays_code():
    [html] = render_page(page("    - not a list\n    x = 1"))
    assert "<pre><code>- not a list" in html and "<li>" not in html


def test_numbered_lists_nest_under_their_items_too():
    [html] = render_page(page("1. one\n   - one a\n2. two"))
    assert list_depths(html) == [1, 2, 1]


def test_headings_get_the_ids_the_published_site_gives_them():
    html = render_page(
        page("## Architect & Planner", "## Tokens", "## Tokens", "## Setup {#start}")
    )
    assert '<h2 id="architect--planner">' in html[0]
    assert '<h2 id="tokens">' in html[1]
    assert '<h2 id="tokens-1">' in html[2]  # a repeat is numbered
    assert '<h2 id="start">Setup</h2>' in html[3]  # an explicit id wins


def test_toc_lists_the_pages_sections_like_the_sites_script():
    html = render_page(
        page(
            "# Title", "## Contents", "[TOC]", "## Overview", "### Tokens", "##### Deep"
        )
    )
    toc = html[2]
    assert 'class="toc"' in toc
    assert '<a href="#overview">Overview</a>' in toc
    assert '<a href="#tokens">Tokens</a>' in toc
    assert "Contents" not in toc  # the heading above the list is left out
    assert "Title" not in toc and "Deep" not in toc  # only h2 to h4


def test_footnotes_link_both_ways_numbered_in_order():
    html = render_page(
        page("A claim.[^b] Another.[^a]", "[^a]: First note.\n[^b]: Second *note*.")
    )
    assert '<sup id="fnref-b"><a href="#fn-b">1</a></sup>' in html[0]
    assert '<sup id="fnref-a"><a href="#fn-a">2</a></sup>' in html[0]
    notes = html[1]
    assert notes.index('id="fn-b"') < notes.index('id="fn-a"')  # in reference order
    assert "<em>note</em>" in notes
    assert 'href="#fnref-a"' in notes


def test_a_mermaid_diagram_is_left_for_mermaid_to_draw():
    [html] = render_page(page('```mermaid\ngraph TD\n  A["<b>x</b>"] --> B\n```'))
    assert html.startswith('<pre class="mermaid">')
    assert "&lt;b&gt;x&lt;/b&gt;" in html  # the source as text, for Mermaid to read
    assert "<code" not in html


def test_a_whole_page_still_cannot_run_anything():
    html = "".join(
        render_page(
            page(
                "<script>alert(1)</script>",
                "x[^n]",
                "[^n]: <img src=x onerror=alert(1)>",
            )
        )
    )
    assert "<script" not in html and "onerror" not in html


def test_source_is_shown_line_by_line_with_numbers_and_never_run():
    blocks = [Block(1, 2, "<script>alert(1)</script>\n  x = 1"), Block(4, 4, "y")]
    first, second = render_source(blocks)
    assert first.startswith('<pre class="source">')
    assert '<span class="ln">1</span>&lt;script&gt;alert(1)&lt;/script&gt;' in first
    assert '<span class="ln">2</span>  x = 1' in first  # indentation kept
    assert "<script>" not in first
    assert '<span class="ln">4</span>y' in second


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
