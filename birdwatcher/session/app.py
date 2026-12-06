"""
The application's state between pages: the saved settings, the course being
watched (a CourseSession), the demo course, resetting everything, and the AI
model to ask.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import os
import threading
import time
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import partial
from pathlib import Path

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.checks.spelling_triage import VERDICT_FILE
from birdwatcher.core.activity import KEY, OPEN, SETTINGS, activity
from birdwatcher.core.ai import (
    PROVIDERS,
    AiError,
    chat,
    connect,
    find_key,
    list_models,
    listing,
)
from birdwatcher.core.config import (
    DEFAULT_EDITOR,
    THEME_AUTO,
    Config,
    load_config,
    save_config,
    with_course,
    without_course,
)
from birdwatcher.core.course import check_course, course_problem, courses_in
from birdwatcher.core.demo import DemoError
from birdwatcher.core.fix_log import FIX_LOG_FILE
from birdwatcher.core.ignores import IGNORE_FILE, PATH_IGNORE_FILE
from birdwatcher.core.log import LOG_FILE, delete_log, log_files
from birdwatcher.core.web import LINK_CACHE_FILE, MAX_AGE, look_up_links
from birdwatcher.session.ai import FAILED, ChatLine, TestChat, key_status
from birdwatcher.session.course import ERROR, INFO, CourseSession, Notice
from birdwatcher.session.watch import CourseError, Watches

_log = logging.getLogger(__name__)

EMPTY_PATH = "Type the path of a course folder, or browse to one."
_DEFAULTS = Config(course_dir=Path())


def check_with_every_check(
    course_dir,
    on_event=None,
    should_stop=None,
    link_cache=None,
    fresh=False,
    skipped=(),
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
        skipped (Sequence[str]): Files and folders not to check (see
            core.run.run_checks).

    Returns:
        RunResult: The results of checks.ALL_CHECKS.
    """
    max_age = timedelta(0) if fresh else MAX_AGE
    look_up = partial(look_up_links, cache_path=link_cache, max_age=max_age)
    return check_course(
        course_dir, ALL_CHECKS, on_event, should_stop, look_up, skipped=skipped
    )


@dataclass(frozen=True)
class Choice:
    """
    The settings chosen on the setup page.

    Attributes:
        course_dir (Path | None): The course folder (None when none was
            given).
        editor (str): The id of the editor that opens files.
        theme (str): The theme setting (THEME_AUTO, "light" or "dark").
        ai_provider (str): The AI provider's id (core.ai.PROVIDERS).
        ai_model (str): The model.
        ai_url (str): The custom provider's address, if any.
    """

    course_dir: Path | None
    editor: str = DEFAULT_EDITOR
    theme: str = THEME_AUTO
    ai_provider: str = _DEFAULTS.ai_provider
    ai_model: str = _DEFAULTS.ai_model
    ai_url: str = ""


@dataclass(frozen=True)
class DemoStatus:
    """
    How getting the demo course is going.

    Attributes:
        text (str): What to say ("" before anything was asked).
        problem (bool): Whether it failed.
        busy (bool): Whether it is downloading now.
    """

    text: str = ""
    problem: bool = False
    busy: bool = False


@dataclass(frozen=True)
class OtherCourse:
    """
    A course on the list besides the open one, as last checked read-only.

    Attributes:
        course_dir (Path): Its folder.
        name (str): Its folder's name.
        demo (bool): Whether it is the demo.
        snapshot (Snapshot | None): Its findings (session.watch), or None
            until its first check ends (or when it cannot be checked).
        problem (str | None): Why it cannot be checked, if it cannot.
    """

    course_dir: Path
    name: str
    demo: bool
    snapshot: object = None
    problem: str | None = None


class AppState:
    """
    Birdwatcher's state between pages.

    The saved settings (core.config) name the course being watched. start()
    opens it, unless none is saved or it can no longer be used. Choosing a
    course on the setup page (choose) saves every setting on the page with it
    and opens it; a course folder that cannot be used is refused, with the
    reason, and nothing is saved. The course open is the `session`, which
    starts checking when opened; choosing the same course again keeps its
    session.

    The demo is a course like any other, downloaded on first use into the
    demo's folder (try_demo), then chosen with the page's settings. Its
    folder in the recent list, and as the course, is the demo (is_demo).

    reset() forgets everything saved but the activity log: the settings, the
    fix log, the ignores, the link cache, the AI verdicts, the saved API keys
    and the downloaded demo; no course is open afterwards.

    Args:
        config_path (Path): The settings file; the other files (fix log,
            ignores, link cache, verdicts, activity log) sit beside it.
        editors (Mapping[str, Editor]): The editors on offer, by id; each has
            name, available, opens_at_line and open(path, line).
        show_folder (Callable[[Path], object]): Shows a folder in the file
            browser.
        demo (DemoCourse): The demo course (core.demo.DemoCourse).
        keys (KeyStore): Where API keys are saved.
        environ (Mapping[str, str]): The environment variables, for API keys.
        check (Callable[..., RunResult] | None): Checks a course, as
            CourseSession takes it; None means check_with_every_check with
            the link cache beside the settings.
        send_chat (Callable[[Connection, list[dict]], Reply]): Sends a
            conversation to a model (core.ai.chat).
        fetch_models (Callable[[Connection], list[ModelInfo]]): Lists a
            provider's models (core.ai.list_models).
        choose_folder (Callable[[Path | None], Path | None] | None): The
            folder picker: starts at a folder, returns the choice or None when
            cancelled, raises OSError when it cannot be shown. None means
            there is none.
        activity (ActivityFeed | None): This launch's activity events
            (core.activity), for the Activity page; None means none are kept.
        env_file (Path | None): A .env file whose keys are used after the
            environment's (core.ai.find_key), read again each time a key is
            needed; None means no file.
        course_checks (Sequence[Check] | None): The checks the other courses
            on the list are watched with (other_courses); None means every
            check (checks.ALL_CHECKS).

    Attributes:
        chat (TestChat): The setup page's test chat.
        activity (ActivityFeed | None): The `activity` given.
    """

    def __init__(
        self,
        config_path,
        *,
        editors,
        show_folder,
        demo,
        keys,
        environ,
        check=None,
        send_chat=chat,
        fetch_models=list_models,
        choose_folder=None,
        activity=None,
        env_file=None,
        course_checks=None,
    ):
        self.config_path = Path(config_path)
        self.activity = activity
        self._env_file = env_file
        # The other courses on the list, watched read-only (other_courses).
        self._watches = Watches(self.config_path, checks=course_checks)
        self._others = {}  # folder name (normcase): (Snapshot | None, problem)
        self._others_worker = None
        self._others_version = 0
        self._choose_folder = choose_folder
        self._fetch_models = fetch_models
        self.chat = TestChat(send_chat)
        self.editors = editors
        self.demo = demo
        self.keys = keys
        self.environ = environ
        self.send_chat = send_chat
        self._show_folder = show_folder
        self._check = check or partial(
            check_with_every_check, link_cache=self._beside(LINK_CACHE_FILE)
        )
        self._lock = threading.RLock()
        self._threads = []
        self._demo_status = DemoStatus()
        self.config = None
        self.session = None

    def _beside(self, name):
        return self.config_path.with_name(name)

    # The course

    def start(self):
        """
        Load the settings and open the saved course, if it can be used.

        Returns:
            str | None: Why the saved course cannot be opened (the setup page
                shows it), or None when it was opened or none is saved.
        """
        with self._lock:
            self.config = load_config(self.config_path)
            if self.config is None:
                return None
            problem = course_problem(self.config.course_dir)
            if problem:
                return problem
            self._open(self.config.course_dir)
            return None

    # The other courses

    def other_courses(self, refresh=True):
        """
        The courses on the list besides the open one, by name, each as last
        checked: read-only, without the network (session.watch), with the
        ignores made in the web app. Until a course's first check ends, its
        snapshot is None.

        Args:
            refresh (bool): Have a background worker check them again, one at
                a time, where their files changed (a course whose files did
                not change costs only a look at them), unless it is already
                at work. False only reads what is known (for polling).

        Returns:
            list[OtherCourse]: The courses.
        """
        with self._lock:
            if self.config is None:
                return []
            open_course = self.config.course_dir
            folders = [
                Path(folder)
                for folder in self.config.recent
                if not _same(folder, open_course)
            ]
            if refresh and folders and not self.other_courses_busy():
                worker = threading.Thread(
                    target=self._check_others, args=(folders,), daemon=True
                )
                self._others_worker = worker
                self._threads.append(worker)
                worker.start()
            courses = []
            for folder in sorted(folders, key=lambda f: f.name.lower()):
                snapshot, problem = self._others.get(_folder_key(folder), (None, None))
                courses.append(
                    OtherCourse(
                        folder,
                        folder.name or str(folder),
                        self.is_demo(folder),
                        snapshot,
                        problem,
                    )
                )
            return courses

    def _check_others(self, folders):
        for folder in folders:
            try:
                result = (self._watches.get(folder).current()[0], None)
            except CourseError as error:
                result = (None, str(error))
            except Exception as error:  # noqa: BLE001 (a failed background run is reported, never raised)
                _log.exception("checking %s failed", folder)
                result = (None, f"Could not check it: {error}")
            with self._lock:
                key = _folder_key(folder)
                before = self._others.get(key)
                if (
                    before is None
                    or before[0] is not result[0]
                    or before[1] != result[1]
                ):
                    self._others[key] = result
                    self._others_version += 1

    def other_courses_version(self):
        """
        Returns:
            int: A number that changes whenever an other course's findings
                (or problem) may have.
        """
        with self._lock:
            return self._others_version

    def other_courses_busy(self):
        """
        Returns:
            bool: Whether the other courses are being checked now.
        """
        with self._lock:
            return self._others_worker is not None and self._others_worker.is_alive()

    def save_preferences(self, editor, theme):
        """
        Save the editor that opens files and the theme now, keeping every
        other setting. Settings exist once a course is saved: before that,
        nothing is saved (the choices go with the first course).

        Args:
            editor (str): The editor's id (one of `editors`).
            theme (str): The theme (see core.config.Config.theme).

        Returns:
            bool: Whether they were saved.
        """
        with self._lock:
            if self.config is None:
                return False
            self.config = replace(self.config, editor=editor, theme=theme)
            save_config(self.config_path, self.config)
        _log.info(
            "editor %s and theme %s saved", editor, theme, extra=activity(SETTINGS)
        )
        return True

    def remove_course(self, course_dir):
        """
        Take a course off the saved course list (core.config.without_course);
        its folder and records are left as they are.

        Args:
            course_dir (Path): The course folder.

        Returns:
            str | None: Why it was not taken off (it is the open course), or
                None.
        """
        with self._lock:
            if self.config is None:
                return None
            if _same(course_dir, self.config.course_dir):
                return "The open course stays on the list: open another one first."
            self.config = without_course(self.config, course_dir)
            save_config(self.config_path, self.config)
        _log.info("course taken off the list: %s", course_dir, extra=activity(SETTINGS))
        return None

    def choose(self, choice):
        """
        Save the setup page's settings with a course folder and open it. A
        folder of courses (core.course.courses_in) adds each of its courses
        to the course list, right after the first, which is opened.

        Args:
            choice (Choice): The settings.

        Returns:
            str | None: Why the folder cannot be used (nothing is saved then),
                or None when it was saved and opened.
        """
        if choice.course_dir is None:
            return EMPTY_PATH
        course_dir = _clean(choice.course_dir)
        shelf, others = course_dir, []
        found = courses_in(course_dir)
        if found:  # a folder of courses: open the first, list the others
            course_dir, others = found[0], found[1:]
        problem = course_problem(course_dir)
        if problem:
            return problem
        with self._lock:
            base = self.config or Config(course_dir=course_dir, recent=())
            chosen = replace(
                base,
                editor=choice.editor,
                theme=choice.theme,
                ai_provider=choice.ai_provider,
                ai_model=choice.ai_model,
                ai_url=choice.ai_url,
            )
            self.config = _listing(with_course(chosen, course_dir), others)
            save_config(self.config_path, self.config)
            if found:
                _log.info(
                    "%d courses found in %s and added",
                    len(found),
                    shelf,
                    extra=activity(SETTINGS),
                )
            _log.info(
                "settings saved: course %s, editor %s, theme %s, AI %s / %s%s",
                course_dir,
                choice.editor,
                choice.theme,
                choice.ai_provider,
                choice.ai_model,
                f" at {choice.ai_url}" if choice.ai_url else "",
                extra=activity(SETTINGS),
            )
            if self.session is None or not _same(self.session.course_dir, course_dir):
                self._open(course_dir)
        return None

    def browse(self, start):
        """
        Ask for a course folder with the folder picker.

        Args:
            start (Path | None): The folder to start in (the one typed, if any).

        Returns:
            tuple[Path | None, str | None]: The chosen folder (None when
                cancelled or failed) and, when no picker could be shown, why.
        """
        try:
            if self._choose_folder is None:
                raise OSError("there is no folder picker here")
            chosen = self._choose_folder(None if start is None else _clean(start))
        except OSError as error:
            _log.warning("folder picker failed: %s", error)
            return (
                None,
                f"Could not open a folder picker ({error}). Type the path instead.",
            )
        return chosen, None

    def _open(self, course_dir):
        self.session = CourseSession(
            course_dir,
            self._check,
            fix_log_path=self._beside(FIX_LOG_FILE),
            ignore_path=self._beside(IGNORE_FILE),
            path_ignore_path=self._beside(PATH_IGNORE_FILE),
            verdict_path=self._beside(VERDICT_FILE),
            send_chat=self.send_chat,
        )
        self.session.start_check()

    # The demo

    def is_demo(self, course_dir):
        """
        Whether a folder is the demo course's.

        Args:
            course_dir (Path | None): A folder.

        Returns:
            bool: The answer.
        """
        return course_dir is not None and _same(course_dir, self.demo.folder)

    def demo_ready(self):
        """
        Whether the demo was downloaded before.

        Returns:
            bool: The answer.
        """
        return self.demo.ready()

    def try_demo(self, choice, refresh=False):
        """
        Open the demo with the setup page's other settings, downloading it
        first (in the background) when there is no copy, or when refresh is
        asked; demo_status() tells how it goes.

        Args:
            choice (Choice): The page's settings (its course_dir is ignored).
            refresh (bool): Download a clean copy even when there is one.
        """
        if self.demo.ready() and not refresh:
            self._enter_demo(choice, self.demo.folder)
            return
        with self._lock:
            if self._demo_status.busy:
                return
            self._demo_status = DemoStatus("Downloading the CS 212 course…", busy=True)
        thread = threading.Thread(
            target=self._download_demo, args=(choice,), daemon=True
        )
        with self._lock:
            self._threads.append(thread)
        thread.start()

    def _download_demo(self, choice):
        def progress(done, total):
            size = f"{done / 1e6:.1f} MB" + (
                f" of {total / 1e6:.1f} MB" if total else ""
            )
            with self._lock:
                self._demo_status = DemoStatus(
                    f"Downloading the CS 212 course… {size}", busy=True
                )

        try:
            folder = self.demo.download(progress)
        except DemoError as error:
            _log.warning("demo download failed: %s", error)
            with self._lock:
                self._demo_status = DemoStatus(str(error), problem=True)
            return
        self._enter_demo(choice, folder)

    def _enter_demo(self, choice, folder):
        problem = self.choose(replace(choice, course_dir=folder))
        with self._lock:
            self._demo_status = (
                DemoStatus(problem, problem=True) if problem else DemoStatus()
            )

    def demo_status(self):
        """
        How getting the demo is going.

        Returns:
            DemoStatus: The latest news.
        """
        with self._lock:
            return self._demo_status

    # Resetting

    def reset(self):
        """Forget everything saved but the activity log (see the class docs)
        and close the course."""
        _log.info(
            "RESET SETTINGS: settings, fix log, ignores, link cache, verdicts, keys",
            extra=activity(SETTINGS),
        )
        with self._lock:
            if self.session is not None:
                self.session.stop()
            for name in (
                self.config_path.name,
                FIX_LOG_FILE,
                IGNORE_FILE,
                PATH_IGNORE_FILE,
                LINK_CACHE_FILE,
                VERDICT_FILE,
            ):
                self._beside(name).unlink(missing_ok=True)
            for provider_id in PROVIDERS:
                self.keys.delete(provider_id)
            self.demo.forget()
            self.config = None
            self.session = None
            self._demo_status = DemoStatus()

    # Settings saved from the findings list

    def save_severities(self, severities):
        """
        Remember which severities the findings list shows (when a course is
        saved).

        Args:
            severities (Iterable[Severity]): The severities.
        """
        with self._lock:
            severities = frozenset(severities)
            if self.config is None or severities == self.config.shown_severities:
                return
            self.config = replace(self.config, shown_severities=severities)
            save_config(self.config_path, self.config)

    def save_hidden_checks(self, check_ids):
        """
        Remember which checks' findings the views leave out (when a course
        is saved).

        Args:
            check_ids (Iterable[str]): The hidden checks, by id.
        """
        with self._lock:
            hidden = frozenset(check_ids)
            if self.config is None or hidden == self.config.hidden_checks:
                return
            self.config = replace(self.config, hidden_checks=hidden)
            save_config(self.config_path, self.config)

    # The AI model

    def ai_connection(self):
        """
        The saved AI model, ready to ask.

        Returns:
            Connection: As core.ai.connect makes it, with the key found as
                core.ai.find_key finds it (a saved key wins).

        Raises:
            AiError: The settings cannot be used; the message says why and
                where to change them.
        """
        settings = self.config or _DEFAULTS
        provider = PROVIDERS.get(settings.ai_provider)
        key = None
        if provider is not None:
            key = find_key(
                provider, self.keys.get(provider.id), self.environ, self._env_file
            )
        try:
            return connect(
                settings.ai_provider, settings.ai_model, key, settings.ai_url
            )
        except AiError as error:
            raise AiError(f"{error} (Setup: the AI MODEL tab)") from error

    def key_status(self, provider_id):
        """
        Which API key a provider would use (session.ai.key_status).

        Args:
            provider_id (str): The provider (core.ai.PROVIDERS).

        Returns:
            KeyStatus: The key in use, or that none is set or needed.
        """
        provider = PROVIDERS[provider_id]
        return key_status(
            provider, self.keys.get(provider.id), self.environ, self._env_file
        )

    def save_key(self, provider_id, key):
        """
        Save an API key for a provider (spaces around it dropped).

        Args:
            provider_id (str): The provider.
            key (str): The key.

        Returns:
            str | None: Why it could not be saved, or None.
        """
        key = key.strip()
        if not key:
            return "Type or paste the key first."
        try:
            self.keys.set(provider_id, key)
        except OSError as error:
            _log.warning("the %s key could not be saved: %s", provider_id, error)
            return str(error)
        _log.info(
            "a %s key was saved (in the system keyring)",
            provider_id,
            extra=activity(KEY),
        )
        return None

    def forget_key(self, provider_id):
        """
        Forget the API key saved for a provider.

        Args:
            provider_id (str): The provider.
        """
        _log.info("the saved %s key was forgotten", provider_id, extra=activity(KEY))
        self.keys.delete(provider_id)

    def list_models(self, provider_id, url):
        """
        The models a provider offers, asked with its key (when it has one).

        Args:
            provider_id (str): The provider.
            url (str): The custom provider's address.

        Returns:
            tuple[list[ModelInfo], str | None]: The models, and why they could
                not be listed (then the list is empty).
        """
        try:
            connection = listing(provider_id, self._key_for(provider_id), url)
            return list(self._fetch_models(connection)), None
        except AiError as error:
            return [], str(error)

    def test_chat(self, provider_id, model, url, message):
        """
        Send a message to a provider and model (as chosen on the setup page,
        saved or not) in the test chat (`chat`).

        Args:
            provider_id (str): The provider.
            model (str): The model.
            url (str): The custom provider's address.
            message (str): The message.

        Returns:
            ChatLine: The answer, or why there is none.
        """
        try:
            connection = connect(provider_id, model, self._key_for(provider_id), url)
        except AiError as error:
            line = ChatLine(FAILED, str(error))
            self.chat.lines.append(line)
            return line
        return self.chat.send(connection, message)

    def _key_for(self, provider_id):
        provider = PROVIDERS.get(provider_id)
        if provider is None:
            return None
        return find_key(
            provider, self.keys.get(provider.id), self.environ, self._env_file
        )

    # Opening things

    def open_finding(self, finding):
        """
        Open what a finding is about: a folder in the file browser, a file in
        the chosen editor at the finding's line (line 1 for a whole file).

        Args:
            finding (Finding): A finding of the open course.

        Returns:
            Notice: What happened; ERROR when it could not be opened, INFO
                with the line to look at when the editor opens files at the
                top.
        """
        if (self.session.course_dir / finding.path).is_dir():
            return self._show(finding.path)
        return self.open_file(finding.path, finding.line or 1)

    def open_path(self, path):
        """
        Open a file of the open course in the chosen editor at its top, or
        show one of its folders in the file browser.

        Args:
            path (str): The file or folder, relative to the course folder (not
                the course folder itself).

        Returns:
            Notice: What happened, as for open_finding; ERROR for a path that
                is not in the course.
        """
        root = self.session.course_dir.resolve()
        target = (root / path).resolve()
        if target == root or not target.is_relative_to(root) or not target.exists():
            return Notice(f"{path or 'That'} is not in the course.", ERROR)
        if target.is_dir():
            return self._show(path)
        return self.open_file(path, 1)

    def _show(self, path):
        try:
            self._show_folder(self.session.course_dir / path)
        except OSError as error:
            return Notice(f"Could not show the folder: {error}", ERROR)
        return Notice(f"Showing {path}.")

    def open_file(self, path, line):
        """
        Open a file of the open course in the chosen editor at a line.

        Args:
            path (str): The file, relative to the course folder.
            line (int): The line.

        Returns:
            Notice: What happened, as for open_finding.
        """
        editor_id = (self.config or _DEFAULTS).editor
        editor = self.editors.get(editor_id)
        if editor is None or not editor.available:
            return Notice(f"The chosen editor ({editor_id}) was not found.", ERROR)
        try:
            editor.open(self.session.course_dir / path, line)
        except OSError as error:
            return Notice(f"Could not open the editor: {error}", ERROR)
        _log.info(
            "opened %s line %d in %s", path, line, editor.name, extra=activity(OPEN)
        )
        if not editor.opens_at_line and line > 1:
            return Notice(f"{editor.name} opens files at the top: look at line {line}.")
        return Notice(f"Opened {path} in {editor.name}.", INFO)

    # The activity log

    @property
    def log_path(self):
        """The activity log (core.log.LOG_FILE beside the settings)."""
        return self._beside(LOG_FILE)

    def log_size(self):
        """
        The activity log's size, its moved-aside copies included.

        Returns:
            int: Bytes.
        """
        return sum(path.stat().st_size for path in log_files(self.log_path))

    def delete_log(self):
        """
        Delete the activity log and its moved-aside copies.

        Returns:
            int: How many files were deleted.
        """
        deleted = delete_log(self.log_path)
        _log.info("activity log deleted (%d files)", deleted, extra=activity(SETTINGS))
        return deleted

    def wait(self, timeout=None):
        """
        Wait for background work (a demo download, the session's checks) to
        end.

        Args:
            timeout (float | None): Seconds to wait at most.

        Returns:
            bool: True when no background work is left.
        """
        deadline = None if timeout is None else time.monotonic() + timeout

        def left():
            return None if deadline is None else max(0.0, deadline - time.monotonic())

        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(left())
        with self._lock:
            self._threads = [thread for thread in self._threads if thread.is_alive()]
            if self._threads:
                return False
            session = self.session
        return session is None or session.wait(left())


def _clean(course_dir):
    # Explorer's "Copy as path" adds quotes; "~" is common on a Mac.
    return Path(str(course_dir).strip().strip('"')).expanduser()


def _same(first, second):
    return Path(first).resolve() == Path(second).resolve()


def _folder_key(folder):
    """A folder's name for a dictionary: the same folder spelled differently
    gives the same key."""
    return os.path.normcase(str(Path(folder).resolve()))


def _listing(config, folders):
    """The settings with folders added to the course list right after the
    open course, each folder once."""
    listed = list(config.recent)
    added = [f for f in folders if not any(_same(f, p) for p in listed)]
    return replace(config, recent=(listed[0], *added, *listed[1:]))
