"""
Contract tests for the web app's findings page (birdwatcher.ui.web.findings),
through Django's test client, on a course checked with the session layer's
fakes.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import re
import sys

import pytest

from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.config import load_config
from birdwatcher.core.findings import Destination, Finding, Fix, Severity
from birdwatcher.session.app import Choice
from birdwatcher.session.app_test import FakeDemo
from birdwatcher.session.course_test import (
    BROKEN,
    LINKS_TITLE,
    PAGE_A,
    SCKIT,
    SECOND,
    SLOW_TITLE,
    Checks,
    FakeChat,
    GatedChat,
    make_course,
)
from birdwatcher.ui.web.views_test import html, settled, text, web

NOTE = Finding("links", Severity.INFO, "docs/B.md", 1, "A note.")
SITE_FIX = Finding(
    "links",
    Severity.ERROR,
    "docs/A.md",
    1,
    "Moved page.",
    Fix(1, "one", "uno", Destination("docs/X.md", 2, "https://site.example/X#y")),
)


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


def group_ids(page):
    return re.findall(r'data-group="([0-9a-f]+)"', html(page))


ALL_SEVERITIES = {"filters": "1", "sev": ["error", "warning", "info"]}


# The list


def test_the_findings_are_listed_grouped_by_check_with_their_severity(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    page = client.get("/findings/")
    assert page.status_code == 200
    shown = text(page)
    assert LINKS_TITLE in shown
    assert "docs/A.md" in shown and "docs/B.md" in shown
    assert "ERROR" in shown and "WARNING" in shown  # severity as a word
    assert "Broken link." in shown and "Second problem." in shown


def test_the_page_names_the_course_and_counts_what_it_shows(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    page = client.get("/findings/")
    shown = text(page)
    assert state.session.course_dir.name in shown  # the course, by name
    assert f'title="{state.session.course_dir}"' in html(page)  # its path on hover
    assert "2 of 3 findings" in shown  # info is hidden by default
    assert "DEMO" not in shown


def test_the_demo_is_marked_as_the_demo(tmp_path):
    demo = FakeDemo(tmp_path / "cache", ready=True)
    client, state, _ = web(tmp_path, demo=demo, checks=Checks([BROKEN]))
    state.try_demo(Choice(None))
    settled(state)
    assert "DEMO" in text(client.get("/findings/"))


def test_the_severity_chips_filter_the_list_and_are_remembered(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    page = client.get("/list/", {"filters": "1", "sev": ["info"]})
    shown = text(page)
    assert "A note." in shown
    assert "Broken link." not in shown
    assert load_config(state.config_path).shown_severities == {Severity.INFO}
    assert "A note." in text(client.get("/findings/"))  # the next visit starts there


def test_the_search_box_filters_paths_messages_and_checks(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    shown = text(
        client.get("/list/", {"filters": "1", "sev": ["error", "warning"], "q": "b.md"})
    )
    assert "Second problem." in shown
    assert "Broken link." not in shown


def test_the_list_can_be_grouped_by_folder(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    page = client.get(
        "/list/", {"filters": "1", "sev": ["error", "warning"], "by": "folder"}
    )
    assert LINKS_TITLE not in text(page)
    assert "docs" in text(page)


def test_an_empty_list_says_why(tmp_path):
    client, _, _, _ = course_page(tmp_path, [NOTE])
    assert "hidden by the filters" in text(client.get("/findings/"))
    client, _, _, _ = course_page(tmp_path / "clean", [])
    assert "No findings" in text(client.get("/findings/"))


# The detail


def test_a_finding_shows_its_message_lines_and_fix(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    detail = client.get("/detail/", {"f": key(BROKEN)})
    shown = text(detail)
    assert "Broken link." in shown
    assert "docs/A.md" in shown and "line 3" in shown
    for line in PAGE_A.splitlines():
        assert line in shown  # the lines around it
    assert "the fixed line" in shown  # the suggested fix
    assert 'data-act="fix"' in html(detail)


def test_a_finding_without_a_fix_offers_no_fix(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    detail = client.get("/detail/", {"f": key(SECOND)})
    assert 'data-act="fix"' not in html(detail)
    assert 'data-act="ignore"' in html(detail)


def test_a_branch_shows_what_it_holds_and_offers_to_fix_it_all(tmp_path):
    other = Finding(
        "links", Severity.WARNING, "docs/B.md", 2, "Other.", Fix(2, "beta line", "b")
    )
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, other])
    [check_branch, *_] = group_ids(client.get("/findings/"))
    detail = client.get("/detail/", {"g": check_branch})
    shown = text(detail)
    assert "3 findings" in shown
    assert "2 can be fixed, in 2 files" in shown
    assert "Fix all 2" in shown


def test_a_finding_that_is_gone_says_so(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    assert "no longer in the list" in text(client.get("/detail/", {"f": "gone.open"}))


# Fixing


def test_fixing_changes_the_file_and_lands_on_the_fix(tmp_path):
    client, state, _, checks = course_page(tmp_path)
    checks.links = [SECOND]  # the check no longer finds it
    response = client.post("/act/fix/", {"f": key(BROKEN)})
    assert response.status_code == 200
    assert triggers(response)["findings-changed"] == {"select": key(BROKEN, "fixed")}
    assert "Fixed docs/A.md" in text(response)  # the notice
    settled(state)
    assert "the fixed line" in (state.session.course_dir / "docs" / "A.md").read_text()
    detail = text(client.get("/detail/", {"f": key(BROKEN, "fixed")}))
    assert "FIXED" in detail
    assert "passes" in detail


def test_a_fix_that_no_longer_applies_is_refused_with_a_notice(tmp_path):
    client, state, _, _ = course_page(tmp_path)
    (state.session.course_dir / "docs" / "A.md").write_text("gone\n", encoding="utf-8")
    response = client.post("/act/fix/", {"f": key(BROKEN)})
    assert "Not fixed" in text(response)
    assert 'class="notice error"' in html(response)


def test_fixing_a_branch_fixes_all_and_reports_on_it(tmp_path):
    other = Finding(
        "links", Severity.WARNING, "docs/B.md", 2, "Other.", Fix(2, "beta line", "b")
    )
    client, state, _, _ = course_page(tmp_path, [BROKEN, other])
    [branch, *_] = group_ids(client.get("/findings/"))
    response = client.post(
        "/act/fix-all/", {"g": branch, "filters": "1", "sev": ["error", "warning"]}
    )
    assert triggers(response)["findings-changed"] == {"select": f"g:{branch}"}
    settled(state)
    detail = text(client.get("/detail/", {"g": branch, "fixed": "1"}))
    assert "Fixed 2 of 2." in detail


def test_undo_and_clear_work_on_a_fixed_finding(tmp_path):
    client, state, _, checks = course_page(tmp_path)
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    response = client.post("/act/undo/", {"f": key(BROKEN, "fixed")})
    assert triggers(response)["findings-changed"] == {"select": key(BROKEN)}
    settled(state)
    assert (state.session.course_dir / "docs" / "A.md").read_text() == PAGE_A
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/clear/", {"f": key(BROKEN, "fixed")})
    assert "Broken link." not in text(client.get("/findings/"))
    client.post("/act/fix/", {"f": key(SECOND)})  # no fix: refused, nothing kept
    client.post("/act/clear-all/")
    assert state.session.rows()[0].state == "open"


# Ignoring and the dictionary


def test_ignoring_hides_a_finding_until_it_is_brought_back(tmp_path):
    client, _, _, _ = course_page(tmp_path)
    client.post("/act/ignore/", {"f": key(SECOND), "reason": "on purpose"})
    assert "Second problem." not in text(client.get("/findings/"))
    shown = text(
        client.get(
            "/findings/", {"filters": "1", "sev": ["error", "warning"], "ignored": "1"}
        )
    )
    assert "IGNORED" in shown
    detail = text(client.get("/detail/", {"f": key(SECOND, "ignored")}))
    assert "on purpose" in detail
    client.post("/act/unignore/", {"f": key(SECOND, "ignored")})
    assert "Second problem." in text(client.get("/findings/"))


def test_a_spelling_word_can_be_added_to_the_course_dictionary(tmp_path):
    client, state, _, _ = course_page(tmp_path, [SCKIT])
    detail = client.get("/detail/", {"f": key(SCKIT)})
    assert 'data-act="add-word"' in html(detail)
    response = client.post("/act/add-word/", {"f": key(SCKIT)})
    assert "Added 'sckit'" in text(response)
    settled(state)


# Opening things


def test_a_finding_opens_in_the_editor(tmp_path):
    client, state, desktop, _ = course_page(tmp_path)
    client.post("/act/open/", {"f": key(BROKEN)})
    assert desktop.editors["vscode"].opened == [
        (state.session.course_dir / "docs" / "A.md", 3)
    ]


def test_a_fixed_link_can_be_seen_on_the_site(tmp_path):
    client, state, desktop, checks = course_page(tmp_path, [SITE_FIX])
    checks.links = []
    client.post("/act/fix/", {"f": key(SITE_FIX)})
    settled(state)
    detail = client.get("/detail/", {"f": key(SITE_FIX, "fixed")})
    assert 'data-act="view-site"' in html(detail)
    client.post("/act/view-site/", {"f": key(SITE_FIX, "fixed")})
    assert desktop.urls == ["https://site.example/X#y"]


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
    assert SLOW_TITLE in text(strip)
    assert 'hx-trigger="every' in html(strip)  # it keeps asking while checking
    client.post("/act/stop/")
    settled(state)  # the gate stays shut: the check stops at its next report
    checks.gate.set()
    strip = client.get("/status/", {"v": "0"})
    assert "Stopped" in text(strip) or "stopped" in text(strip)
    assert "findings-changed" in triggers(strip)  # the list is out of date


def test_the_status_strip_asks_for_the_list_only_when_it_changed(tmp_path):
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
    client, state, _, _ = course_page(
        tmp_path, [SCKIT], chat=chat, keys={"openrouter": "sk-test"}
    )
    detail = client.get("/detail/", {"f": key(SCKIT)})
    assert 'data-act="ask"' in html(detail)
    response = client.post("/act/ask/", {"f": key(SCKIT)})
    assert "Asking" in text(response)
    settled(state)
    shown = text(client.get("/detail/", {"f": key(SCKIT)}))
    assert "typo" in shown and "scikit" in shown
    assert "Ask AI again" in shown


def test_asking_about_a_branch_shows_the_cost_first_then_a_report(tmp_path):
    chat = FakeChat({"sckit": None})
    client, state, _, _ = course_page(
        tmp_path, [SCKIT], chat=chat, keys={"openrouter": "sk-test"}
    )
    [branch, *_] = group_ids(client.get("/findings/"))
    detail = text(client.get("/detail/", {"g": branch}))
    assert "Ask AI about 1 error" in detail
    assert "1 request" in detail  # the estimate, shown before asking
    client.post("/act/ask/", {"g": branch, "filters": "1", "sev": ["error", "warning"]})
    settled(state)
    detail = text(client.get("/detail/", {"g": branch}))
    assert "verdicts on 1 of 1" in detail
    assert state.session.verdict(SCKIT).kind == KEEP


def test_asking_shows_on_the_status_strip_and_can_be_stopped(tmp_path):
    chat = GatedChat({"sckit": "scikit"})
    client, state, _, _ = course_page(
        tmp_path, [SCKIT], chat=chat, keys={"openrouter": "sk-test"}
    )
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
