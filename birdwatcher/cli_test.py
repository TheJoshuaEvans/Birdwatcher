"""
Contract tests for birdwatcher.cli.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import io
import logging
import sys
from pathlib import Path

import pytest
from rich.console import Console

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.cli import EXIT_FAILED, EXIT_OK, main
from birdwatcher.core.config import Config, save_config
from birdwatcher.core.log import LOG_FILE, MCP_LOG_FILE
from birdwatcher.ui.web.server import (
    DEFAULT_PORT,
    RESTART_STATUS,
    serving_process_environ,
)

# A complete page apart from one broken section link, so that link is its only finding.
BROKEN_PAGE = (
    "---\ntitle: Page\ndescription: A test page\nauthor: Test\n---\n"
    "[Jump](#nowhere)\n\n## Somewhere\n"
)


def make_course(folder):
    (folder / "docs").mkdir(parents=True)
    (folder / "docs" / "Page.md").write_text(BROKEN_PAGE, encoding="utf-8")
    return folder


def run(
    tmp_path,
    *args,
    course=None,
    webs=None,
    watches=None,
    environ=None,
    web_status=None,
):
    """Run main with a config naming `course` (none when course is None), a
    captured console, `environ` (default: empty), and recorded launches of
    the web app (into `webs`, as (config_path, port, open_browser, dev)),
    which ends with `web_status`, and of developer mode's watcher (into
    `watches`, as (port, open_browser)), which ends with 0. Returns the exit
    status and what was printed."""
    config_path = tmp_path / "settings" / "config.json"
    if course is not None:
        save_config(config_path, Config(course_dir=course))
    buffer = io.StringIO()
    webs = [] if webs is None else webs
    watches = [] if watches is None else watches

    def serve_web(*launch):
        webs.append(launch)
        return web_status

    def watch_web(*launch):
        watches.append(launch)
        return EXIT_OK

    status = main(
        list(args),
        config_path=config_path,
        console=Console(file=buffer, width=160, color_system=None),
        serve_web=serve_web,
        watch_web=watch_web,
        environ={} if environ is None else environ,
    )
    return status, buffer.getvalue()


def test_no_command_starts_the_web_app_and_opens_the_browser(tmp_path):
    webs = []
    status, _ = run(tmp_path, webs=webs)
    assert status == EXIT_OK
    assert webs == [(tmp_path / "settings" / "config.json", DEFAULT_PORT, True, False)]


def test_the_web_apps_port_and_browser_can_be_chosen(tmp_path):
    webs = []
    run(tmp_path, "--port", "9000", "--no-browser", webs=webs)
    assert webs == [(tmp_path / "settings" / "config.json", 9000, False, False)]


def test_dev_mode_starts_its_watcher_which_writes_no_log(tmp_path):
    webs, watches = [], []
    status, _ = run(tmp_path, "--dev", "--port", "9000", webs=webs, watches=watches)
    assert status == EXIT_OK
    assert watches == [(9000, True)]
    assert webs == []
    # The serving processes write the log; on Windows a second writer would
    # keep them from rotating or deleting it.
    assert not (tmp_path / "settings" / LOG_FILE).exists()


def test_dev_modes_serving_process_serves_in_dev_mode_and_ends_with_its_status(
    tmp_path,
):
    webs, watches = [], []
    status, _ = run(
        tmp_path,
        "--dev",
        webs=webs,
        watches=watches,
        environ=serving_process_environ({}),
        web_status=RESTART_STATUS,
    )
    assert status == RESTART_STATUS
    assert webs == [(tmp_path / "settings" / "config.json", DEFAULT_PORT, True, True)]
    assert watches == []
    assert (tmp_path / "settings" / LOG_FILE).exists()


def mcp(tmp_path, *args):
    """Run `birdwatcher mcp` with a recorded server; returns the exit status,
    what was printed, the launches (config_path, course_dir) and the
    settings folder."""
    config_path = tmp_path / "settings" / "config.json"
    buffer, launches = io.StringIO(), []
    status = main(
        ["mcp", *args],
        config_path=config_path,
        console=Console(file=buffer, width=160, color_system=None),
        serve_mcp=lambda *launch: launches.append(launch),
        environ={},
    )
    return status, buffer.getvalue(), launches, config_path.parent


def test_mcp_serves_the_course_given_relative_to_the_working_folder(tmp_path):
    status, printed, launches, settings = mcp(tmp_path, "--course-dir", "course")
    assert status == EXIT_OK
    assert launches == [(settings / "config.json", Path.cwd() / "course")]
    assert printed == ""  # standard output carries the protocol


def test_mcp_without_a_course_leaves_the_choice_to_the_server(tmp_path):
    _, _, launches, settings = mcp(tmp_path)
    assert launches == [(settings / "config.json", None)]


def test_mcp_keeps_its_own_activity_log(tmp_path):
    _, _, _, settings = mcp(tmp_path)
    first = (settings / MCP_LOG_FILE).read_text(encoding="utf-8").splitlines()[0]
    assert "Birdwatcher" in first and "mcp" in first
    # The web app's log stays free to rotate and delete while an agent is
    # connected.
    assert not (settings / LOG_FILE).exists()


def test_check_prints_a_summary_of_the_saved_course(tmp_path):
    course = make_course(tmp_path / "course")
    status, text = run(tmp_path, "check", course=course)
    assert status == EXIT_OK
    assert str(course) in text
    assert "1 finding" in text
    assert "#nowhere" not in text  # findings only with --verbose


def test_course_dir_option_overrides_the_saved_course(tmp_path):
    saved = make_course(tmp_path / "saved")
    other = make_course(tmp_path / "other")
    _, text = run(tmp_path, "check", "--course-dir", str(other), course=saved)
    assert str(other) in text


def test_check_without_any_course_explains_how_to_set_one(tmp_path):
    status, text = run(tmp_path, "check")
    assert status == EXIT_FAILED
    assert "--course-dir" in text


def test_check_on_an_unusable_folder_says_why(tmp_path):
    status, text = run(tmp_path, "check", "--course-dir", str(tmp_path / "nowhere"))
    assert status == EXIT_FAILED
    assert "nowhere" in text


def test_check_verbose_prints_progress_and_findings(tmp_path):
    course = make_course(tmp_path / "course")
    _, text = run(tmp_path, "check", "--verbose", course=course)
    assert "#nowhere" in text
    assert ALL_CHECKS[0].title in text


def test_list_checks_needs_no_course(tmp_path):
    status, text = run(tmp_path, "check", "--list-checks")
    assert status == EXIT_OK
    for check in ALL_CHECKS:
        assert check.id in text


def test_unknown_check_is_a_usage_error(tmp_path):
    with pytest.raises(SystemExit) as stopped:
        run(tmp_path, "check", "--check", "no-such-check")
    assert stopped.value.code == EXIT_FAILED


def test_selected_checks_only(tmp_path):
    course = make_course(tmp_path / "course")
    status, text = run(tmp_path, "check", "--check", ALL_CHECKS[0].id, course=course)
    assert status == EXIT_OK
    assert ALL_CHECKS[0].id in text


# The activity log


@pytest.mark.parametrize("command", [[], ["check"]], ids=["web", "check"])
def test_running_writes_the_log_beside_the_settings(tmp_path, command):
    course = make_course(tmp_path / "course")
    run(tmp_path, *command, course=course)
    log = (tmp_path / "settings" / LOG_FILE).read_text(encoding="utf-8")
    first = log.splitlines()[0]
    assert "Birdwatcher" in first and "Python" in first  # what is running


def test_logging_stops_when_main_returns(tmp_path):
    run(tmp_path, "check", course=make_course(tmp_path / "course"))
    log = tmp_path / "settings" / LOG_FILE
    before = log.read_text(encoding="utf-8")
    logging.getLogger("birdwatcher").info("after main")
    assert log.read_text(encoding="utf-8") == before
    log.unlink()  # closed: Windows refuses to delete an open file


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
