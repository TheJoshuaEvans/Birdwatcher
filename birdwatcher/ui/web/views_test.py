"""
Contract tests for the web app's pages (birdwatcher.ui.web.views), through
Django's test client, on application states built with the session layer's
fakes. The helpers here are shared with the other web tests.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
import sys
from html import unescape

import pytest
from django.test import Client

from birdwatcher.core.config import Config, load_config, save_config
from birdwatcher.core.demo import DemoError
from birdwatcher.session.app import EMPTY_PATH
from birdwatcher.session.app_test import FakeDemo, make_state
from birdwatcher.session.course_test import WAIT, make_course
from birdwatcher.ui.web.site import configure, set_state

configure()


def web(tmp_path, **state_options):
    """A test client on a fresh application state (nothing saved yet), the
    state and its desktop fakes."""
    state, desktop = make_state(tmp_path, **state_options)
    state.start()
    set_state(state)
    return Client(SERVER_NAME="127.0.0.1"), state, desktop


def text(response):
    """A page's visible text: tags dropped, entities decoded, spaces joined."""
    content = response.content.decode("utf-8")
    content = re.sub(r"<(script|style)\b.*?</\1>", " ", content, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", content)).split())


def html(response):
    return response.content.decode("utf-8")


def settled(state):
    assert state.wait(WAIT), "the app never finished its background work"


def save_form(course_dir="", **fields):
    """The setup page's form, as Save posts it."""
    form = {
        "course_dir": str(course_dir),
        "editor": "vscode",
        "theme": "auto",
        "ai_provider": "openrouter",
        "ai_model": "openrouter/free",
        "ai_url": "",
        "action": "save",
    }
    form.update(fields)
    return form


# First run


def test_with_no_course_the_findings_page_sends_you_to_setup(tmp_path):
    client, _, _ = web(tmp_path)
    response = client.get("/")
    assert response.status_code == 302
    assert response.url == "/setup/"


def test_the_first_setup_page_asks_for_a_course_and_offers_the_demo(tmp_path):
    client, _, _ = web(tmp_path)
    page = client.get("/setup/")
    assert page.status_code == 200
    assert "Added courses" not in text(page)
    assert "Try the demo" in text(page)
    assert "Refresh the demo" not in text(page)  # nothing downloaded yet


# Saving


def test_saving_a_new_course_adds_it_and_stays_on_setup(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    response = client.post("/setup/", save_form(course, editor="typora", theme="dark"))
    assert response.status_code == 302
    assert response.url == "/setup/"
    saved = load_config(state.config_path)
    assert (saved.course_dir, saved.editor, saved.theme) == (course, "typora", "dark")
    page = client.get("/setup/")
    assert "Added courses" in text(page)
    assert str(course) in text(page)
    assert 'id="course-dir" value=""' in html(page)  # the box is for a new one
    settled(state)


def test_saving_with_no_new_course_saves_the_other_settings(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    client.post("/setup/", save_form(course))
    settled(state)
    response = client.post("/setup/", save_form("", theme="dark"))
    assert response.url == "/setup/"
    saved = load_config(state.config_path)
    assert (saved.course_dir, saved.theme) == (course, "dark")
    settled(state)


def test_the_editor_and_theme_are_saved_as_they_change(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    client.post("/setup/", save_form(course))
    settled(state)
    page = html(client.get("/setup/"))
    assert page.count('hx-post="/setup/preferences/"') == 2  # editor and theme
    response = client.post("/setup/preferences/", {"editor": "typora", "theme": "dark"})
    assert response.status_code == 204
    saved = load_config(state.config_path)
    assert (saved.editor, saved.theme, saved.course_dir) == ("typora", "dark", course)
    settled(state)


@pytest.mark.parametrize(
    "values",
    [{"editor": "nope", "theme": "dark"}, {"editor": "vscode", "theme": "pink"}],
)
def test_unknown_editors_and_themes_are_refused(tmp_path, values):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    client.post("/setup/", save_form(course))
    settled(state)
    assert client.post("/setup/preferences/", values).status_code == 400
    saved = load_config(state.config_path)
    assert (saved.editor, saved.theme) == ("vscode", "auto")
    settled(state)


def test_save_sits_beside_the_new_course_folder(tmp_path):
    client, _, _ = web(tmp_path)
    page = html(client.get("/setup/"))
    path_row = re.search(
        r'<div class="path-row" id="course-path">(.*?)</div>', page, re.DOTALL
    )
    assert path_row and 'value="save"' in path_row.group(1)
    assert "New course folder" in text(client.get("/setup/"))


@pytest.mark.parametrize("where", ["", "missing"])
def test_a_course_that_cannot_be_used_is_explained_and_kept_in_the_box(tmp_path, where):
    client, state, _ = web(tmp_path)
    typed = "" if not where else str(tmp_path / where)
    page = client.post("/setup/", save_form(typed))
    assert page.status_code == 200
    if not where:
        assert EMPTY_PATH in text(page)
    else:
        assert f'value="{typed}"' in html(page)
        assert "missing" in text(page)
    assert not state.config_path.exists()


def test_saving_keeps_the_ai_settings_the_page_was_given(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    save_config(
        state.config_path,
        Config(course_dir=course, ai_provider="gemini", ai_model="gemini-x"),
    )
    state.start()
    page = client.get("/setup/")
    assert 'value="gemini-x"' in html(page)
    settled(state)


def test_a_saved_course_that_is_gone_is_explained(tmp_path):
    client, state, _ = web(tmp_path)
    gone = tmp_path / "gone"
    save_config(state.config_path, Config(course_dir=gone, recent=(gone,)))
    state.start()
    assert client.get("/").url == "/setup/"
    page = client.get("/setup/")
    assert str(gone) in html(page)
    assert "gone" in text(page)


# Recent courses and the demo


def test_recent_courses_are_listed_with_the_demo_named_as_such(tmp_path):
    course = make_course(tmp_path / "course")
    demo = FakeDemo(tmp_path / "cache", ready=True)
    client, state, _ = web(tmp_path, demo=demo)
    save_config(
        state.config_path, Config(course_dir=course, recent=(course, demo.folder))
    )
    state.start()
    page = client.get("/setup/")
    assert "Added courses" in text(page)
    assert str(course) in text(page)
    assert "DEMO" in text(page)
    assert str(demo.folder) not in text(page)  # not its cache path
    response = client.post("/setup/", save_form(course, action="recent:1"))
    assert response.url == "/"
    assert state.is_demo(load_config(state.config_path).course_dir)
    settled(state)


def test_a_course_can_be_taken_off_the_list_on_the_setup_page(tmp_path):
    course = make_course(tmp_path / "course")
    other = make_course(tmp_path / "other")
    client, state, _ = web(tmp_path)
    save_config(state.config_path, Config(course_dir=course, recent=(course, other)))
    state.start()
    page = html(client.get("/setup/"))
    assert 'value="remove:1"' in page
    assert 'value="remove:0"' not in page  # the open course stays
    response = client.post("/setup/", save_form(course, action="remove:1"))
    assert response.status_code == 200
    assert str(other) not in text(response)
    assert load_config(state.config_path).recent == (course,)
    settled(state)


def test_trying_the_demo_shows_the_download_then_opens_it(tmp_path):
    demo = FakeDemo(tmp_path / "cache")
    client, state, _ = web(tmp_path, demo=demo)
    page = client.post("/setup/", save_form(action="demo"))
    assert page.status_code == 200
    assert 'hx-get="/setup/demo/"' in html(page)  # the page asks how it goes
    settled(state)
    status = client.get("/setup/demo/")
    assert status.headers["HX-Redirect"] == "/"
    assert state.is_demo(state.session.course_dir)


def test_a_downloaded_demo_opens_at_once(tmp_path):
    demo = FakeDemo(tmp_path / "cache", ready=True)
    client, state, _ = web(tmp_path, demo=demo)
    assert "Refresh the demo" in text(client.get("/setup/"))
    response = client.post("/setup/", save_form(action="demo"))
    assert response.url == "/"
    assert demo.downloads == 0
    settled(state)


def test_a_failed_demo_download_is_explained(tmp_path):
    demo = FakeDemo(tmp_path / "cache", failure=DemoError("No network."))
    client, state, _ = web(tmp_path, demo=demo)
    client.post("/setup/", save_form(action="demo"))
    settled(state)
    status = client.get("/setup/demo/")
    assert "HX-Redirect" not in status.headers
    assert "No network." in text(status)


# Browsing


def test_browsing_fills_in_the_chosen_folder(tmp_path):
    chosen = make_course(tmp_path / "chosen")
    client, _, _ = web(tmp_path, picker=lambda start: chosen)
    fragment = client.post("/setup/browse/", {"course_dir": ""})
    assert f'value="{chosen}"' in html(fragment)


def test_a_folder_picker_that_cannot_open_is_explained(tmp_path):
    def broken(start):
        raise OSError("no desktop session")

    client, _, _ = web(tmp_path, picker=broken)
    fragment = client.post("/setup/browse/", {"course_dir": "typed"})
    assert "no desktop session" in text(fragment)
    assert 'value="typed"' in html(fragment)


# Editors and theme


def test_editors_that_were_not_found_cannot_be_chosen(tmp_path):
    client, _, desktop = web(tmp_path)
    desktop.editors["typora"].available = False
    page = html(client.get("/setup/"))
    [typora] = re.findall(r'<input[^>]*value="typora"[^>]*>', page)
    assert "disabled" in typora
    assert "(not found)" in text(client.get("/setup/"))


def test_the_chosen_theme_is_applied_to_every_page(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    client.post("/setup/", save_form(course, theme="dark"))
    assert 'data-theme="dark"' in html(client.get("/setup/"))
    client.post("/setup/", save_form(course, theme="auto"))
    assert "data-theme" not in html(client.get("/setup/"))
    settled(state)


# Resetting and the log


def test_reset_forgets_the_settings_and_starts_over(tmp_path):
    course = make_course(tmp_path / "course")
    client, state, _ = web(tmp_path)
    client.post("/setup/", save_form(course))
    settled(state)
    response = client.post("/setup/reset/")
    assert response.url == "/setup/"
    assert not state.config_path.exists()
    assert client.get("/").url == "/setup/"


def test_the_activity_log_is_shown_and_can_be_deleted(tmp_path):
    client, state, _ = web(tmp_path)
    state.log_path.parent.mkdir(parents=True, exist_ok=True)
    state.log_path.write_text("x" * 2000, encoding="utf-8")
    page = client.get("/setup/")
    assert str(state.log_path) in text(page)
    assert "2 KB" in text(page)
    client.post("/setup/delete-log/")
    assert not state.log_path.exists()


# Only this computer, only with a token


def test_a_form_posted_without_its_csrf_token_is_refused(tmp_path):
    client, _, _ = web(tmp_path)
    strict = Client(SERVER_NAME="127.0.0.1", enforce_csrf_checks=True)
    response = strict.post("/setup/reset/")
    assert response.status_code == 403
    assert client.get("/setup/").status_code == 200  # the page itself is fine


def test_a_request_naming_another_host_is_refused(tmp_path):
    web(tmp_path)
    other = Client(SERVER_NAME="evil.example")
    assert other.get("/setup/").status_code == 400


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
