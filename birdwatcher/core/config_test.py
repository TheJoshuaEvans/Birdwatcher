"""
Contract tests for birdwatcher.core.config.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import json
import sys
from pathlib import Path

import pytest

from birdwatcher.core.ai import CUSTOM, GEMINI, OPENROUTER
from birdwatcher.core.config import (
    DEFAULT_EDITOR,
    DEFAULT_SHOWN_SEVERITIES,
    THEME_AUTO,
    Config,
    default_config_path,
    load_config,
    save_config,
    with_course,
    without_course,
)
from birdwatcher.core.findings import Severity


def test_saved_settings_load_back(tmp_path):
    path = tmp_path / "config.json"
    save_config(path, Config(course_dir=Path(r"C:\courses\CS212 Materials")))
    assert load_config(path) == Config(course_dir=Path(r"C:\courses\CS212 Materials"))


def test_saving_creates_the_folder_and_replaces_earlier_settings(tmp_path):
    path = tmp_path / "new" / "folder" / "config.json"
    save_config(path, Config(course_dir=Path("first")))
    save_config(path, Config(course_dir=Path("second")))
    assert load_config(path) == Config(course_dir=Path("second"))


def test_missing_file_means_not_set_up(tmp_path):
    assert load_config(tmp_path / "config.json") is None


@pytest.mark.parametrize(
    "content",
    ["", "not json", "[]", '{"other": 1}', '{"course_dir": 5}'],
    ids=["empty", "not-json", "not-an-object", "no-course-dir", "wrong-type"],
)
def test_unreadable_settings_mean_not_set_up(tmp_path, content):
    path = tmp_path / "config.json"
    path.write_text(content, encoding="utf-8")
    assert load_config(path) is None


def test_editor_and_recent_courses_load_back(tmp_path):
    path = tmp_path / "config.json"
    config = Config(
        course_dir=Path("a"), editor="typora", recent=(Path("a"), Path("b"))
    )
    save_config(path, config)
    assert load_config(path) == config


def test_older_settings_without_editor_or_recent_still_load(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"course_dir": "C:/courses/CS212"}', encoding="utf-8")
    config = load_config(path)
    assert config.course_dir == Path("C:/courses/CS212")
    assert config.editor == DEFAULT_EDITOR
    assert config.recent == (Path("C:/courses/CS212"),)


def test_unreadable_editor_or_recent_fall_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        '{"course_dir": "a", "editor": 5, "recent": ["b", 7, null]}', encoding="utf-8"
    )
    config = load_config(path)
    assert config.editor == DEFAULT_EDITOR
    assert config.recent == (Path("b"),)


def test_choosing_a_course_puts_it_first_in_the_recent_list(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    config = Config(course_dir=first, recent=(first,))
    config = with_course(config, second)
    assert config.course_dir == second
    assert config.recent == (second, first)
    config = with_course(config, first)
    assert config.recent == (first, second)


def test_the_same_folder_spelled_differently_is_listed_once(tmp_path, monkeypatch):
    (tmp_path / "course").mkdir()
    monkeypatch.chdir(tmp_path)
    config = Config(course_dir=tmp_path / "course", recent=(tmp_path / "course",))
    assert with_course(config, Path("course")).recent == (Path("course"),)


def test_the_course_list_keeps_every_course_chosen(tmp_path):
    config = Config(course_dir=tmp_path)
    for number in range(12):
        config = with_course(config, tmp_path / str(number))
    assert config.recent == tuple(tmp_path / str(n) for n in reversed(range(12)))


def test_a_course_can_be_taken_off_the_list(tmp_path, monkeypatch):
    (tmp_path / "b").mkdir()
    monkeypatch.chdir(tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    config = Config(course_dir=a, recent=(a, b))
    assert without_course(config, Path("b")).recent == (a,)  # however spelled
    assert without_course(config, a) == config  # never the open course


def test_choosing_a_course_keeps_the_editor(tmp_path):
    config = Config(course_dir=tmp_path, editor="typora")
    assert with_course(config, tmp_path / "other").editor == "typora"


def test_the_theme_loads_back_and_defaults_to_auto(tmp_path):
    path = tmp_path / "config.json"
    assert Config(course_dir=Path("a")).theme == THEME_AUTO
    save_config(path, Config(course_dir=Path("a"), theme="nord"))
    assert load_config(path).theme == "nord"


def test_older_settings_without_a_theme_match_the_system(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"course_dir": "a", "theme": 3}', encoding="utf-8")
    assert load_config(path).theme == THEME_AUTO


def test_settings_from_an_earlier_version_with_settings_now_gone_still_load(
    tmp_path,
):
    path = tmp_path / "config.json"
    path.write_text('{"course_dir": "a", "split": 35}', encoding="utf-8")
    assert load_config(path) == Config(course_dir=Path("a"), recent=(Path("a"),))
    save_config(path, load_config(path))
    assert "split" not in path.read_text(encoding="utf-8")


def test_shown_severities_load_back_and_default_to_errors_and_warnings(tmp_path):
    path = tmp_path / "config.json"
    assert Config(course_dir=Path("a")).shown_severities == {
        Severity.ERROR,
        Severity.WARNING,
    }
    save_config(path, Config(course_dir=Path("a"), shown_severities={Severity.INFO}))
    assert load_config(path).shown_severities == {Severity.INFO}
    save_config(path, Config(course_dir=Path("a"), shown_severities=frozenset()))
    assert load_config(path).shown_severities == frozenset()


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ('"error"', DEFAULT_SHOWN_SEVERITIES),
        ("3", DEFAULT_SHOWN_SEVERITIES),
        ('["info", "loud", 7]', {Severity.INFO}),
        ('["warning", {}, []]', {Severity.WARNING}),
    ],
    ids=["not-a-list", "number", "unknown-names", "not-names"],
)
def test_unreadable_shown_severities_fall_back(tmp_path, stored, expected):
    path = tmp_path / "config.json"
    path.write_text(
        f'{{"course_dir": "a", "shown_severities": {stored}}}', encoding="utf-8"
    )
    assert load_config(path).shown_severities == expected


def test_hidden_checks_load_back_and_default_to_none(tmp_path):
    path = tmp_path / "config.json"
    assert Config(course_dir=Path("a")).hidden_checks == frozenset()
    hidden = frozenset({"spelling", "dead-link"})
    save_config(path, Config(course_dir=Path("a"), hidden_checks=hidden))
    assert load_config(path).hidden_checks == hidden


@pytest.mark.parametrize(
    ("stored", "expected"),
    [('"spelling"', frozenset()), ('["spelling", 7, {}]', frozenset({"spelling"}))],
    ids=["not-a-list", "not-names"],
)
def test_unreadable_hidden_checks_fall_back(tmp_path, stored, expected):
    path = tmp_path / "config.json"
    path.write_text(
        f'{{"course_dir": "a", "hidden_checks": {stored}}}', encoding="utf-8"
    )
    assert load_config(path).hidden_checks == expected


def test_ai_settings_default_to_openrouters_free_router():
    config = Config(course_dir=Path("a"))
    assert (config.ai_provider, config.ai_model, config.ai_url) == (
        OPENROUTER,
        "openrouter/free",
        "",
    )


def test_ai_settings_load_back(tmp_path):
    path = tmp_path / "config.json"
    config = Config(
        course_dir=Path("a"),
        ai_provider=CUSTOM,
        ai_model="qwen3:8b",
        ai_url="http://localhost:1234/v1",
    )
    save_config(path, config)
    assert load_config(path) == config


def test_ai_settings_never_hold_a_key(tmp_path):
    path = tmp_path / "config.json"
    save_config(path, Config(course_dir=Path("a")))
    assert "key" not in path.read_text(encoding="utf-8").lower()


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("{}", (OPENROUTER, "openrouter/free", "")),
        ('{"ai_provider": "gemini"}', (GEMINI, "", "")),
        (
            '{"ai_provider": "nonsense", "ai_model": "x", "ai_url": "y"}',
            (OPENROUTER, "openrouter/free", "y"),
        ),
        (
            '{"ai_provider": 3, "ai_model": [], "ai_url": {}}',
            (OPENROUTER, "openrouter/free", ""),
        ),
    ],
    ids=["older-file", "no-model", "unknown-provider", "wrong-types"],
)
def test_unreadable_ai_settings_fall_back(tmp_path, stored, expected):
    path = tmp_path / "config.json"
    data = json.loads(stored)
    data["course_dir"] = "a"
    path.write_text(json.dumps(data), encoding="utf-8")
    config = load_config(path)
    assert (config.ai_provider, config.ai_model, config.ai_url) == expected


def test_default_path_is_a_json_file_named_for_birdwatcher():
    path = default_config_path()
    assert path.name == "config.json"
    assert "birdwatcher" in str(path).lower()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
