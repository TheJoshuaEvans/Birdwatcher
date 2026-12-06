"""
Contract tests for birdwatcher.ui.web.render.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.ui.web.render import fixed_lines, marked_line, render_markdown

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
    before, after = fixed_lines("[go](#old) & on", FIXED)
    assert before == "[go](<del>#old</del>) &amp; on"
    assert after == "[go](<ins>#new</ins>) &amp; on"


def test_a_fix_elsewhere_or_without_its_text_shows_no_lines():
    assert fixed_lines("nothing here", FIXED) is None
    other_line = Finding(
        "links", Severity.ERROR, "a.md", 2, "m", Fix(3, "#old", "#new")
    )
    assert fixed_lines("[go](#old)", other_line) is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
