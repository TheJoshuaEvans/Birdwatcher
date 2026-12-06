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
from birdwatcher.ui.web.views_test import html, settled, text, web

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
    assert "docs/A.md" in html(page) or "A.md" in shown  # the worst page


def home_links(client):
    """The addresses Home's own content links to (not the rail's)."""
    return re.findall(r'href="([^"]+)"', html(client.get("/home/part/")))


def test_home_cards_open_pages_where_their_findings_are(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    links = home_links(client)
    assert "/pages/?page=docs%2FA.md&amp;line=3" in links  # the links check
    assert "/pages/" in links  # the main button: the page with the most to fix
    assert not [link for link in links if link.startswith("/review/")]


def test_quick_wins_open_pages_at_their_first_fix(tmp_path):
    client, _, _, _ = course_page(tmp_path, STRAY)
    assert "/pages/?page=docs%2FA.md&amp;line=1" in home_links(client)


def test_a_check_with_only_hidden_findings_opens_pages_showing_them(tmp_path):
    style = Finding("style", Severity.INFO, "docs/B.md", 1, "Style note.")
    client, _, _, _ = course_page(tmp_path, [BROKEN, style])
    [link] = [link for link in home_links(client) if "docs%2FB.md" in link]
    assert "sev=info" in link and "line=1" in link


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
    assert '<h1 id="title">Title</h1>' in body  # with the id the site gives it
    block = re.search(
        r'<div class="block[^"]*" data-start="3" data-end="3"[^>]*>.*?</div>\s*<div class="notes">(.*?)</div>\s*</div>',
        body,
        re.DOTALL,
    )
    assert block and "Broken link." in block.group(1)
    assert "<script>alert" not in body  # the course's page cannot run anything


def test_a_page_that_is_not_there_says_so(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert "not in the course" in text(client.get("/pages/", {"page": "docs/nope.md"}))


ALL = {"filters": "1", "sev": ["error", "warning", "info"]}


def test_pages_have_the_lists_filters_with_counts(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    page = client.get("/pages/", {"page": "docs/B.md"})
    shown = text(page)
    for chip in ("Errors 1", "Warnings 1", "Info 1", "Fixed 0", "Ignored 0"):
        assert chip in shown
    assert "A note." not in shown  # info is hidden by default, as on the list
    with_info = text(client.get("/pages/", {"page": "docs/B.md", **ALL}))
    assert "A note." in with_info


def test_the_severities_chosen_on_pages_are_the_lists_too(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    client.get("/pages/", {"page": "docs/B.md", **ALL})
    assert "A note." in text(client.get("/findings/"))


def test_moving_between_pages_keeps_the_filters(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    page = client.get("/pages/", {"page": "docs/A.md", **ALL})
    [link] = re.findall(r'href="(/pages/\?page=docs(?:%2F|/)B\.md[^"]*)"', html(page))
    assert "sev=info" in link.replace("&amp;", "&")


def test_fixed_and_ignored_notes_show_when_chosen(tmp_path):
    client, state, _, checks = course_page(tmp_path, [BROKEN, SECOND])
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/ignore/", {"f": key(SECOND)})
    shown = html(client.get("/pages/", {"page": "docs/A.md"}))
    assert "FIXED" in text_of(shown)  # fixed notes show by default, as on the list
    assert 'data-act="undo"' in shown
    hidden = client.get("/pages/", {"page": "docs/B.md"})
    assert "Second problem." not in text(hidden)
    ignored = client.get(
        "/pages/",
        {"page": "docs/B.md", "filters": "1", "sev": ["warning"], "ignored": "1"},
    )
    assert "IGNORED" in text(ignored)
    assert 'data-act="unignore"' in html(ignored)


def test_each_block_carries_the_tone_of_its_worst_note(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    (state.session.course_dir / "docs" / "A.md").write_text(MARKDOWN, encoding="utf-8")
    body = html(client.get("/pages/", {"page": "docs/A.md"}))
    assert re.search(r'data-start="3" data-end="3" data-tone="error"', body)
    assert (
        'data-nav="next"' in body and 'data-nav="previous"' in body
    )  # the note buttons


def test_a_page_links_to_its_published_copy(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    page = html(client.get("/pages/", {"page": "docs/A.md"}))
    assert 'data-act="view-site"' not in page  # no GitHub repository known
    marker = state.session.course_dir / ".birdwatcher-repo"
    marker.write_text("lcc-cit/CS212-CourseMaterials\n", encoding="utf-8")
    page = html(client.get("/pages/", {"page": "docs/A.md"}))
    assert 'href="https://lcc-cit.github.io/CS212-CourseMaterials/A.html"' in page


def text_of(body):
    return " ".join(re.sub(r"<[^>]+>", " ", body).split())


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


# The course's own images

PNG = b"\x89PNG\r\n\x1a\n"  # enough of a PNG for a browser to know it


def with_image(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    images = state.session.course_dir / "docs" / "Images"
    images.mkdir()
    (images / "a.png").write_bytes(PNG)
    return client, state


def test_a_pages_images_are_served_from_the_course(tmp_path):
    client, state = with_image(tmp_path)
    (state.session.course_dir / "docs" / "A.md").write_text(
        "# A\n\n![a](Images/a.png)\n", encoding="utf-8"
    )
    page = html(client.get("/pages/", {"page": "docs/A.md"}))
    assert 'src="/course-file/docs/Images/a.png"' in page
    image = client.get("/course-file/docs/Images/a.png")
    assert image.status_code == 200
    assert b"".join(image.streaming_content) == PNG
    assert image["Content-Type"] == "image/png"


def test_a_course_file_can_run_nothing(tmp_path):
    client, _ = with_image(tmp_path)
    image = client.get("/course-file/docs/Images/a.png")
    assert "sandbox" in image["Content-Security-Policy"]
    assert image["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    ["docs/A.md", "docs/Images/missing.png", "docs/../../outside.png"],
    ids=["not an image", "missing", "outside the course"],
)
def test_only_the_courses_own_images_are_served(tmp_path, path):
    client, _ = with_image(tmp_path)
    (tmp_path / "outside.png").write_bytes(PNG)
    assert client.get(f"/course-file/{path}").status_code == 404


def test_no_course_files_without_a_course(tmp_path):
    client, _, _ = web(tmp_path)
    assert client.get("/course-file/docs/Images/a.png").status_code == 404


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
