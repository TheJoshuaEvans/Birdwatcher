"""
Contract tests for birdwatcher.ui.mcp.server, through the MCP SDK's
in-memory client.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import asyncio
import json
import sys
from datetime import UTC, datetime

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from birdwatcher.core.ignores import (
    PATH_IGNORE_FILE,
    ignore_finding,
    ignore_path,
    save_ignores,
    save_path_ignores,
)
from birdwatcher.session.course_test import BROKEN, SECOND, make_course
from birdwatcher.session.watch import Watches
from birdwatcher.session.watch_test import SITE, STYLE, FakeCourse
from birdwatcher.ui.mcp.server import INSTRUCTIONS, build_server

WHEN = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
TOOLS = {
    "course_summary",
    "list_findings",
    "show_findings",
    "recheck",
    "describe_checks",
}


def served(tmp_path, fake=None):
    """A server watching a fresh course (the default one), with fake checks."""
    fake = fake or FakeCourse()
    course = make_course(tmp_path / "course")
    settings = tmp_path / "settings" / "config.json"
    watches = Watches(
        settings,
        course_dir=course,
        checks=fake.checks(),
        link_look_up=fake.link_look_up,
        fingerprint=fake.fingerprint,
    )
    return build_server(watches), fake, course, settings


def talk(server, ask):
    """Run `ask(client)` against the server and return what it returns."""

    async def go():
        async with create_connected_server_and_client_session(server) as client:
            return await ask(client)

    return asyncio.run(go())


def call(server, tool, **arguments):
    return talk(server, lambda client: client.call_tool(tool, arguments))


def answer(result):
    """A successful answer's data: its compact JSON text, which is also its
    structured content."""
    assert not result.isError, result.content[0].text
    [text] = result.content
    data = json.loads(text.text)
    assert data == result.structuredContent
    assert "\n  " not in text.text  # compact, not indented
    return data


def problem(result):
    assert result.isError
    return result.content[0].text


# The tools


def test_the_tools_are_read_only_and_only_recheck_goes_online(tmp_path):
    server, *_ = served(tmp_path)
    tools = talk(server, lambda client: client.list_tools()).tools
    assert {tool.name for tool in tools} == TOOLS
    for tool in tools:
        assert tool.description
        assert tool.annotations.readOnlyHint is True
        assert tool.annotations.destructiveHint is False
        assert bool(tool.annotations.openWorldHint) == (tool.name == "recheck")


def test_check_ids_and_severities_are_listed_in_the_schema(tmp_path):
    server, *_ = served(tmp_path)
    tools = talk(server, lambda client: client.list_tools()).tools
    [listing] = [tool for tool in tools if tool.name == "list_findings"]
    schema = json.dumps(listing.inputSchema)
    for value in ("links", "sites", "error", "warning", "info"):
        assert f'"{value}"' in schema


def test_nothing_any_tool_does_changes_the_course(tmp_path):
    server, _, course, _ = served(tmp_path)

    def files():
        return {p: p.read_bytes() for p in course.rglob("*") if p.is_file()}

    before = files()
    found = answer(call(server, "list_findings"))
    ids = [item["id"] for item in found["items"]]
    for tool, arguments in [
        ("course_summary", {}),
        ("show_findings", {"ids": ids}),
        ("recheck", {}),
        ("describe_checks", {}),
    ]:
        answer(call(server, tool, **arguments))
    assert files() == before


# What they answer


def test_the_summary_counts_the_open_findings(tmp_path):
    server, _, course, _ = served(tmp_path, FakeCourse(links=[BROKEN, SECOND, STYLE]))
    summary = answer(call(server, "course_summary"))
    assert summary["course_dir"] == str(course)
    assert summary["open"] == {"error": 1, "warning": 1, "info": 1}
    assert summary["fixable"] == 1
    assert summary["ignored"] == 0
    [links] = summary["checks"]
    assert (links["id"], links["error"], links["fixable"]) == ("links", 1, 1)
    assert summary["failed_checks"] == []


def test_the_summary_names_the_files_and_folders_not_checked(tmp_path):
    server, _, course, settings = served(tmp_path)
    when = datetime(2026, 12, 6, tzinfo=UTC)
    save_path_ignores(
        settings.with_name(PATH_IGNORE_FILE),
        course,
        [ignore_path("docs/A.md", "a copy of another site", when)],
    )
    summary = answer(call(server, "course_summary"))
    assert summary["not_checked"] == [
        {"path": "docs/A.md", "reason": "a copy of another site"}
    ]
    assert summary["open"]["error"] == 0  # BROKEN is in docs/A.md
    assert "not_checked" in INSTRUCTIONS


def test_findings_come_in_file_order_with_ready_edits(tmp_path):
    server, *_ = served(tmp_path)
    found = answer(call(server, "list_findings"))
    assert found["total"] == 2
    assert found["next_offset"] is None
    broken, second = found["items"]
    assert (broken["path"], broken["line"], broken["severity"]) == (
        "docs/A.md",
        3,
        "error",
    )
    assert broken["fix_source"] == "check"
    assert broken["edits"] == [{"old": "the broken line", "new": "the fixed line"}]
    assert second["message"] == SECOND.message
    assert "edits" not in second


def test_findings_come_a_page_at_a_time(tmp_path):
    server, *_ = served(tmp_path)
    first = answer(call(server, "list_findings", limit=1))
    assert (len(first["items"]), first["total"], first["next_offset"]) == (1, 2, 1)
    rest = answer(call(server, "list_findings", offset=1))
    assert [item["message"] for item in rest["items"]] == [SECOND.message]


def test_ignored_findings_are_hidden_and_counted_unless_asked_for(tmp_path):
    server, _, course, settings = served(tmp_path)
    ignores = settings.with_name("ignored.json")
    save_ignores(ignores, course, [ignore_finding(SECOND, "kept on purpose", WHEN)])
    assert answer(call(server, "list_findings"))["total"] == 1
    assert answer(call(server, "course_summary"))["ignored"] == 1
    shown = answer(call(server, "list_findings", include_ignored=True))["items"]
    assert shown[1]["ignored_reason"] == "kept on purpose"


def test_findings_in_detail_and_unknown_ids_each_answered(tmp_path):
    server, _, course, _ = served(tmp_path)
    [broken_id, _] = [i["id"] for i in answer(call(server, "list_findings"))["items"]]
    shown = answer(call(server, "show_findings", ids=[broken_id, "nosuchid"]))
    broken, unknown = shown["findings"]
    assert broken["file"] == str(course / "docs" / "A.md")
    assert broken["line_text"] == "the broken line"
    assert "3\tthe broken line" in broken["context"]
    assert broken["fix"]["edits"] == [
        {"old": "the broken line", "new": "the fixed line"}
    ]
    assert broken["fix"]["source"] == "check"
    assert unknown["id"] == "nosuchid"
    assert "list_findings" in unknown["error"]


def test_an_edit_shows_in_the_next_answer_with_what_changed(tmp_path):
    server, fake, _, _ = served(tmp_path)
    [broken_id, second_id] = [
        i["id"] for i in answer(call(server, "list_findings"))["items"]
    ]
    fake.links = [SECOND]
    fake.version += 1  # the agent edited a file
    found = answer(call(server, "list_findings"))
    assert found["rechecked"] is True
    assert found["changes"]["resolved_ids"] == [broken_id]
    assert found["changes"]["new"] == 0
    assert [item["id"] for item in found["items"]] == [second_id]


def test_recheck_asks_web_sites_too(tmp_path):
    server, fake, _, _ = served(tmp_path, FakeCourse(sites=[SITE]))
    summary = answer(call(server, "recheck"))
    assert summary["open"]["error"] == 2  # the broken link and the dead site
    assert summary["stale_network"] is False
    answer(call(server, "recheck", fresh_links=True))
    assert fake.fresh == [False, True]


def test_the_checks_are_described(tmp_path):
    server, *_ = served(tmp_path)
    checks = answer(call(server, "describe_checks"))["checks"]
    assert [(c["id"], c["network"]) for c in checks] == [
        ("links", False),
        ("sites", True),
    ]


# Problems


def test_an_unusable_course_is_an_error_that_says_why(tmp_path):
    server, *_ = served(tmp_path)
    message = problem(call(server, "course_summary", course=str(tmp_path / "nowhere")))
    assert "nowhere" in message


def test_a_path_outside_the_course_is_an_error(tmp_path):
    server, *_ = served(tmp_path)
    assert "not in the course" in problem(
        call(server, "list_findings", path=str(tmp_path / "elsewhere"))
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
