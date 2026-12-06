"""
Birdwatcher's saved settings: a small JSON file in the user's config folder.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path

from platformdirs import user_config_dir

from birdwatcher.core.ai import DEFAULT_PROVIDER, PROVIDERS
from birdwatcher.core.findings import Severity

CONFIG_FILE = "config.json"
AI_PROVIDER_KEY = "ai_provider"
AI_MODEL_KEY = "ai_model"
AI_URL_KEY = "ai_url"
COURSE_DIR_KEY = "course_dir"
EDITOR_KEY = "editor"
RECENT_KEY = "recent"
DEFAULT_EDITOR = "vscode"
THEME_KEY = "theme"
THEME_AUTO = "auto"  # follow the system's light or dark mode
SHOWN_SEVERITIES_KEY = "shown_severities"
HIDDEN_CHECKS_KEY = "hidden_checks"
# Which severities the findings list shows until the user chooses
DEFAULT_SHOWN_SEVERITIES = frozenset({Severity.ERROR, Severity.WARNING})


@dataclass(frozen=True)
class Config:
    """
    Birdwatcher's settings.

    Attributes:
        course_dir (Path): The local clone of the course repository to check.
        editor (str): Which editor opens files (an id the user interface
            understands, such as "vscode").
        recent (tuple[Path, ...]): The course list: every course folder chosen
            (and not taken off with without_course), most recently used
            first.
        theme (str): "light" or "dark", or THEME_AUTO to follow the
            system's light or dark mode (the web app treats any other name
            as THEME_AUTO).
        shown_severities (frozenset[Severity]): The severities the findings
            list shows (it may be empty).
        hidden_checks (frozenset[str]): The checks (by id) whose findings
            the views leave out; a check not named here is shown, so a new
            check shows from the start.
        ai_provider (str): The id of the chat completion provider (one of
            core.ai.PROVIDERS).
        ai_model (str): The model to use, as the provider spells it ("" when
            none is chosen).
        ai_url (str): The address of the custom provider's API ("" when not
            entered). API keys are never part of the settings.
    """

    course_dir: Path
    editor: str = DEFAULT_EDITOR
    recent: tuple[Path, ...] = ()
    theme: str = THEME_AUTO
    shown_severities: frozenset[Severity] = DEFAULT_SHOWN_SEVERITIES
    hidden_checks: frozenset[str] = frozenset()
    ai_provider: str = DEFAULT_PROVIDER
    ai_model: str = PROVIDERS[DEFAULT_PROVIDER].default_model
    ai_url: str = ""


def with_course(config, course_dir):
    """
    The settings with another course folder chosen.

    Args:
        config (Config): The current settings.
        course_dir (Path): The chosen course folder.

    Returns:
        Config: The same settings with course_dir set and the folder first in
            the recent list; the list holds no folder twice (the same folder
            spelled differently counts once).
    """
    chosen = Path(course_dir).resolve()
    others = [path for path in config.recent if Path(path).resolve() != chosen]
    return replace(
        config, course_dir=Path(course_dir), recent=(Path(course_dir), *others)
    )


def without_course(config, course_dir):
    """
    The settings with a course taken off the course list (`recent`); the open
    course (course_dir) is never taken off.

    Args:
        config (Config): The current settings.
        course_dir (Path): The course folder (the same folder spelled
            differently counts as it).

    Returns:
        Config: The settings without it on the list.
    """
    gone = Path(course_dir).resolve()
    if gone == Path(config.course_dir).resolve():
        return config
    kept = tuple(path for path in config.recent if Path(path).resolve() != gone)
    return replace(config, recent=kept)


def default_config_path():
    """
    Where the settings are kept for the current user.

    Returns:
        Path: config.json in the user's config folder for Birdwatcher (on
            Windows, under %LOCALAPPDATA%).
    """
    return Path(user_config_dir("birdwatcher", appauthor=False)) / CONFIG_FILE


def load_config(path):
    """
    Read saved settings.

    Args:
        path (Path): The settings file.

    Returns:
        Config | None: The settings, or None when the file does not exist or
            has no readable course folder (it is then treated as not set up).
            A missing or unreadable editor is DEFAULT_EDITOR and a missing or
            unreadable theme is THEME_AUTO; shown severities that are not a
            list are DEFAULT_SHOWN_SEVERITIES, and unknown names in the list
            are left out; hidden checks that are not a list are none; unreadable recent entries are left out, and a file
            from before the recent list existed (no "recent" key) gets one
            holding just the course folder. An unknown AI provider is
            DEFAULT_PROVIDER with its default model; a missing model is the
            provider's default model, and a missing custom address is "".
            Settings this version does not have (such as an earlier
            version's) are left out.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    course_dir = data.get(COURSE_DIR_KEY) if isinstance(data, dict) else None
    if not isinstance(course_dir, str):
        return None
    editor = data.get(EDITOR_KEY)
    listed = data.get(RECENT_KEY, [course_dir])
    recent = tuple(
        Path(entry)
        for entry in (listed if isinstance(listed, list) else [])
        if isinstance(entry, str)
    )
    theme = data.get(THEME_KEY)
    return Config(
        course_dir=Path(course_dir),
        editor=editor if isinstance(editor, str) else DEFAULT_EDITOR,
        recent=recent,
        theme=theme if isinstance(theme, str) else THEME_AUTO,
        shown_severities=_severities(data.get(SHOWN_SEVERITIES_KEY)),
        hidden_checks=_names(data.get(HIDDEN_CHECKS_KEY)),
        **_ai_settings(data),
    )


def _ai_settings(data):
    """The AI fields of Config from saved settings, with fallbacks."""
    provider = data.get(AI_PROVIDER_KEY)
    model = data.get(AI_MODEL_KEY)
    url = data.get(AI_URL_KEY)
    if provider not in PROVIDERS:
        provider, model = DEFAULT_PROVIDER, None
    return {
        "ai_provider": provider,
        "ai_model": model
        if isinstance(model, str)
        else PROVIDERS[provider].default_model,
        "ai_url": url if isinstance(url, str) else "",
    }


def _severities(stored):
    """The shown severities from their saved names."""
    if not isinstance(stored, list):
        return DEFAULT_SHOWN_SEVERITIES
    known = {severity.value: severity for severity in Severity}
    return frozenset(
        known[name] for name in stored if isinstance(name, str) and name in known
    )


def _names(stored):
    """A set of names from a saved list (anything else is no names)."""
    if not isinstance(stored, list):
        return frozenset()
    return frozenset(name for name in stored if isinstance(name, str))


def save_config(path, config):
    """
    Save settings, creating the file's folder if needed and replacing any
    earlier settings.

    Args:
        path (Path): The settings file.
        config (Config): The settings to save.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        COURSE_DIR_KEY: str(config.course_dir),
        EDITOR_KEY: config.editor,
        RECENT_KEY: [str(folder) for folder in config.recent],
        THEME_KEY: config.theme,
        SHOWN_SEVERITIES_KEY: sorted(
            severity.value for severity in config.shown_severities
        ),
        HIDDEN_CHECKS_KEY: sorted(config.hidden_checks),
        AI_PROVIDER_KEY: config.ai_provider,
        AI_MODEL_KEY: config.ai_model,
        AI_URL_KEY: config.ai_url,
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
