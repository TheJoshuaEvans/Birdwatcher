"""
The app: starts on the right screen, moves between screens, saves settings.

The setup page (setup.py) takes the path of the local course repository. The
findings view (findings.py) shows every finding in a table on the left and the
highlighted finding on the right: its check, severity, location, message, and
the source lines around it. Mouse and keyboard both work:

- Click a finding (or move to it with the arrow keys) to show it.
- Click it again, or press Enter or o, to open the file at that line in the
  editor.
- r runs the checks again, so a fix can be confirmed without leaving the app.
- s opens the setup page, to choose another course folder.
- q quits.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import logging
import os
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path

from platformdirs import user_cache_dir
from textual import work
from textual.app import App

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.checks.spelling_triage import VERDICT_FILE
from birdwatcher.core.ai import (
    PROVIDERS,
    AiError,
    KeyStore,
    ModelInfo,
    Reply,
    chat,
    connect,
    find_key,
    list_models,
)
from birdwatcher.core.config import (
    DEFAULT_EDITOR,
    THEME_AUTO,
    Config,
    load_config,
    save_config,
    with_course,
)
from birdwatcher.core.course import check_course, course_problem
from birdwatcher.core.demo import DemoCourse, DemoError
from birdwatcher.core.fix_log import FIX_LOG_FILE
from birdwatcher.core.ignores import IGNORE_FILE
from birdwatcher.core.log import LOG_FILE
from birdwatcher.core.run import RunResult
from birdwatcher.core.web import LINK_CACHE_FILE, MAX_AGE, look_up_links
from birdwatcher.ui.system import (
    Editor,
    choose_folder_dialog,
    desktop_editors,
    show_in_file_browser,
    system_key_store,
    system_prefers_dark,
)

DARK_THEME, LIGHT_THEME = "textual-dark", "textual-light"  # for THEME_AUTO
_log = logging.getLogger(__name__)
from birdwatcher.ui.tui.findings import FindingsScreen
from birdwatcher.ui.tui.setup import SetupChoice, SetupScreen


def check_with_every_check(
    course_dir, on_event=None, should_stop=None, link_cache=None, fresh=False
):
    """
    Run every registered check over a course folder, using the network for
    the checks that need it.

    Args:
        course_dir (Path): The course folder.
        on_event (Callable | None): Receives the run's events, as for
            core.course.check_course.
        should_stop (Callable[[], bool] | None): Stops the run once it
            returns True.
        link_cache (Path | None): Where answers from web servers are kept
            for a day (see core.web.look_up_links); None keeps none.
        fresh (bool): Ask web servers again about every address, replacing
            the answers kept in link_cache.

    Returns:
        RunResult: The results of checks.ALL_CHECKS.
    """
    max_age = timedelta(0) if fresh else MAX_AGE
    look_up = partial(look_up_links, cache_path=link_cache, max_age=max_age)
    return check_course(course_dir, ALL_CHECKS, on_event, should_stop, look_up)


class BirdwatcherApp(App):
    """
    The Birdwatcher window.

    It opens on the setup page when no course folder is saved, or when the saved
    folder can no longer be used (the page then shows the saved path and the
    reason). The setup page lists the recent course folders (most recent
    first; choosing one switches to it at once, unless it can no longer be
    used, which the page explains), takes another course folder's path, and
    offers the editors (those not found on this computer cannot be chosen; the
    saved one is selected). Enter or the Save button checks that the folder
    can be used, saves it with the chosen editor, and checks the course. An
    unusable folder is explained on the page and not saved. The Browse button
    (or Ctrl+O) picks the folder in a folder picker instead, starting at the
    typed path; a picked folder is filled in and saved the same way, and a
    cancelled picker changes nothing. If no picker can be shown, the page says
    so and typing the path still works. Every chosen folder goes to the front
    of the recent list. From the findings, s reopens the setup page filled in
    with the current folder, and Escape there returns without changes.

    AI model: the setup page's AI MODEL tab (see ai_panel.AiPanel) chooses
    the chat completion provider and model, saved with the rest of the page
    (keys go to `keys`, never the settings file), and holds a test chat.

    Theme: the setup page also lists the color themes, starting with "Match
    the system", the default, which shows textual-light in the system's light
    mode and textual-dark otherwise. Choosing a theme there shows it at once;
    Save keeps it and Escape puts the previous one back. A theme chosen from
    Textual's command palette (Ctrl+P) is saved too.

    Layout: in a window at least findings.NARROW_WIDTH columns wide, the
    findings and the detail sit side by side, split as last dragged
    (remembered in the settings; half and half at first). In a narrower window
    the findings fill it, and z opens the highlighted finding's detail as its
    own page. At any width, z (or Escape) toggles the detail filling the
    window, and n / p keep moving between findings while it does. The layout
    follows the window as it is resized.

    The findings view's subtitle names the course folder and the number of
    findings. Checking runs in a background thread, so the window stays
    responsive; a run that fails shows its error in the window instead of
    closing it. Files open in the chosen editor; one that cannot go to a line
    opens the file at the top and a notification names the line. Failures to
    open the editor are reported as notifications.

    Fixing: a finding with a fix shows the change (before and after) and a FIX
    button at the bottom of its panel; the button or f applies it to the file
    and checks again. A fix that no longer applies (the line changed) is
    refused with a notification. Fixed findings are remembered per course
    folder in the fix log, across launches, and stay in the list in their
    finding's place, labelled FIXED, with the change, whether the re-check
    still reports the problem, and buttons (with keys): View in editor (e)
    opens the fixed line, View on site (w) opens the section the fixed link
    leads to on the published site (only when its address is known), Undo (u)
    puts the original text back and checks again (refused if the line changed
    since), and Clear (c) forgets the fix without touching the file. C clears
    every fixed finding of the course. The footer lists only the keys that
    apply to the selected row.

    Ignoring: i or the Ignore button on an open finding opens a dialog that
    names it and takes an optional reason (for an error, it also warns that
    readers are affected); confirming hides the finding, cancelling changes
    nothing. Ignores are remembered per course folder, across launches, and
    match a finding by its check, file and message, so they survive line
    changes. The subtitle counts ignored findings; h shows them in place,
    labelled IGNORED with their reason, and i (or Un-ignore) on one brings it
    back at once. Fixed findings cannot be ignored.

    Args:
        config_path (Path): The settings file to read and save.
        check (Callable[..., RunResult]): Checks a course folder, as
            check(course_dir, on_event=..., should_stop=...); called on a
            background thread when the findings view opens and on every
            re-run. May raise. Findings appear as each check finishes; while
            a check that reports progress runs, the watch strip shows it, and
            x (or the strip's STOP button) stops the run.
            Defaults to check_with_every_check, keeping web answers in
            core.web.LINK_CACHE_FILE next to the settings.
        editors (Mapping[str, Editor] | None): The editors on offer, by id, in
            display order; None means system.desktop_editors(). Findings about
            a whole file open at line 1.
        choose_folder (Callable[[Path | None], Path | None]): Shows a folder
            picker starting at a folder; returns the choice, or None when
            cancelled. May raise OSError when no picker can be shown.
        open_url (Callable[[str], object]): Opens an address in a browser.
        show_folder (Callable[[Path], object]): Shows a folder in the file
            browser; used to open findings about folders (Enter, o or a second
            click), which the editor cannot show.
        fix_log_path (Path | None): The fix log; None means fix_log.FIX_LOG_FILE
            in the settings file's folder.
        ignore_path (Path | None): The ignore list; None means
            ignores.IGNORE_FILE in the settings file's folder.
        prefers_dark (Callable[[], bool | None]): Whether the system is in
            dark mode (None when unknown). Defaults to
            system.system_prefers_dark.
        demo (DemoCourse | None): The demo course the setup page offers (TRY
            THE DEMO, and REFRESH DEMO once downloaded); None means a
            core.demo.DemoCourse in Birdwatcher's cache folder. Once
            downloaded, the demo's folder is chosen as SAVE would choose it,
            with everything else on the setup page: it is saved as the course
            and goes to the front of the recent list (labelled DEMO there).
            While the demo's folder is the course, the title says DEMO.
        keys (KeyStore | None): Where API keys are saved; None means
            system.system_key_store() (the system keyring). RESET SETTINGS
            forgets every provider's saved key.
        environ (Mapping[str, str] | None): The environment variables, for
            API keys; None means os.environ.
        send_chat (Callable[[Connection, list[dict]], Reply]): Sends the test
            chat's conversation, and the findings view's questions to the
            model (core.ai.chat). The findings view asks the saved AI model;
            its spelling verdicts are kept in spelling_triage.VERDICT_FILE
            beside the settings, which RESET SETTINGS forgets too.
        fetch_models (Callable[[Connection], list[ModelInfo]]): Lists a
            provider's models (core.ai.list_models).
    """

    TITLE = "BIRDWATCHER"
    DEMO_TITLE = "BIRDWATCHER · DEMO"
    CSS_PATH = "birdwatcher.tcss"

    def __init__(
        self,
        config_path: Path,
        *,
        check: Callable[..., RunResult] | None = None,
        editors: Mapping[str, Editor] | None = None,
        choose_folder: Callable[[Path | None], Path | None] = choose_folder_dialog,
        open_url: Callable[[str], object] = webbrowser.open,
        show_folder: Callable[[Path], object] = show_in_file_browser,
        fix_log_path: Path | None = None,
        ignore_path: Path | None = None,
        prefers_dark: Callable[[], bool | None] = system_prefers_dark,
        demo: DemoCourse | None = None,
        keys: KeyStore | None = None,
        environ: Mapping[str, str] | None = None,
        send_chat: Callable[..., Reply] = chat,
        fetch_models: Callable[..., list[ModelInfo]] = list_models,
    ):
        super().__init__()
        # Created here, not as a default: a test that passes no store must not
        # reach the real keyring at import time.
        self._keys = system_key_store() if keys is None else keys
        self._environ = os.environ if environ is None else environ
        self._send_chat = send_chat
        self._fetch_models = fetch_models
        self._prefers_dark = prefers_dark
        self._demo = demo or DemoCourse(user_cache_dir("birdwatcher", appauthor=False))
        self._own_theme = None  # the theme this app last set itself
        self._ignore_path = (
            Path(config_path).with_name(IGNORE_FILE)
            if ignore_path is None
            else Path(ignore_path)
        )
        self._open_url = open_url
        self._show_folder = show_folder
        self._fix_log_path = (
            Path(config_path).with_name(FIX_LOG_FILE)
            if fix_log_path is None
            else Path(fix_log_path)
        )
        self._config_path = Path(config_path)
        self._check = check or partial(
            check_with_every_check,
            link_cache=Path(config_path).with_name(LINK_CACHE_FILE),
        )
        self._editors = desktop_editors() if editors is None else dict(editors)
        self._choose_folder = choose_folder
        self._config = None
        self._findings = None

    # The activity log (core.log): every action, notification and crash

    async def run_action(self, action, default_namespace=None, namespaces=None):
        """Textual's run_action (every key binding and footer click comes
        through here), logged with the screen it ran on and whether it ran."""
        ran = await super().run_action(action, default_namespace, namespaces)
        target = default_namespace or self.screen
        where = type(target).__name__ + (f"#{target.id}" if target.id else "")
        _log.info("action %s on %s%s", action, where, "" if ran else " (not available)")
        return ran

    def notify(
        self, message, *, title="", severity="information", timeout=None, markup=True
    ):
        """Textual's notify, logged with its severity."""
        level = {"error": logging.ERROR, "warning": logging.WARNING}.get(
            severity, logging.INFO
        )
        _log.log(level, "notification: %s", message)
        super().notify(
            message, title=title, severity=severity, timeout=timeout, markup=markup
        )

    def _handle_exception(self, error):
        # Textual's private hook for every unhandled exception (the app then
        # exits); overridden only to log the traceback first.
        _log.error("crash: %s", error, exc_info=error)
        super()._handle_exception(error)

    def on_mount(self):
        _log.info(
            "window %d x %d, settings %s",
            self.size.width,
            self.size.height,
            self._config_path,
        )
        self._config = load_config(self._config_path)
        config = self._config
        self._apply_theme(THEME_AUTO if config is None else config.theme)
        self.theme_changed_signal.subscribe(self, self._theme_changed)
        problem = course_problem(config.course_dir) if config else None
        if config is None or problem:
            saved = config.course_dir if config else None
            self.push_screen(self._setup(saved, problem, False), self._course_chosen)
        else:
            self._show_findings(config.course_dir)

    def action_open_setup(self):
        """Open the setup page, filled in with the current course folder."""
        current = self._findings.course_dir if self._findings else None
        self.push_screen(self._setup(current, None, True), self._course_chosen)

    def _setup(self, course_dir, problem, can_cancel):
        config = self._config
        # Before the first save, the AI tab starts from the default settings.
        settings = config or Config(course_dir=Path())
        return SetupScreen(
            course_dir,
            problem,
            can_cancel=can_cancel,
            choose_folder=self._choose_folder,
            recent=() if config is None else config.recent,
            editors=self._editors,
            editor=DEFAULT_EDITOR if config is None else config.editor,
            themes=sorted(self.available_themes),
            theme=THEME_AUTO if config is None else config.theme,
            preview_theme=self._apply_theme,
            reset=self._reset_everything,
            start_demo=self._start_demo,
            demo_ready=self._demo.ready(),
            demo_folder=self._demo.folder,
            ai_provider=settings.ai_provider,
            ai_model=settings.ai_model,
            ai_url=settings.ai_url,
            keys=self._keys,
            environ=self._environ,
            send_chat=self._send_chat,
            fetch_models=self._fetch_models,
            log_path=self._config_path.with_name(LOG_FILE),
        )

    def _start_demo(self, refresh):
        """Open the demo, downloading it first when there is no copy yet (or
        when asked to refresh it)."""
        if self._demo.ready() and not refresh:
            self._enter_demo(self._demo.folder)
            return
        self._report_demo("Downloading the CS 212 course…")
        self._download_demo()

    @work(thread=True, exclusive=True)
    def _download_demo(self):
        def progress(done, total):
            size = f"{done / 1e6:.1f} MB" + (
                f" of {total / 1e6:.1f} MB" if total else ""
            )
            self.call_from_thread(
                self._report_demo, f"Downloading the CS 212 course… {size}"
            )

        try:
            folder = self._demo.download(progress)
        except DemoError as error:
            self.call_from_thread(self._report_demo, str(error), True)
        else:
            self.call_from_thread(self._enter_demo, folder)

    def _report_demo(self, text, problem=False):
        if isinstance(self.screen, SetupScreen):
            self.screen.show_demo_status(text, problem)

    def _enter_demo(self, folder):
        """Choose the demo's folder as the course, with the setup page's
        settings (the saved ones if the page was closed during the download)."""
        if isinstance(self.screen, SetupScreen):
            self.screen.choose(folder)  # the page's result goes to _course_chosen
            return
        settings = self._config or Config(course_dir=folder)
        self._course_chosen(
            SetupChoice(
                folder,
                settings.editor,
                settings.theme,
                ai_provider=settings.ai_provider,
                ai_model=settings.ai_model,
                ai_url=settings.ai_url,
            )
        )

    def _is_demo(self, course_dir):
        return Path(course_dir).resolve() == self._demo.folder.resolve()

    def _reset_everything(self):
        """Forget everything saved (settings, fix log, ignores, link cache,
        the downloaded demo), close the course, and start over as on a first
        run."""
        _log.info(
            "RESET SETTINGS: settings, fix log, ignores, link cache, verdicts, keys"
        )
        link_cache = self._config_path.with_name(LINK_CACHE_FILE)
        for path in (
            self._config_path,
            self._fix_log_path,
            self._ignore_path,
            link_cache,
            self._config_path.with_name(VERDICT_FILE),
        ):
            path.unlink(missing_ok=True)
        for provider_id in PROVIDERS:
            self._keys.delete(provider_id)
        self._demo.forget()
        self.title = self.TITLE
        self._config = None
        self._findings = None
        while len(self.screen_stack) > 1:
            self.pop_screen()  # the setup page, then the course's findings view
        self._apply_theme(THEME_AUTO)
        self.push_screen(self._setup(None, None, False), self._course_chosen)

    def _course_chosen(self, choice):
        if choice is None:
            # Cancelled: undo any theme the page was previewing.
            self._apply_theme(
                THEME_AUTO if self._config is None else self._config.theme
            )
            return
        base = self._config or Config(course_dir=choice.course_dir, recent=())
        chosen = replace(
            base,
            editor=choice.editor,
            theme=choice.theme,
            ai_provider=choice.ai_provider,
            ai_model=choice.ai_model,
            ai_url=choice.ai_url,
        )
        self._config = with_course(chosen, choice.course_dir)
        save_config(self._config_path, self._config)
        _log.info(
            "settings saved: course %s, editor %s, theme %s, AI %s / %s%s",
            choice.course_dir,
            choice.editor,
            choice.theme,
            choice.ai_provider,
            choice.ai_model,
            f" at {choice.ai_url}" if choice.ai_url else "",
        )
        self._apply_theme(choice.theme)
        self._show_findings(choice.course_dir)

    def _apply_theme(self, setting):
        """Show a theme setting: a theme's name, or THEME_AUTO for the system's
        light or dark mode (dark when it cannot be told)."""
        if setting in self.available_themes:
            name = setting
        else:
            name = LIGHT_THEME if self._prefers_dark() is False else DARK_THEME
        self._own_theme = name
        self.theme = name

    def _save_split(self, percent):
        self._config = replace(self._config, split=percent)
        save_config(self._config_path, self._config)

    def _save_severities(self, severities):
        if severities != self._config.shown_severities:
            self._config = replace(self._config, shown_severities=frozenset(severities))
            save_config(self._config_path, self._config)

    def _theme_changed(self, theme):
        # The signal arrives after the change, so compare names rather than set
        # a flag: a theme this app did not set came from the user (Ctrl+P).
        if theme.name == self._own_theme:
            return
        self._own_theme = theme.name
        if self._config is not None:
            self._config = replace(self._config, theme=theme.name)
            save_config(self._config_path, self._config)

    def _open_file(self, path, line):
        """Open a file at a line in the chosen editor (see the class docs)."""
        editor_id = DEFAULT_EDITOR if self._config is None else self._config.editor
        editor = self._editors.get(editor_id)
        if editor is None or not editor.available:
            raise FileNotFoundError(f"the chosen editor ({editor_id}) was not found")
        editor.open(path, line)
        if not editor.opens_at_line and line > 1:
            self.notify(f"{editor.name} opens files at the top: look at line {line}.")

    def _ai_connection(self):
        """The saved AI model, ready to ask (see FindingsScreen)."""
        settings = self._config or Config(course_dir=Path())
        provider = PROVIDERS.get(settings.ai_provider)
        key = None
        if provider is not None:
            key = find_key(provider, self._keys.get(provider.id), self._environ)
        try:
            return connect(
                settings.ai_provider, settings.ai_model, key, settings.ai_url
            )
        except AiError as error:
            raise AiError(f"{error} (Setup, s: the AI MODEL tab)") from error

    def _show_findings(self, course_dir):
        self.title = self.DEMO_TITLE if self._is_demo(course_dir) else self.TITLE
        if self._findings is None:
            settings = self._config
            self._findings = FindingsScreen(
                course_dir,
                self._check,
                self._open_file,
                self._open_url,
                self._show_folder,
                self._fix_log_path,
                self._ignore_path,
                split=settings.split,
                save_split=self._save_split,
                shown_severities=settings.shown_severities,
                save_severities=self._save_severities,
                ai_connection=self._ai_connection,
                send_chat=self._send_chat,
                verdict_path=self._config_path.with_name(VERDICT_FILE),
            )
            self.push_screen(self._findings)
        else:
            self._findings.change_course(course_dir)
