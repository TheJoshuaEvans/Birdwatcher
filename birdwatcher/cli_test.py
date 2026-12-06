"""
Contract tests for birdwatcher.cli.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import asyncio
import io
import logging
import sys

import pytest
from rich.console import Console

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.cli import EXIT_FAILED, EXIT_OK, main
from birdwatcher.core.config import Config, save_config
from birdwatcher.core.log import LOG_FILE
from birdwatcher.ui.tui.app import BirdwatcherApp
from birdwatcher.ui.tui.tree import FindingsTree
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
    captured console, `environ` (default: empty), and recorded launches of the
    console app, (into `webs`, as (config_path, port, open_browser, dev)) the
    web app, which ends with `web_status`, and (into `watches`, as (port,
    open_browser)) developer mode's watcher, which ends with 0."""
    config_path = tmp_path / "settings" / "config.json"
    if course is not None:
        save_config(config_path, Config(course_dir=course))
    buffer = io.StringIO()
    apps = []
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
        run_app=apps.append,
        serve_web=serve_web,
        watch_web=watch_web,
        environ={} if environ is None else environ,
    )
    return status, buffer.getvalue(), apps


def test_no_command_starts_the_web_app_and_opens_the_browser(tmp_path):
    webs = []
    status, _, apps = run(tmp_path, webs=webs)
    assert status == EXIT_OK
    assert webs == [(tmp_path / "settings" / "config.json", DEFAULT_PORT, True, False)]
    assert apps == []


def test_the_web_apps_port_and_browser_can_be_chosen(tmp_path):
    webs = []
    run(tmp_path, "--port", "9000", "--no-browser", webs=webs)
    assert webs == [(tmp_path / "settings" / "config.json", 9000, False, False)]


def test_dev_mode_starts_its_watcher_which_writes_no_log(tmp_path):
    webs, watches = [], []
    status, _, _ = run(tmp_path, "--dev", "--port", "9000", webs=webs, watches=watches)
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
    status, _, _ = run(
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


def test_tui_opens_the_console_app_on_the_saved_course(tmp_path):
    course = make_course(tmp_path / "course")
    webs = []
    status, _, apps = run(tmp_path, "tui", course=course, webs=webs)
    assert status == EXIT_OK
    assert webs == []
    [app] = apps
    assert isinstance(app, BirdwatcherApp)

    async def drive():
        async with app.run_test() as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            tree = app.screen.query_one(FindingsTree)
            [check_branch] = tree.root.children
            [file_branch] = check_branch.children
            assert "docs/Page.md" in str(file_branch.label)
            assert len(file_branch.children) == 1

    asyncio.run(drive())


def test_check_prints_a_summary_of_the_saved_course(tmp_path):
    course = make_course(tmp_path / "course")
    status, text, apps = run(tmp_path, "check", course=course)
    assert status == EXIT_OK
    assert apps == []
    assert str(course) in text
    assert "1 finding" in text
    assert "#nowhere" not in text  # findings only with --verbose


def test_course_dir_option_overrides_the_saved_course(tmp_path):
    saved = make_course(tmp_path / "saved")
    other = make_course(tmp_path / "other")
    _, text, _ = run(tmp_path, "check", "--course-dir", str(other), course=saved)
    assert str(other) in text


def test_check_without_any_course_explains_how_to_set_one(tmp_path):
    status, text, _ = run(tmp_path, "check")
    assert status == EXIT_FAILED
    assert "--course-dir" in text


def test_check_on_an_unusable_folder_says_why(tmp_path):
    status, text, _ = run(tmp_path, "check", "--course-dir", str(tmp_path / "nowhere"))
    assert status == EXIT_FAILED
    assert "nowhere" in text


def test_check_verbose_prints_progress_and_findings(tmp_path):
    course = make_course(tmp_path / "course")
    _, text, _ = run(tmp_path, "check", "--verbose", course=course)
    assert "#nowhere" in text
    assert ALL_CHECKS[0].title in text


def test_list_checks_needs_no_course(tmp_path):
    status, text, _ = run(tmp_path, "check", "--list-checks")
    assert status == EXIT_OK
    for check in ALL_CHECKS:
        assert check.id in text


def test_unknown_check_is_a_usage_error(tmp_path):
    with pytest.raises(SystemExit) as stopped:
        run(tmp_path, "check", "--check", "no-such-check")
    assert stopped.value.code == EXIT_FAILED


def test_selected_checks_only(tmp_path):
    course = make_course(tmp_path / "course")
    status, text, _ = run(tmp_path, "check", "--check", ALL_CHECKS[0].id, course=course)
    assert status == EXIT_OK
    assert ALL_CHECKS[0].id in text


# The activity log


@pytest.mark.parametrize(
    "command", [[], ["tui"], ["check"]], ids=["web", "tui", "check"]
)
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
