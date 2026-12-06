"""
Contract tests for birdwatcher.session.app, with the desktop (editors, file
browser, browser, keyring) and the demo download faked. The fakes here are
shared with the web app's tests.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import shutil
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from birdwatcher.core.activity import KEY, OPEN, SETTINGS
from birdwatcher.core.activity_test import anywhere, collecting, has_event
from birdwatcher.core.ai import AiError, ModelInfo, Reply, memory_key_store
from birdwatcher.core.config import Config, load_config, save_config
from birdwatcher.core.demo import DemoError
from birdwatcher.core.findings import Finding, Severity
from birdwatcher.core.log import LOG_FILE
from birdwatcher.session.app import EMPTY_PATH, AppState, Choice
from birdwatcher.session.course import ERROR, INFO
from birdwatcher.session.course_test import BROKEN, WAIT, Checks, make_course
from birdwatcher.session.watch_test import FakeCourse

SAVED_KEY = "saved-test-key"


class FakeDemo:
    """Stands in for core.demo.DemoCourse: downloading makes a course folder
    (or raises `failure`); records downloads and whether it was forgotten."""

    def __init__(self, cache, ready=False, failure=None):
        self.folder = cache / "demo" / "CS212-CourseMaterials"
        self.failure = failure
        self.downloads = 0
        self.forgotten = False
        if ready:
            make_course(self.folder)

    def ready(self):
        return self.folder.is_dir()

    def forget(self):
        self.forgotten = True

    def download(self, report_progress=lambda done, total: None):
        self.downloads += 1
        if self.failure is not None:
            raise self.failure
        report_progress(12_300_000, None)
        if not self.folder.is_dir():
            make_course(self.folder)
        return self.folder


@dataclass
class FakeEditor:
    """An editor that records what it opens (or raises `failure`)."""

    id: str
    name: str
    opens_at_line: bool = True
    available: bool = True
    opened: list = field(default_factory=list)
    failure: Exception | None = None

    def open(self, path, line):
        if self.failure is not None:
            raise self.failure
        self.opened.append((path, line))


@dataclass
class Desktop:
    """The fakes an AppState is made with, kept for the test to look at."""

    editors: dict
    folders: list = field(default_factory=list)
    keys: dict = field(default_factory=dict)


def make_state(
    tmp_path,
    checks=None,
    demo=None,
    environ=None,
    chat=None,
    picker=None,
    models=None,
    activity=None,
    env_file=None,
    course_checks=None,
):
    """An AppState with its settings in tmp_path/settings (none saved yet),
    a fake desktop and a fake demo, and its desktop fakes. The folder picker,
    the chat and the model list fail the test unless fakes are given; it has
    `activity` as its activity feed (None: none)."""
    desktop = Desktop(
        {
            "vscode": FakeEditor("vscode", "VS Code"),
            "typora": FakeEditor("typora", "Typora", opens_at_line=False),
        }
    )
    state = AppState(
        tmp_path / "settings" / "config.json",
        editors=desktop.editors,
        show_folder=desktop.folders.append,
        demo=demo or FakeDemo(tmp_path / "cache"),
        keys=memory_key_store(desktop.keys),
        environ={} if environ is None else environ,
        check=checks or Checks(),
        send_chat=chat or no_network,
        fetch_models=models or no_network,
        choose_folder=picker or no_picker,
        activity=activity,
        env_file=env_file,
        course_checks=course_checks,
    )
    return state, desktop


def no_picker(start):
    raise AssertionError("a test reached for the folder picker without a fake")


def no_network(*args, **kwargs):
    raise AssertionError("a test reached for the network without a fake")


def settled(state):
    assert state.wait(WAIT), "the app never finished its background work"
    return state


# Choosing the course


def test_with_nothing_saved_no_course_is_open(tmp_path):
    state, _ = make_state(tmp_path)
    assert state.start() is None
    assert state.session is None
    assert state.config is None


def test_choosing_a_course_saves_every_setting_and_opens_it(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    choice = Choice(course, "typora", "dark", "custom", "qwen3:8b", "http://x/v1")
    assert state.choose(choice) is None
    saved = load_config(state.config_path)
    assert (saved.course_dir, saved.editor, saved.theme) == (course, "typora", "dark")
    assert (saved.ai_provider, saved.ai_model, saved.ai_url) == (
        "custom",
        "qwen3:8b",
        "http://x/v1",
    )
    assert saved.recent == (course,)
    settled(state)
    assert [row.finding for row in state.session.rows()] == [BROKEN]


@pytest.mark.parametrize("where", [None, "missing"])
def test_a_folder_that_cannot_be_used_is_refused_and_nothing_is_saved(tmp_path, where):
    state, _ = make_state(tmp_path)
    folder = None if where is None else tmp_path / where
    problem = state.choose(Choice(folder))
    assert problem == EMPTY_PATH if where is None else problem
    assert not state.config_path.exists()
    assert state.session is None


def test_the_saved_course_opens_on_start(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    save_config(state.config_path, Config(course_dir=course, recent=(course,)))
    assert state.start() is None
    settled(state)
    assert state.session.course_dir == course
    assert state.session.status().checked


def test_a_saved_course_that_is_gone_is_explained_on_start(tmp_path):
    state, _ = make_state(tmp_path)
    gone = tmp_path / "gone"
    save_config(state.config_path, Config(course_dir=gone, recent=(gone,)))
    problem = state.start()
    assert problem
    assert state.session is None
    assert state.config.course_dir == gone  # the page shows the saved path


def test_choosing_the_same_course_keeps_its_findings_and_another_replaces_them(
    tmp_path,
):
    first = make_course(tmp_path / "first")
    second = make_course(tmp_path / "second")
    state, _ = make_state(tmp_path)
    state.choose(Choice(first))
    session = state.session
    state.choose(Choice(first, theme="light"))
    assert state.session is session
    state.choose(Choice(second))
    assert state.session.course_dir == second
    assert load_config(state.config_path).recent == (second, first)
    settled(state)


# The demo


def two_courses(tmp_path, fake):
    """A state with two courses saved, `first` open, checking others with
    `fake` (watch_test.FakeCourse)."""
    first = make_course(tmp_path / "first")
    second = make_course(tmp_path / "second")
    state, _ = make_state(tmp_path, course_checks=fake.checks())
    state.choose(Choice(second))
    state.choose(Choice(first))
    return state, first, second


def test_the_other_courses_are_checked_in_the_background_without_the_network(
    tmp_path,
):
    fake = FakeCourse(links=[BROKEN])
    state, _, second = two_courses(tmp_path, fake)
    [other] = state.other_courses()
    assert other.course_dir == second
    settled(state)
    [other] = state.other_courses()
    assert other.problem is None
    assert [item.finding for item in other.snapshot.findings] == [BROKEN]
    assert fake.runs["sites"] == 0  # only the open course asks web sites
    settled(state)


def test_another_course_that_cannot_be_checked_says_why(tmp_path):
    fake = FakeCourse()
    state, _, second = two_courses(tmp_path, fake)
    shutil.rmtree(second)
    state.other_courses()
    settled(state)
    [other] = state.other_courses()
    assert other.snapshot is None
    assert "second" in other.problem
    settled(state)


def test_the_other_courses_version_changes_when_one_is_checked(tmp_path):
    state, _, _ = two_courses(tmp_path, FakeCourse())
    before = state.other_courses_version()
    state.other_courses()
    settled(state)
    assert state.other_courses_version() != before
    settled(state)


def test_the_editor_and_theme_are_saved_on_their_own(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    state.choose(Choice(course, ai_provider="gemini", ai_model="gemini-x"))
    assert state.save_preferences("typora", "dark")
    saved = load_config(state.config_path)
    assert (saved.editor, saved.theme) == ("typora", "dark")
    assert (saved.course_dir, saved.ai_provider) == (course, "gemini")  # kept
    settled(state)


def test_the_editor_and_theme_wait_for_a_course_to_be_saved(tmp_path):
    state, _ = make_state(tmp_path)
    assert not state.save_preferences("typora", "dark")
    assert not state.config_path.exists()


def test_choosing_a_folder_of_courses_adds_each_and_opens_the_first(tmp_path):
    shelf = tmp_path / "courses"
    second = make_course(shelf / "CS212")
    first = make_course(shelf / "CIS195")
    for course in (first, second):
        (course / ".git").mkdir()
    earlier = make_course(tmp_path / "earlier")
    state, _ = make_state(tmp_path)
    state.choose(Choice(earlier))
    assert state.choose(Choice(shelf)) is None
    saved = load_config(state.config_path)
    assert saved.course_dir == first
    assert saved.recent == (first, second, earlier)
    assert state.session.course_dir == first
    settled(state)


def test_a_course_can_be_taken_off_the_list_but_not_the_open_one(tmp_path):
    first = make_course(tmp_path / "first")
    second = make_course(tmp_path / "second")
    state, _ = make_state(tmp_path)
    state.choose(Choice(first))
    state.choose(Choice(second))
    assert state.remove_course(first) is None
    assert load_config(state.config_path).recent == (second,)
    assert "open" in state.remove_course(second)  # why not
    assert load_config(state.config_path).recent == (second,)
    settled(state)


def test_trying_the_demo_downloads_it_and_saves_it_with_the_pages_settings(
    tmp_path,
):
    demo = FakeDemo(tmp_path / "cache")
    state, _ = make_state(tmp_path, demo=demo)
    state.try_demo(Choice(None, ai_provider="custom", ai_model="m", ai_url="http://x"))
    settled(state)
    assert demo.downloads == 1
    saved = load_config(state.config_path)
    assert saved.course_dir == demo.folder
    assert (saved.ai_provider, saved.ai_model) == ("custom", "m")
    assert state.is_demo(saved.course_dir)
    assert state.session.course_dir == demo.folder
    assert not state.demo_status().busy


def test_a_downloaded_demo_opens_at_once_unless_refreshed(tmp_path):
    demo = FakeDemo(tmp_path / "cache", ready=True)
    state, _ = make_state(tmp_path, demo=demo)
    assert state.demo_ready()
    state.try_demo(Choice(None))
    settled(state)
    assert demo.downloads == 0
    state.try_demo(Choice(None), refresh=True)
    settled(state)
    assert demo.downloads == 1


def test_a_failed_demo_download_is_explained_and_nothing_is_saved(tmp_path):
    demo = FakeDemo(tmp_path / "cache", failure=DemoError("No network."))
    state, _ = make_state(tmp_path, demo=demo)
    state.try_demo(Choice(None))
    settled(state)
    status = state.demo_status()
    assert status.problem
    assert "No network." in status.text
    assert not state.config_path.exists()


def test_only_the_demos_folder_is_the_demo(tmp_path):
    demo = FakeDemo(tmp_path / "cache", ready=True)
    state, _ = make_state(tmp_path, demo=demo)
    assert state.is_demo(demo.folder / "docs" / "..")
    assert not state.is_demo(tmp_path / "course")
    assert not state.is_demo(None)


# Resetting


def test_reset_forgets_everything_but_the_activity_log(tmp_path):
    course = make_course(tmp_path / "course")
    demo = FakeDemo(tmp_path / "cache")
    state, desktop = make_state(tmp_path, demo=demo)
    state.choose(Choice(course))
    settled(state)
    state.session.ignore(BROKEN.id)
    state.session.ignore_path("docs/B.md")
    desktop.keys["openrouter"] = "a saved key"
    state.log_path.write_text("the log\n", encoding="utf-8")
    state.reset()
    assert state.session is None
    assert state.config is None
    settings = state.config_path.parent
    assert sorted(path.name for path in settings.iterdir()) == [LOG_FILE]
    assert desktop.keys == {}
    assert demo.forgotten


def test_the_activity_log_can_be_measured_and_deleted(tmp_path):
    state, _ = make_state(tmp_path)
    state.log_path.parent.mkdir(parents=True)
    state.log_path.write_text("12345", encoding="utf-8")
    assert state.log_size() == 5
    assert state.delete_log() == 1
    assert state.log_size() == 0


# Settings saved from the findings list


def test_the_shown_severities_are_remembered_once_a_course_is_saved(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    state.save_severities({Severity.INFO})  # nothing saved yet: no error
    state.choose(Choice(course))
    state.save_severities({Severity.INFO})
    assert load_config(state.config_path).shown_severities == {Severity.INFO}
    settled(state)


def test_the_hidden_checks_are_remembered_once_a_course_is_saved(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    state.save_hidden_checks({"spelling"})  # nothing saved yet: no error
    state.choose(Choice(course))
    state.save_hidden_checks({"spelling"})
    assert load_config(state.config_path).hidden_checks == {"spelling"}
    settled(state)


# The AI model


def test_the_ai_connection_uses_the_saved_model_and_key(tmp_path):
    course = make_course(tmp_path / "course")
    state, desktop = make_state(tmp_path, environ={"GEMINI_API_KEY": "from env"})
    desktop.keys["gemini"] = SAVED_KEY
    state.choose(Choice(course, ai_provider="gemini", ai_model="gemini-x"))
    connection = state.ai_connection()
    assert (connection.provider.id, connection.model, connection.key.value) == (
        "gemini",
        "gemini-x",
        SAVED_KEY,  # a saved key wins over the environment
    )
    settled(state)


def test_a_key_in_the_env_file_is_used_and_edits_apply_at_once(tmp_path):
    course = make_course(tmp_path / "course")
    env_file = tmp_path / "work" / ".env"
    env_file.parent.mkdir()
    env_file.write_text("GEMINI_API_KEY=first\n", encoding="utf-8")
    state, _ = make_state(tmp_path, env_file=env_file)
    state.choose(Choice(course, ai_provider="gemini", ai_model="gemini-x"))
    assert state.ai_connection().key.value == "first"
    assert str(env_file) in state.key_status("gemini").text
    env_file.write_text("GEMINI_API_KEY=second\n", encoding="utf-8")
    assert state.ai_connection().key.value == "second"  # no restart needed
    settled(state)


def test_an_unusable_ai_setting_says_where_to_change_it(tmp_path):
    course = make_course(tmp_path / "course")
    state, _ = make_state(tmp_path)
    state.choose(Choice(course, ai_provider="gemini", ai_model="gemini-x"))
    with pytest.raises(AiError, match="Setup"):
        state.ai_connection()  # Gemini needs a key, and none is saved or set
    settled(state)


def test_a_key_can_be_saved_and_forgotten_and_is_never_shown(tmp_path):
    state, desktop = make_state(tmp_path)
    assert not state.key_status("gemini").saved
    assert state.save_key("gemini", f"  {SAVED_KEY} ") is None
    assert desktop.keys["gemini"] == SAVED_KEY  # trimmed
    status = state.key_status("gemini")
    assert status.saved
    assert SAVED_KEY not in status.text
    state.forget_key("gemini")
    assert "gemini" not in desktop.keys


def test_a_keyring_that_cannot_save_says_why(tmp_path):
    state, _ = make_state(tmp_path)

    def refuse(provider_id, key):
        raise OSError("The system keyring could not save the key: locked")

    state.keys = replace(state.keys, set=refuse)
    assert "locked" in state.save_key("gemini", SAVED_KEY)


def test_a_providers_models_are_listed_with_its_key(tmp_path):
    asked = []

    def models(connection):
        asked.append(connection)
        return [ModelInfo("a/b", "A B", 1000, 0.0, 0.0)]

    state, desktop = make_state(tmp_path, models=models)
    desktop.keys["openrouter"] = SAVED_KEY
    found, problem = state.list_models("openrouter", "")
    assert problem is None
    assert [model.id for model in found] == ["a/b"]
    assert asked[0].key.value == SAVED_KEY


def test_a_model_list_that_fails_says_why(tmp_path):
    def models(connection):
        raise AiError("The provider is down.")

    state, _ = make_state(tmp_path, models=models)
    found, problem = state.list_models("openrouter", "")
    assert found == []
    assert "down" in problem
    found, problem = state.list_models("custom", "")  # no address
    assert found == []
    assert problem


def test_the_test_chat_uses_the_chosen_provider_and_model(tmp_path):
    sent = []

    def chat(connection, messages):
        sent.append((connection.provider.id, connection.model))
        return Reply("Paris", connection.model, 1, 1, 0.2)

    state, _ = make_state(tmp_path, chat=chat)
    line = state.test_chat("local", "qwen3:8b", "", "Capital of France?")
    assert line.text == "Paris"
    assert sent == [("local", "qwen3:8b")]
    assert len(state.chat.lines) == 2
    failed = state.test_chat("gemini", "gemini-x", "", "Hello")  # no key
    assert failed.role == "error"
    assert "GEMINI_API_KEY" in failed.text
    state.chat.clear()
    assert state.chat.lines == []


# Opening things


WHOLE_FILE = Finding("links", Severity.INFO, "docs/B.md", None, "whole file")
FOLDER = Finding("labs", Severity.INFO, "docs", None, "a folder")


def opened_state(tmp_path, editor="vscode"):
    course = make_course(tmp_path / "course")
    state, desktop = make_state(tmp_path)
    state.choose(Choice(course, editor=editor))
    settled(state)
    return state, desktop, course


def test_a_finding_opens_in_the_chosen_editor_at_its_line(tmp_path):
    state, desktop, course = opened_state(tmp_path)
    assert state.open_finding(BROKEN).level == INFO
    state.open_finding(WHOLE_FILE)
    assert desktop.editors["vscode"].opened == [
        (course / "docs" / "A.md", 3),
        (course / "docs" / "B.md", 1),
    ]


def test_a_finding_about_a_folder_opens_the_file_browser(tmp_path):
    state, desktop, course = opened_state(tmp_path)
    state.open_finding(FOLDER)
    assert desktop.folders == [course / "docs"]
    assert desktop.editors["vscode"].opened == []


def test_a_path_opens_a_file_at_its_top_or_shows_a_folder(tmp_path):
    state, desktop, course = opened_state(tmp_path)
    assert state.open_path("docs/A.md").level == INFO
    assert desktop.editors["vscode"].opened == [(course / "docs" / "A.md", 1)]
    state.open_path("docs")
    assert desktop.folders == [course / "docs"]


@pytest.mark.parametrize("path", ["docs/missing.md", "../outside.md", ""])
def test_only_the_courses_own_files_and_folders_open(tmp_path, path):
    state, desktop, _ = opened_state(tmp_path)
    (tmp_path / "outside.md").write_text("x\n", encoding="utf-8")
    assert state.open_path(path).level == ERROR
    assert desktop.editors["vscode"].opened == []
    assert desktop.folders == []


def test_an_editor_that_opens_at_the_top_names_the_line(tmp_path):
    state, _, _ = opened_state(tmp_path, editor="typora")
    notice = state.open_finding(BROKEN)
    assert "line 3" in notice.text


@pytest.mark.parametrize("trouble", ["missing", "unavailable", "failing"])
def test_an_editor_that_cannot_open_the_file_says_so(tmp_path, trouble):
    state, desktop, _ = opened_state(tmp_path)
    if trouble == "missing":
        del desktop.editors["vscode"]
    elif trouble == "unavailable":
        desktop.editors["vscode"].available = False
    else:
        desktop.editors["vscode"].failure = OSError("code is broken")
    assert state.open_finding(BROKEN).level == ERROR


def test_browsing_asks_the_folder_picker_from_the_typed_folder(tmp_path):
    starts = []

    def picker(start):
        starts.append(start)
        return tmp_path / "chosen"

    state, _ = make_state(tmp_path, picker=picker)
    assert state.browse(tmp_path / "typed") == (tmp_path / "chosen", None)
    assert starts == [tmp_path / "typed"]


def test_a_cancelled_or_missing_folder_picker_is_explained(tmp_path):
    state, _ = make_state(tmp_path, picker=lambda start: None)
    assert state.browse(None) == (None, None)

    def broken(start):
        raise OSError("no desktop session")

    state, _ = make_state(tmp_path, picker=broken)
    folder, problem = state.browse(None)
    assert folder is None
    assert "no desktop session" in problem
    assert "Type the path" in problem


def test_what_the_app_does_is_activity(tmp_path):
    with collecting() as feed:
        state, _, course = opened_state(tmp_path)
        state.open_finding(BROKEN)
        state.save_key("gemini", SAVED_KEY)
        state.forget_key("gemini")
        state.reset()
    for kind, words in (
        (SETTINGS, f"settings saved: course {course}"),
        (OPEN, "opened"),
        (KEY, "gemini key was saved"),
        (KEY, "gemini key was forgotten"),
        (SETTINGS, "RESET"),
    ):
        assert has_event(feed, kind, words), (kind, words)
    assert SAVED_KEY not in anywhere(feed)


def test_a_choice_defaults_to_the_settings_defaults():
    defaults = Config(course_dir=Path())
    choice = Choice(None)
    assert (choice.editor, choice.theme, choice.ai_provider, choice.ai_model) == (
        defaults.editor,
        defaults.theme,
        defaults.ai_provider,
        defaults.ai_model,
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
