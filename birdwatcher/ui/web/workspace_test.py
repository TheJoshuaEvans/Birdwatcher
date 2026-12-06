"""
Contract tests for the web app's Home, Review and Pages views
(birdwatcher.ui.web.home, review, reader), through Django's test client.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
import sys

import pytest

from birdwatcher.core.findings import Finding, Fix, Severity
from birdwatcher.session.course_test import BROKEN, LINKS_TITLE, SCKIT, SECOND
from birdwatcher.ui.web.findings_test import NOTE, course_page, key, triggers
from birdwatcher.ui.web.views_test import html, settled, text

STRAY = [
    Finding(
        "links",
        Severity.WARNING,
        "docs/A.md",
        n,
        f"Stray {n}.",
        Fix(n, ["one", "two", "the broken line", "four"][n - 1], ""),
    )
    for n in (1, 2, 4)
]


def current_card(page):
    """The finding key the review card is about."""
    found = re.search(r'data-card="([^"]+)"', html(page))
    return found and found.group(1)


# Home


def test_home_says_what_needs_a_look(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    page = client.get("/")
    shown = text(page)
    assert "2 findings need a look" in shown
    assert LINKS_TITLE in shown
    assert 'href="/review/?check=links"' in html(page)
    assert "docs/A.md" in html(page) or "A.md" in shown  # the worst page


def test_home_offers_quick_wins_that_fix_a_whole_check(tmp_path):
    client, state, _, checks = course_page(tmp_path, STRAY)
    page = client.get("/")
    assert "3 fixes ready" in text(page)
    checks.links = []
    response = client.post("/act/fix-check/", {"check": "links"})
    assert "Fixed 3 of 3" in text(response)
    assert "findings-changed" in triggers(response)
    settled(state)
    assert "All quiet" in text(client.get("/"))


def test_home_with_nothing_left_is_quiet(tmp_path):
    client, _, _, _ = course_page(tmp_path, [])
    assert "All quiet" in text(client.get("/"))


# Review


def test_review_shows_the_first_finding_with_its_problem_marked(tmp_path):
    client, _, _, _ = course_page(tmp_path, [SECOND, BROKEN, NOTE])
    page = client.get("/review/")
    assert current_card(page) == key(BROKEN)  # errors first
    assert "<del>the broken line</del>" in html(page)  # the fix, in its line
    assert "<ins>the fixed line</ins>" in html(page)
    assert "2 left" in text(page)  # info waits aside


def test_review_moves_on_after_an_action(tmp_path):
    client, state, _, checks = course_page(tmp_path, [BROKEN, SECOND])
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    card = client.get("/review/card/")
    assert current_card(card) == key(SECOND)
    assert "1 done" in text(card)


def test_skipped_findings_wait_at_the_end(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    card = client.get("/review/card/", {"skip": BROKEN.id})
    assert current_card(card) == key(SECOND)


def test_review_can_be_kept_to_one_check_of_every_severity(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SCKIT, NOTE])
    page = client.get("/review/", {"check": "spelling"})
    assert current_card(page) == key(SCKIT)
    assert "<mark>sckit</mark>" in html(page)
    links = client.get("/review/", {"check": "links"})
    assert "2 left" in text(links)  # the info note too


def test_an_empty_review_is_inbox_zero(tmp_path):
    client, _, _, _ = course_page(tmp_path, [NOTE])
    page = client.get("/review/")
    assert current_card(page) is None
    assert "Inbox zero" in text(page)


# Pages


MARKDOWN = "# Title\n\nthe broken line\n\nA paragraph.\n\n<script>alert(1)</script>\n"


def test_pages_lists_the_sites_pages_with_their_notes(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    page = client.get("/pages/")
    shown = text(page)
    assert "A" in shown and "B" in shown  # the course's pages, by name
    assert re.search(r'data-page="docs/A.md"[^>]*>.*?\b1\b', html(page), re.DOTALL)


def test_a_page_is_rendered_with_each_note_beside_its_block(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    (state.session.course_dir / "docs" / "A.md").write_text(MARKDOWN, encoding="utf-8")
    page = client.get("/pages/", {"page": "docs/A.md"})
    body = html(page)
    assert "<h1>Title</h1>" in body
    block = re.search(
        r'<div class="block[^"]*" data-start="3" data-end="3">.*?</div>\s*<div class="notes">(.*?)</div>\s*</div>',
        body,
        re.DOTALL,
    )
    assert block and "Broken link." in block.group(1)
    assert "<script>alert" not in body  # the course's page cannot run anything


def test_a_page_that_is_not_there_says_so(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert "not in the course" in text(client.get("/pages/", {"page": "docs/nope.md"}))


def test_info_notes_can_be_shown_on_a_page(tmp_path):
    client, _, _, _ = course_page(tmp_path, [NOTE])
    page_without = text(client.get("/pages/", {"page": "docs/B.md"}))
    page_with = text(client.get("/pages/", {"page": "docs/B.md", "info": "1"}))
    assert "A note." not in page_without
    assert "A note." in page_with


@pytest.mark.parametrize("address", ["/", "/review/", "/pages/", "/findings/"])
def test_every_view_has_the_rail(tmp_path, address):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    body = html(client.get(address))
    for target in (
        'href="/"',
        'href="/review/"',
        'href="/pages/"',
        'href="/findings/"',
        'href="/setup/"',
    ):
        assert target in body


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
