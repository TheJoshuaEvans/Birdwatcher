"""
Contract tests for the actions the views share, the status strip and the top
bar (birdwatcher.ui.web.actions), through Django's test client, on a course
checked with the session layer's fakes. What an action changed is read back
through Pages, where the notes are.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import re
import sys

import pytest

from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.findings import Finding, Severity
from birdwatcher.session.app import Choice
from birdwatcher.session.app_test import FakeDemo
from birdwatcher.session.course_test import (
    BROKEN,
    PAGE_A,
    REPEATS,
    SCKIT,
    SECOND,
    SLOW_TITLE,
    SONET,
    Checks,
    FakeChat,
    GatedChat,
    make_course,
)
from birdwatcher.ui.web.views_test import html, settled, text, web

NOTE = Finding("links", Severity.INFO, "docs/B.md", 1, "A note.")
AI_KEY = {"openrouter": "sk-test"}


def course_page(tmp_path, findings=(BROKEN, SECOND), chat=None, keys=None):
    """A client on a course checked as `findings`, its state and desktop."""
    checks = Checks(list(findings))
    client, state, desktop = web(tmp_path, checks=checks, chat=chat)
    if keys:
        desktop.keys.update(keys)
    course = make_course(tmp_path / "course")
    state.choose(Choice(course))
    settled(state)
    return client, state, desktop, checks


def key(finding, state="open"):
    return f"{finding.id}.{state}"


def triggers(response):
    """The page events an action's answer asks for (HX-Trigger)."""
    return json.loads(response.headers.get("HX-Trigger", "{}"))


def page_text(client, path, **filters):
    """A page's text as Pages shows it, with filters (fixed=1, ignored=1)."""
    params = {"page": path, "filters": "1", "sev": ["error", "warning"], **filters}
    return text(client.get("/files/reader/", params))


def states(state):
    """Each finding's message and state, as the session holds them."""
    return {(row.finding.message, row.state) for row in state.session.rows()}


# The top bar


def test_the_top_bar_names_the_course_with_its_path_on_hover(tmp_path):
    client, state, _, _ = course_page(tmp_path)
    page = client.get("/files/")
    assert state.session.course_dir.name in text(page)
    assert f'title="{state.session.course_dir}"' in html(page)
    assert "DEMO" not in text(page)


def test_what_runs_shows_in_the_toasts_at_the_top_not_in_the_top_bar(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    page = html(client.get("/files/"))
    topbar = re.search(r'<header class="topbar">.*?</header>', page, re.DOTALL).group(0)
    assert 'id="status"' not in topbar
    toasts = page[page.index('class="toasts"') :]
    assert toasts.index('id="status"') < toasts.index('id="notices"')  # above notices


def test_the_demo_is_marked_as_the_demo(tmp_path):
    demo = FakeDemo(tmp_path / "cache", ready=True)
    client, state, _ = web(tmp_path, demo=demo, checks=Checks([BROKEN]))
    state.try_demo(Choice(None))
    settled(state)
    assert "DEMO" in text(client.get("/files/"))


# Fixing


def test_fixing_changes_the_file_and_checks_again(tmp_path):
    client, state, _, checks = course_page(tmp_path)
    checks.links = [SECOND]  # the check no longer finds it
    response = client.post("/act/fix/", {"f": key(BROKEN)})
    assert response.status_code == 200
    assert {"findings-changed", "status-changed"} <= set(triggers(response))
    assert "Fixed docs/A.md" in text(response)  # the notice
    settled(state)
    assert "the fixed line" in (state.session.course_dir / "docs" / "A.md").read_text()
    assert ("Broken link.", "fixed") in states(state)
    assert "FIXED" in page_text(client, "docs/A.md", fixed="1")


def test_a_fix_that_no_longer_applies_is_refused_with_a_notice(tmp_path):
    client, state, _, _ = course_page(tmp_path)
    (state.session.course_dir / "docs" / "A.md").write_text("gone\n", encoding="utf-8")
    response = client.post("/act/fix/", {"f": key(BROKEN)})
    assert "Not fixed" in text(response)
    assert 'class="notice error"' in html(response)


def test_undo_and_clear_work_on_a_fixed_finding(tmp_path):
    client, state, _, checks = course_page(tmp_path)
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/undo/", {"f": key(BROKEN, "fixed")})
    settled(state)
    assert (state.session.course_dir / "docs" / "A.md").read_text() == PAGE_A
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/clear/", {"f": key(BROKEN, "fixed")})
    assert "Broken link." not in page_text(client, "docs/A.md", fixed="1")


def test_an_action_on_a_finding_that_is_gone_says_so(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    response = client.post("/act/fix/", {"f": "gone.open"})
    assert "no longer there" in text(response)


def test_a_note_says_where_else_in_the_file_it_is_and_fixes_them_all(tmp_path):
    client, state, _, _ = course_page(tmp_path, REPEATS)
    page = state.session.course_dir / "docs" / "S.md"
    page.write_text("x\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    shown = page_text(client, "docs/S.md")
    # (Tags dropped from the text leave a space where a line link ends.)
    assert re.search(r"2 times in this file \(lines 2, 5 ?\)", shown)
    assert "Fix all 2" in shown
    early = REPEATS[1]
    response = client.post("/act/fix-alike/", {"f": key(early)})
    assert "Fixed 2 of 2" in text(response)
    settled(state)
    assert (
        page.read_text(encoding="utf-8") == "x\ndataset one\nx\nDatset\ndataset two\n"
    )


def test_a_notes_other_lines_alike_are_links_to_them(tmp_path):
    client, state, _, _ = course_page(tmp_path, REPEATS)
    page = state.session.course_dir / "docs" / "S.md"
    page.write_text("x\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    part = html(client.get("/files/reader/", {"page": "docs/S.md"}))
    first = part[part.index('data-line="2"') :]
    first = first[: first.index('class="note-acts"')]
    assert re.search(r'<a [^>]*data-goto-line="5"[^>]*>5</a>', first)
    assert 'data-goto-line="2"' not in first  # its own line is not a link
    assert "page=docs/S.md" in first and "line=5" in first  # opens in a new tab too


def test_findings_alike_are_ignored_one_at_a_time_or_all_together(tmp_path):
    client, state, _, _ = course_page(tmp_path, REPEATS)
    page = state.session.course_dir / "docs" / "S.md"
    page.write_text("x\ndatset one\nx\nDatset\ndatset two\n", encoding="utf-8")
    assert "Ignore all 2" in page_text(client, "docs/S.md")
    late, early = REPEATS[0], REPEATS[1]
    client.post("/act/ignore/", {"f": key(early)})
    assert ("'datset' typo.", "open") in states(state)  # the other stays
    client.post("/act/unignore/", {"f": key(early, "ignored")})
    client.post("/act/ignore-alike/", {"f": key(late), "reason": "kept"})
    in_file = {
        row.state
        for row in state.session.rows()
        if row.finding.path == "docs/S.md" and row.finding.message == "'datset' typo."
    }
    assert in_file == {"ignored"}  # the one in another file is not alike


def test_a_note_alone_in_its_file_offers_no_fix_all(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    assert "Fix all" not in page_text(client, "docs/A.md")


# Ignoring and the dictionary


def test_ignoring_hides_a_finding_until_it_is_brought_back(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    client.post("/act/ignore/", {"f": key(SECOND), "reason": "on purpose"})
    assert "Second problem." not in page_text(client, "docs/B.md")
    shown = page_text(client, "docs/B.md", ignored="1")
    assert "IGNORED" in shown and "on purpose" in shown
    client.post("/act/unignore/", {"f": key(SECOND, "ignored")})
    assert "Second problem." in page_text(client, "docs/B.md")


def test_a_spelling_word_can_be_added_to_the_course_dictionary(tmp_path):
    client, state, _, _ = course_page(tmp_path, [SCKIT])
    response = client.post("/act/add-word/", {"f": key(SCKIT)})
    assert "Added 'sckit'" in text(response)
    settled(state)


# Opening things


def test_a_finding_opens_in_the_editor_at_its_line(tmp_path):
    client, state, desktop, _ = course_page(tmp_path)
    client.post("/act/open/", {"f": key(BROKEN)})
    assert desktop.editors["vscode"].opened == [
        (state.session.course_dir / "docs" / "A.md", 3)
    ]


def test_a_fixed_finding_opens_at_its_fixs_line(tmp_path):
    client, state, desktop, checks = course_page(tmp_path)
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/open/", {"f": key(BROKEN, "fixed")})
    assert desktop.editors["vscode"].opened[-1] == (
        state.session.course_dir / "docs" / "A.md",
        BROKEN.fix.line,
    )


# Checking


def test_checking_again_and_stopping_show_on_the_status_strip(tmp_path):
    checks = Checks([BROKEN], slow=[])
    client, state, _ = web(tmp_path, checks=checks)
    state.choose(Choice(make_course(tmp_path / "course")))
    settled(state)
    checks.gate.clear()
    response = client.post("/act/rerun/")
    assert "status-changed" in triggers(response)
    deadline = 200
    while "3/10" not in text(client.get("/status/")) and deadline:
        deadline -= 1
        state.session.wait(0.02)
    strip = client.get("/status/")
    assert f"Checking course · {SLOW_TITLE}" in text(strip)  # the course, by name
    assert 'hx-trigger="every' in html(strip)  # it keeps asking while checking
    client.post("/act/stop/")
    settled(state)  # the gate stays shut: the check stops at its next report
    checks.gate.set()
    strip = client.get("/status/", {"v": "0"})
    assert "Stopped" in text(strip) or "stopped" in text(strip)
    assert "findings-changed" in triggers(strip)  # the page is out of date


def test_the_status_strip_asks_for_the_findings_only_when_they_changed(tmp_path):
    client, state, _, _ = course_page(tmp_path)
    version = state.session.version()
    assert "findings-changed" not in triggers(client.get("/status/", {"v": version}))
    assert "findings-changed" in triggers(client.get("/status/", {"v": version - 1}))


def test_a_hard_refresh_asks_web_sites_afresh(tmp_path):
    client, state, _, checks = course_page(tmp_path)
    client.post("/act/rerun/", {"fresh": "1"})
    settled(state)
    assert checks.fresh[-1] is True


# Asking the AI


def test_asking_the_ai_about_a_word_shows_its_verdict(tmp_path):
    chat = FakeChat({"sckit": "scikit"})
    client, state, _, _ = course_page(tmp_path, [SCKIT], chat=chat, keys=AI_KEY)
    assert "Ask AI" in page_text(client, "docs/S.md")
    response = client.post("/act/ask/", {"f": key(SCKIT)})
    assert "Asking" in text(response)
    settled(state)
    shown = page_text(client, "docs/S.md")
    assert "typo" in shown and "scikit" in shown


def test_a_page_offers_to_ask_about_its_errors_with_the_cost_first(tmp_path):
    chat = FakeChat({"sckit": None, "Sonet": None})
    client, state, _, _ = course_page(tmp_path, [SCKIT, SONET], chat=chat, keys=AI_KEY)
    shown = page_text(client, "docs/S.md")
    assert "Ask AI about 2 spelling errors" in shown
    assert "1 request" in shown  # the estimate, shown before asking
    response = client.post("/act/ask/", {"page": "docs/S.md"})
    assert "Asking" in text(response)
    settled(state)
    assert state.session.verdict(SCKIT).kind == KEEP
    assert state.session.verdict(SONET).kind == KEEP
    assert "Ask AI about" not in page_text(client, "docs/S.md")  # nothing left


def test_a_page_without_spelling_errors_offers_no_batch(tmp_path):
    client, _, _, _ = course_page(tmp_path, chat=FakeChat({}), keys=AI_KEY)
    assert "Ask AI about" not in page_text(client, "docs/A.md")


def test_asking_shows_on_the_status_strip_and_can_be_stopped(tmp_path):
    chat = GatedChat({"sckit": "scikit"})
    client, state, _, _ = course_page(tmp_path, [SCKIT], chat=chat, keys=AI_KEY)
    client.post("/act/ask/", {"f": key(SCKIT)})
    strip = text(client.get("/status/"))
    assert "Asking" in strip
    client.post("/act/stop/")
    assert "after the current request" in text(client.get("/status/"))
    chat.gate.set()
    settled(state)


def test_without_a_key_asking_explains_where_to_set_one(tmp_path):
    client, _, _, _ = course_page(tmp_path, [SCKIT], chat=FakeChat({}))
    response = client.post("/act/ask/", {"f": key(SCKIT)})
    assert 'class="notice error"' in html(response)
    assert "Setup" in text(response)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
