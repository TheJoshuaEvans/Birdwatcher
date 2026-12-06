"""
Contract tests for birdwatcher.session.view, on sessions built with the fakes
of course_test.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.session.course_test import (
    BROKEN,
    SCKIT,
    SECOND,
    Checks,
    checked,
    make_session,
)
from birdwatcher.session.view import overview, problem_span

NOTE = Finding("links", Severity.INFO, "docs/B.md", 1, "A note.")


# The overview and problem spans


def test_the_overview_counts_what_is_left_and_finds_quick_wins(tmp_path):
    fixes = [
        Finding(
            "labels",
            Severity.WARNING,
            f"docs/L{n}.md",
            n,
            f"Stray {n}.",
            Fix(n, "Python", ""),
        )
        for n in range(1, 5)
    ]
    session = checked(make_session(tmp_path, Checks([BROKEN, SECOND, NOTE, *fixes])))
    session.ignore(SECOND.id)
    summary = overview(session)
    assert summary.counts == {Severity.ERROR: 1, Severity.WARNING: 4, Severity.INFO: 1}
    assert summary.needs_look == 5
    assert summary.handled == 1
    assert [check.id for check in summary.checks] == ["links", "labels"]  # errors first
    [win] = summary.quick_wins
    assert (win.id, len(win.fixable)) == ("labels", 4)
    assert summary.pages[0].path == "docs/A.md"  # the error outweighs a warning
    assert all(page.errors + page.warnings for page in summary.pages)


@pytest.mark.parametrize(
    ("text", "finding", "span"),
    [
        ("the broken line", BROKEN, (0, 15)),  # the fix's text
        ("We use sckit here.", SCKIT, (7, 12)),  # the misspelled word
        (
            "see [here](#nowhere) now",
            Finding(
                "links",
                Severity.ERROR,
                "a.md",
                1,
                "Section link '#nowhere' has no match.",
            ),
            (11, 19),
        ),
        ("nothing to find", SECOND, None),
    ],
)
def test_the_problem_is_found_in_its_line(text, finding, span):
    assert problem_span(text, finding) == span


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
