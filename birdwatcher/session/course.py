"""
One course's findings and everything done with them: checking (in the
background, with progress, stopping and re-checking), fixing, undoing and
clearing fixes, ignoring, adding words to the course's dictionary, and asking
the AI model about spelling errors.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from birdwatcher.checks.spelling import word_of
from birdwatcher.checks.spelling_triage import (
    ai_fix,
    asks_ai,
    estimate,
    load_verdicts,
    questions_for,
    save_verdicts,
    triage,
    verdict_key,
)
from birdwatcher.core.activity import AI, CHECK, FIX, IGNORE, UNDO, WORD, activity
from birdwatcher.core.dictionary import DictionaryError, add_words
from birdwatcher.core.fix_log import FixedFinding, load_fixed, save_fixed
from birdwatcher.core.fixes import FixError, apply_fix, undo_fix
from birdwatcher.core.ignores import (
    covering,
    ignore_finding,
    ignore_for,
    line_of,
    load_ignores,
    load_path_ignores,
    save_ignores,
    save_path_ignores,
)
from birdwatcher.core.ignores import (
    ignore_path as make_path_ignore,
)
from birdwatcher.core.run import CheckFinished, CheckProgress, CheckStarted, RunResult
from birdwatcher.session.rows import FIXED, IGNORED, OPEN, Row, row_order

_log = logging.getLogger(__name__)

INFO, WARNING, ERROR = "info", "warning", "error"  # Notice levels
GONE = "That finding is no longer in the list; it may have changed. Look again."


def _now():
    return datetime.now(UTC)


@dataclass(frozen=True)
class Notice:
    """
    A message for the user about something that happened.

    Attributes:
        text (str): What happened, as a sentence.
        level (str): INFO, WARNING or ERROR.
    """

    text: str
    level: str = INFO


@dataclass(frozen=True)
class Progress:
    """
    The latest progress report of the check that is running.

    Attributes:
        title (str): The check's title.
        done (int | None): How much of its work is done, when it reports it.
        total (int | None): How much work there is, when it reports it.
        detail (str | None): What it is working on (such as a web site).
    """

    title: str
    done: int | None = None
    total: int | None = None
    detail: str | None = None


@dataclass(frozen=True)
class AskProgress:
    """
    How asking the AI model is coming along.

    Attributes:
        model (str): The model asked.
        done (int): Requests answered so far.
        total (int): Requests in all.
        seconds (float): Time since asking started.
        stopping (bool): Whether a stop was asked (it stops after the current
            request).
    """

    model: str
    done: int
    total: int
    seconds: float
    stopping: bool = False


@dataclass(frozen=True)
class Status:
    """
    What the session is doing.

    Attributes:
        running (bool): A check run is going.
        stopping (bool): A stop was asked and the run is winding down.
        progress (Progress | None): The running check's latest progress
            report, while a check that reports progress runs.
        stopped (tuple[str, ...] | None): After a stopped run, the titles of
            the checks it did not finish (their findings are from an earlier
            run, or missing); None after a run that finished.
        error (str | None): Why the last run failed, if it did.
        checked (bool): Whether any run has finished, so findings are known.
        asking (AskProgress | None): Asking the AI model, while it lasts.
    """

    running: bool
    stopping: bool
    progress: Progress | None
    stopped: tuple | None
    error: str | None
    checked: bool
    asking: AskProgress | None


@dataclass(frozen=True)
class FixAllReport:
    """
    How fixing several findings at once went.

    Attributes:
        fixed (int): Findings fixed.
        total (int): Findings it tried to fix.
        failures (tuple[tuple[Finding, str], ...]): Each finding that could not
            be fixed, and why.
    """

    fixed: int
    total: int
    failures: tuple = ()


class CourseSession:
    """
    A course's findings, kept up to date, and what can be done with them.

    Checks run in the background: start_check returns at once, and status()
    tells how the run is going. A new run stops any run still going, and only
    the newest run's results are kept. While a run goes, the previous run's
    findings stay until their check finishes again; a stopped run keeps the findings of the checks it
    finished and of the earlier run for the rest.

    Fixes, ignores and AI verdicts are kept in files (per course folder) and
    loaded when the session starts. Fixing, undoing and adding a word check
    again; clearing, ignoring and un-ignoring do not. Every change is logged.

    Findings are named by their id (Finding.id). An operation that cannot be
    done says why in the Notice it returns (level ERROR) and changes nothing.
    Notices about background work (a failed run, the AI's answers) are kept
    until take_notices collects them.

    All methods may be called from any thread.

    Args:
        course_dir (Path): The course folder.
        check (Callable[..., RunResult]): Checks a course, as
            check(course_dir, on_event=..., should_stop=..., fresh=...);
            called on a background thread. May raise.
        fix_log_path (Path): The fix log (core.fix_log).
        ignore_path (Path): The ignore list (core.ignores).
        path_ignore_path (Path | None): The files and folders not checked
            (core.ignores.PathIgnore); None keeps them in memory only.
        verdict_path (Path | None): Where AI verdicts are kept
            (spelling_triage.save_verdicts); None keeps them in memory only.
        send_chat (Callable[[Connection, list[dict]], Reply] | None): Sends a
            conversation to a model (core.ai.chat); None means the AI cannot
            be asked.
        now (Callable[[], datetime]): The current time, for fix and ignore
            records.
        monotonic (Callable[[], float]): A clock for timing the AI's answers.
    """

    def __init__(
        self,
        course_dir,
        check,
        *,
        fix_log_path,
        ignore_path,
        path_ignore_path=None,
        verdict_path=None,
        send_chat=None,
        now=_now,
        monotonic=time.monotonic,
    ):
        self.course_dir = Path(course_dir)
        self._check = check
        self._fix_log_path = fix_log_path
        self._ignore_path = ignore_path
        self._path_ignore_path = path_ignore_path
        self._verdict_path = verdict_path
        self._send_chat = send_chat
        self._now = now
        self._monotonic = monotonic
        self._lock = threading.RLock()
        self._version = 0
        self._threads = []
        self._notices = []
        # The checks
        self._run = None  # the latest results, merged across runs
        self._stale = set()  # ids of checks whose findings are from an earlier run
        self._generation = 0  # a newer run makes older runs stop and be ignored
        self._stop_asked = threading.Event()
        self._running = False
        self._running_title = None
        self._progress = None
        self._stopped_titles = None
        self._error = None
        # What was done with the findings
        self._fixed = load_fixed(fix_log_path, self.course_dir)
        self._ignores = load_ignores(ignore_path, self.course_dir)
        # Findings fixed or undone since their check last reported: shown as
        # they are now until it reports again. finding id: (FIXED or OPEN, finding)
        self._settling = {}
        self._path_ignores = (
            []
            if path_ignore_path is None
            else load_path_ignores(path_ignore_path, self.course_dir)
        )
        self._verdicts = (
            {} if verdict_path is None else load_verdicts(verdict_path, self.course_dir)
        )
        # Finding a verdict's key reads the file, so keys (and the fixes the
        # verdicts decide) are kept until the next check.
        self._verdict_keys, self._ai_fixes = {}, {}
        self._asking = None  # {"model", "done", "total", "started"} while asking
        self._ask_stop = threading.Event()

    # Background work

    def _spawn(self, target, *args):
        thread = threading.Thread(target=target, args=args, daemon=True)
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def wait(self, timeout=None):
        """
        Wait for the background work started so far to end.

        Args:
            timeout (float | None): Seconds to wait at most; None waits as long
                as it takes.

        Returns:
            bool: True when no background work is left.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._lock:
                alive = [thread for thread in self._threads if thread.is_alive()]
                self._threads = alive
            if not alive:
                return True
            for thread in alive:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                thread.join(remaining)

    def _notify(self, text, level=INFO):
        with self._lock:
            self._notices.append(Notice(text, level))

    def version(self):
        """
        A number that changes whenever the rows, their verdicts or the run's
        state may have changed, so a page can tell when to show them again.

        Returns:
            int: The version.
        """
        with self._lock:
            return self._version

    def _changed(self):
        self._version += 1

    def take_notices(self):
        """
        The notices from background work since the last call (each is given
        once).

        Returns:
            list[Notice]: Oldest first.
        """
        with self._lock:
            notices, self._notices = self._notices, []
        return notices

    # Checking

    def start_check(self, fresh=False):
        """
        Check the course again, in the background (stopping any run going).

        Args:
            fresh (bool): Ask web sites afresh instead of using the day's
                cached answers.
        """
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._verdict_keys, self._ai_fixes = {}, {}  # files may have changed
            self._stop_asked = threading.Event()
            stop_asked = self._stop_asked
            self._running = True
            self._running_title = self._progress = None
            self._stopped_titles = self._error = None
            if self._run is not None:
                self._stale = {result.check.id for result in self._run.results}
            self._changed()
            _log.info(
                "checking %s%s",
                self.course_dir,
                " (asking web sites afresh)" if fresh else "",
                extra=activity(CHECK),
            )

        def should_stop():
            return stop_asked.is_set() or generation != self._generation

        self._spawn(self._check_in_background, generation, should_stop, fresh)

    def _check_in_background(self, generation, should_stop, fresh):
        def on_event(event):
            with self._lock:
                if generation == self._generation:
                    self._on_event(event)

        with self._lock:
            skipped = tuple(ignore.path for ignore in self._path_ignores)
        try:
            run = self._check(
                self.course_dir,
                on_event=on_event,
                should_stop=should_stop,
                fresh=fresh,
                skipped=skipped,
            )
        except Exception as error:  # noqa: BLE001 (a failed run is reported, never raised)
            with self._lock:
                if generation == self._generation:
                    self._failed(error)
        else:
            with self._lock:
                if generation == self._generation:
                    self._finish(run)

    def _on_event(self, event):
        if isinstance(event, CheckStarted):
            self._running_title = event.check.title
        elif isinstance(event, CheckProgress):
            self._progress = Progress(
                event.check.title, event.done, event.total, event.detail
            )
        elif isinstance(event, CheckFinished):
            self._running_title = None
            if self._progress and self._progress.title == event.result.check.title:
                self._progress = None
            self._merge(event.result)

    def _merge(self, result):
        """Put a check's newest result in place of its previous one."""
        self._changed()
        self._stale.discard(result.check.id)
        self._settling = {
            finding_id: entry
            for finding_id, entry in self._settling.items()
            if entry[1].check != result.check.id
        }
        if self._run is None:
            self._run = RunResult(self.course_dir, self._now(), (result,))
            return
        results = list(self._run.results)
        ids = [previous.check.id for previous in results]
        if result.check.id in ids:
            results[ids.index(result.check.id)] = result
        else:
            results.append(result)
        self._run = replace(self._run, results=tuple(results))

    def _finish(self, run):
        self._changed()
        self._running = False
        self._progress = None
        count = len(run.findings)
        _log.info(
            "checked %s: %d %s%s",
            self.course_dir,
            count,
            "finding" if count == 1 else "findings",
            " (stopped before the end)" if run.stopped else "",
            extra=activity(CHECK),
        )
        if run.stopped:
            if self._run is None:
                self._run = replace(run, results=())
            for result in run.results:
                self._merge(result)
            titles = [
                result.check.title
                for result in self._run.results
                if result.check.id in self._stale
            ]
            if self._running_title and self._running_title not in titles:
                titles.append(self._running_title)
            self._stopped_titles = tuple(titles)
        else:
            self._run = run
            self._stale = set()
        self._running_title = None

    def _failed(self, error):
        _log.error("checking %s failed", self.course_dir, exc_info=error)
        self._changed()
        self._running = False
        self._progress = self._running_title = None
        self._error = str(error)
        self._notify(f"Could not check the course: {error}", ERROR)

    def stop(self):
        """
        Stop what is going: asking the AI (after the current request), or
        else the check run (at its next progress report).

        Returns:
            bool: Whether there was something to stop.
        """
        with self._lock:
            if self._asking is not None and not self._ask_stop.is_set():
                _log.info("stop asking after the current request", extra=activity(AI))
                self._ask_stop.set()
                return True
            if self._running and not self._stop_asked.is_set():
                _log.info("stop checking", extra=activity(CHECK))
                self._stop_asked.set()
                return True
            return False

    def status(self):
        """
        What the session is doing now.

        Returns:
            Status: The run's and the AI's state.
        """
        with self._lock:
            asking = None
            if self._asking is not None:
                asking = AskProgress(
                    self._asking["model"],
                    self._asking["done"],
                    self._asking["total"],
                    self._monotonic() - self._asking["started"],
                    self._ask_stop.is_set(),
                )
            return Status(
                running=self._running,
                stopping=self._running and self._stop_asked.is_set(),
                progress=self._progress,
                stopped=self._stopped_titles,
                error=self._error,
                checked=self._run is not None,
                asking=asking,
            )

    # The findings

    def rows(self):
        """
        Every row of the findings list, unfiltered and in row_order: the open
        and ignored findings of the latest results (a spelling finding with an
        AI verdict carries the fix its verdict decides), and every fixed one,
        leaving out anything in an ignored file or folder (path_ignores).

        Returns:
            list[Row]: The rows.
        """
        with self._lock:
            found = [] if self._run is None else self._run.findings
            lines = {}  # each file read once, for ignores of one line
            found = [f for f in found if self._settling.get(f.id, ("",))[0] != FIXED]
            present = {f.id for f in found}
            found += [
                finding
                for state, finding in self._settling.values()
                if state == OPEN and finding.id not in present
            ]
            rows = [
                Row(finding, ignore=self._ignore_for(finding, lines))
                for finding in map(self._with_ai_fix, found)
            ]
            rows += [Row(entry.finding, entry) for entry in self._fixed]
            rows = [
                row
                for row in rows
                if covering(row.finding.path, self._path_ignores) is None
            ]
        return sorted(rows, key=row_order)

    def _ignore_for(self, finding, lines):
        return ignore_for(
            self._ignores, finding, lambda: line_of(self.course_dir, finding, lines)
        )

    def _row(self, finding_id, state):
        return next(
            (
                row
                for row in self.rows()
                if row.finding.id == finding_id and row.state == state
            ),
            None,
        )

    def check_titles(self):
        """
        The checks of the latest results.

        Returns:
            dict[str, str]: Check id -> title, in check order.
        """
        with self._lock:
            if self._run is None:
                return {}
            return {result.check.id: result.check.title for result in self._run.results}

    def verdict(self, finding):
        """
        The AI's verdict on a spelling finding's word in its line.

        Args:
            finding (Finding): A finding.

        Returns:
            Verdict | None: The verdict, or None when there is none.
        """
        with self._lock:
            return self._verdict_for(finding)

    def _verdict_for(self, finding):
        if not self._verdicts or word_of(finding) is None:
            return None
        if finding.id not in self._verdict_keys:
            self._verdict_keys[finding.id] = verdict_key(self.course_dir, finding)
        return self._verdicts.get(self._verdict_keys[finding.id])

    def _with_ai_fix(self, finding):
        """The finding with the fix its word's verdict decides (in place of
        the check's own), or unchanged when its word has no verdict."""
        verdict = self._verdict_for(finding)
        if verdict is None:
            return finding
        key = (finding, verdict)
        if key not in self._ai_fixes:
            self._ai_fixes[key] = ai_fix(self.course_dir, finding, verdict)
        return replace(finding, fix=self._ai_fixes[key])

    def can_ask(self, row):
        """
        Whether the AI could be asked about a row's word: an open spelling
        error, while the AI can be asked at all.

        Args:
            row (Row): A row.

        Returns:
            bool: The answer (also when it already has a verdict).
        """
        return self._send_chat is not None and row.is_open and asks_ai(row.finding)

    # Changing things

    def fix(self, finding_id):
        """
        Apply an open finding's fix to its file, record it in the fix log, and
        check again.

        Args:
            finding_id (str): The finding.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            row = self._row(finding_id, OPEN)
            if row is None:
                return Notice(GONE, ERROR)
            finding = row.finding
            if finding.fix is None:
                return Notice("That finding has no fix to apply.", ERROR)
            try:
                apply_fix(self.course_dir / finding.path, finding.fix)
            except FixError as error:
                return Notice(f"Not fixed: {error}", ERROR)
            _log.info("fixed %s", _describe_fix(finding), extra=activity(FIX))
            self._fixed.append(FixedFinding(finding, self._now()))
            self._settling[finding.id] = (FIXED, finding)
            self._save_fixed()
        self.start_check()
        return Notice(f"Fixed {finding.path}, line {finding.fix.line}.")

    def alike(self, path):
        """
        The open findings in a file that say the same thing (the same check
        and message: for spelling, the same word with the same correction),
        grouped.

        Args:
            path (str): The file, relative to the course folder.

        Returns:
            dict[str, tuple[str, ...]]: For each finding with others alike,
                the ids of all of them (itself included) in line order;
                findings alone are left out.
        """
        groups = {}
        for row in self.rows():
            finding = row.finding
            if row.is_open and finding.path == path:
                groups.setdefault((finding.check, finding.message), []).append(finding)
        alike = {}
        for group in groups.values():
            if len(group) > 1:
                ids = tuple(f.id for f in sorted(group, key=lambda f: f.line or 0))
                alike.update(dict.fromkeys(ids, ids))
        return alike

    def fix_all(self, finding_ids):
        """
        Apply the fixes of open findings, skipping any that fail, record them,
        and check once.

        Args:
            finding_ids (Sequence[str]): The findings.

        Returns:
            FixAllReport: How it went.
        """
        wanted = set(finding_ids)
        with self._lock:
            findings = [
                row.finding
                for row in self.rows()
                if row.is_open and row.finding.id in wanted and row.finding.fix
            ]
            failures = []
            for finding in findings:
                try:
                    apply_fix(self.course_dir / finding.path, finding.fix)
                except FixError as error:
                    _log.warning(
                        "fix all: not fixed %s: %s", _describe_fix(finding), error
                    )
                    failures.append((finding, str(error)))
                    continue
                _log.info(
                    "fix all: fixed %s", _describe_fix(finding), extra=activity(FIX)
                )
                self._fixed.append(FixedFinding(finding, self._now()))
                self._settling[finding.id] = (FIXED, finding)
            self._save_fixed()
            report = FixAllReport(
                len(findings) - len(failures), len(findings), tuple(failures)
            )
        self.start_check()
        return report

    def undo(self, finding_id):
        """
        Put a fixed finding's original text back, forget the fix, and check
        again.

        Args:
            finding_id (str): The fixed finding.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            entry = self._fixed_entry(finding_id)
            if entry is None:
                return Notice(GONE, ERROR)
            finding = entry.finding
            try:
                undo_fix(self.course_dir / finding.path, finding.fix)
            except FixError as error:
                return Notice(f"Not undone: {error}", ERROR)
            _log.info("undid %s", _describe_fix(finding), extra=activity(UNDO))
            self._fixed.remove(entry)
            self._settling[finding.id] = (OPEN, finding)
            self._save_fixed()
        self.start_check()
        return Notice(f"Undid the fix in {finding.path}, line {finding.fix.line}.")

    def _fixed_entry(self, finding_id):
        return next((e for e in self._fixed if e.finding.id == finding_id), None)

    def clear(self, finding_id):
        """
        Forget a fixed finding, leaving its file as it is.

        Args:
            finding_id (str): The fixed finding.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            entry = self._fixed_entry(finding_id)
            if entry is None:
                return Notice(GONE, ERROR)
            _log.info(
                "cleared the fix of %s", _describe(entry.finding), extra=activity(FIX)
            )
            self._fixed.remove(entry)
            self._save_fixed()
        return Notice("Cleared the fix from the list; the file keeps it.")

    def _save_fixed(self):
        self._changed()
        save_fixed(self._fix_log_path, self.course_dir, self._fixed)

    def ignore(self, finding_id, reason="", alike=False):
        """
        Ignore an open finding (core.ignores): only it, matched by check,
        file, message and its line's text (so it stays ignored when lines
        move), or with alike, every finding like it in the file (the same
        check and message), now and later.

        Args:
            finding_id (str): The finding.
            reason (str): Why; may be empty.
            alike (bool): Ignore every finding like it in its file too.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            row = self._row(finding_id, OPEN)
            if row is None:
                return Notice(GONE, ERROR)
            reason = reason.strip()
            _log.info(
                "ignored %s, reason: %s",
                _describe(row.finding),
                reason or "(none)",
                extra=activity(IGNORE),
            )
            finding = row.finding
            line_text = None if alike else line_of(self.course_dir, finding, {})
            if alike:  # one ignore of them all takes the place of each one's
                self._ignores = [i for i in self._ignores if not i.matches(finding)]
            self._ignores.append(
                ignore_finding(finding, reason, self._now(), line_text=line_text)
            )
            self._save_ignores()
        return Notice("Ignored. Show ignored findings to bring it back.")

    def unignore(self, finding_id):
        """
        Stop ignoring an ignored finding.

        Args:
            finding_id (str): The finding.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            row = self._row(finding_id, IGNORED)
            if row is None:
                return Notice(GONE, ERROR)
            _log.info("un-ignored %s", _describe(row.finding), extra=activity(IGNORE))
            lines = {}
            self._ignores = [
                i
                for i in self._ignores
                if ignore_for(
                    [i],
                    row.finding,
                    lambda: line_of(self.course_dir, row.finding, lines),
                )
                is None
            ]
            self._save_ignores()
        return Notice("No longer ignored.")

    def _save_ignores(self):
        self._changed()
        save_ignores(self._ignore_path, self.course_dir, self._ignores)

    # Files and folders that are not checked

    def path_ignores(self):
        """
        The files and folders of the course that are not checked.

        Returns:
            list[PathIgnore]: In the order they were ignored.
        """
        with self._lock:
            return list(self._path_ignores)

    def ignored_path(self, path):
        """
        The path ignore covering a file or folder, if any.

        Args:
            path (str): The path, relative to the course folder.

        Returns:
            PathIgnore | None: The ignore (of the path or a folder holding it).
        """
        with self._lock:
            return covering(path, self._path_ignores)

    def ignore_path(self, path, reason=""):
        """
        Stop checking a file or folder of the course (core.ignores.PathIgnore):
        its findings leave the rows at once, and the next checks leave it
        unread. Remembered with the course.

        Args:
            path (str): The file or folder, relative to the course folder.
            reason (str): Why, as the user wrote it.

        Returns:
            Notice: What happened; ERROR for a path that is not in the course
                (the course folder itself included) or is ignored already.
        """
        root = self.course_dir.resolve()
        target = (root / path).resolve()
        if target == root or not target.is_relative_to(root) or not target.exists():
            return Notice(f"{path or 'That'} is not in the course.", ERROR)
        ignore = make_path_ignore(
            target.relative_to(root).as_posix(), reason, self._now()
        )
        with self._lock:
            held = covering(ignore.path, self._path_ignores)
            if held is not None:
                return Notice(f"{held.path} is ignored already.", ERROR)
            _log.info(
                "ignoring %s, reason: %s",
                ignore.path,
                ignore.reason or "none given",
                extra=activity(IGNORE),
            )
            self._path_ignores.append(ignore)
            self._save_path_ignores()
        return Notice(f"Ignored {ignore.path}: it is no longer checked.")

    def unignore_path(self, path):
        """
        Check a file or folder again: forget its ignore, then check the course
        (its findings were never found while it was ignored).

        Args:
            path (str): The ignored path, exactly as ignored.

        Returns:
            Notice: What happened; ERROR when no ignore has that path.
        """
        with self._lock:
            if not any(ignore.path == path for ignore in self._path_ignores):
                return Notice(f"{path} is not ignored.", ERROR)
            _log.info("checking %s again", path, extra=activity(IGNORE))
            self._path_ignores = [i for i in self._path_ignores if i.path != path]
            self._save_path_ignores()
        self.start_check()
        return Notice(f"Checking {path} again.")

    def _save_path_ignores(self):
        self._changed()
        if self._path_ignore_path is not None:
            save_path_ignores(
                self._path_ignore_path, self.course_dir, self._path_ignores
            )

    def add_word(self, finding_id):
        """
        Add an open spelling finding's word to the course's dictionary
        (core.dictionary.add_words), then check again.

        Args:
            finding_id (str): The finding.

        Returns:
            Notice: What happened.
        """
        with self._lock:
            row = self._row(finding_id, OPEN)
            if row is None:
                return Notice(GONE, ERROR)
            word = word_of(row.finding)
            if word is None:
                return Notice("Only a spelling finding has a word to add.", ERROR)
            try:
                written = add_words(self.course_dir, [word])
            except DictionaryError as error:
                return Notice(f"Not added: {error}", ERROR)
            _log.info("added '%s' to %s", word, written, extra=activity(WORD))
        self.start_check()
        return Notice(f"Added '{word}' to {written.name}.")

    # Asking the AI

    def unasked(self, path):
        """
        A file's open spelling errors the AI could be asked about and has no
        verdict on yet.

        Args:
            path (str): The file, relative to the course folder.

        Returns:
            list[str]: Their finding ids, in line order; empty when the AI
                cannot be asked here.
        """
        rows = [
            row
            for row in self.rows()
            if row.finding.path == path
            and self.can_ask(row)
            and self.verdict(row.finding) is None
        ]
        rows.sort(key=lambda row: row.finding.line or 0)
        return [row.finding.id for row in rows]

    def _askable(self, finding_ids):
        wanted = set(finding_ids)
        return [
            row.finding
            for row in self.rows()
            if row.finding.id in wanted and self.can_ask(row)
        ]

    def estimate(self, finding_ids):
        """
        What asking the AI about some findings would take.

        Args:
            finding_ids (Sequence[str]): Open findings.

        Returns:
            Estimate: Questions, requests and tokens (spelling_triage.estimate).
        """
        return estimate(questions_for(self.course_dir, self._askable(finding_ids)))

    def ask_ai(self, finding_ids, connection):
        """
        Ask the AI model about open spelling findings' words, in the
        background (spelling_triage.triage). The verdicts are kept and saved;
        a notice reports them.

        Args:
            finding_ids (Sequence[str]): The findings.
            connection (Connection): The model to ask (core.ai.connect).

        Returns:
            Notice | None: That asking started, or why it cannot (ERROR); None
                when there is nothing to ask.
        """
        if self._send_chat is None:
            return Notice("The AI model cannot be asked here.", ERROR)
        with self._lock:
            if self._asking is not None:
                return Notice(
                    "The AI model is still being asked: wait for it, or stop it.",
                    ERROR,
                )
            findings = self._askable(finding_ids)
            questions = questions_for(self.course_dir, findings)
            if not questions:
                return None
            self._ask_stop = threading.Event()
            self._asking = {
                "model": connection.model,
                "done": 0,
                "total": estimate(questions).requests,
                "started": self._monotonic(),
            }
            stop = self._ask_stop
        count = "1 error" if len(findings) == 1 else f"{len(findings):,} errors"
        _log.info(
            "asking %s about %s (%d questions): %s",
            connection.model,
            count,
            len(questions),
            ", ".join(question.word for question in questions),
            extra=activity(AI),
        )
        self._spawn(self._ask_in_background, connection, questions, findings, stop)
        return Notice(f"Asking {connection.model} about {count}…")

    def _ask_in_background(self, connection, questions, findings, stop):
        def ask(messages):
            return self._send_chat(connection, messages)

        def on_request(number, total):
            with self._lock:
                if self._asking is not None:
                    self._asking["done"], self._asking["total"] = number - 1, total

        try:
            result = triage(questions, ask, on_request, stop.is_set)
        except Exception as error:  # noqa: BLE001 (a failed ask is reported, never raised)
            _log.error("asking the AI failed", exc_info=error)
            with self._lock:
                self._asking = None
            self._notify(f"Could not ask the AI: {error}", ERROR)
            return
        with self._lock:
            self._asked(findings, result)

    def _asked(self, findings, result):
        self._changed()
        self._asking = None
        for verdict in result.verdicts.values():
            _log.info(
                "verdict on '%s': %s%s (%s)",
                verdict.word,
                verdict.kind,
                f" -> '{verdict.correction}'" if verdict.correction else "",
                verdict.reason,
            )
        self._verdicts.update(result.verdicts)
        if self._verdict_path is not None and result.verdicts:
            save_verdicts(self._verdict_path, self.course_dir, self._verdicts)
        answered = sum(1 for f in findings if self._verdict_for(f) is not None)
        tokens = result.input_tokens + result.output_tokens
        used = f" ({tokens:,} tokens)" if tokens else ""
        if result.error:
            self._notify(f"{result.error}{used}", ERROR)
        else:
            report = f"AI verdicts on {answered} of {len(findings)} errors{used}."
            if result.unanswered:
                report += f" No answer about: {', '.join(result.unanswered)}."
            self._notify(report, WARNING if result.unanswered else INFO)


def _describe(finding):
    """A finding for the log: check, file, line and message."""
    line = "" if finding.line is None else f" line {finding.line}"
    return f"{finding.check} {finding.path}{line}: {finding.message}"


def _describe_fix(finding):
    """A finding's fix for the log: where, and each change."""
    changes = "; ".join(
        f"line {line}: '{before}' -> '{after}'"
        for line, before, after in [
            (finding.fix.line, finding.fix.before, finding.fix.after),
            *((e.line, e.before, e.after) for e in finding.fix.also),
        ]
    )
    return f"{finding.path} ({finding.check}) {changes}"


__all__ = ["FIXED", "IGNORED", "OPEN", "CourseSession", "Notice"]
