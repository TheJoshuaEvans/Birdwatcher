"""
Watching a course, read-only: its findings as the files are now, for a
client that edits the files itself (the MCP server, ui/mcp). Nothing here
changes a course or Birdwatcher's own records: ignores and AI verdicts made
in the web app are read, never written.

A finding is known by a key that leaves out its line (its check, file,
message, and which of its kind in the file it is), so an edit higher up a
page keeps the keys a client holds.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import hashlib
import logging
import os
import threading
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.checks.spelling_triage import (
    VERDICT_FILE,
    Verdict,
    ai_fix,
    load_verdicts,
    verdict_for,
)
from birdwatcher.core.activity import CHECK, activity
from birdwatcher.core.config import load_config
from birdwatcher.core.course import (
    check_course,
    course_fingerprint,
    course_problem,
    github_repo,
    published_page_url,
    published_site_url,
)
from birdwatcher.core.findings import Finding, Severity
from birdwatcher.core.fixes import FixError, edit_strings
from birdwatcher.core.ignores import (
    IGNORE_FILE,
    PATH_IGNORE_FILE,
    Ignore,
    covering,
    ignore_for,
    line_of,
    load_ignores,
    load_path_ignores,
)
from birdwatcher.core.web import LINK_CACHE_FILE, MAX_AGE, look_up_links
from birdwatcher.session.rows import Row
from birdwatcher.session.view import problem_span

_log = logging.getLogger(__name__)

CHECK_SOURCE, AI_SOURCE = "check", "ai-verdict"  # where a finding's fix comes from
KEY_DIGITS = 12  # hex digits in a finding's key
_SEVERITY_RANK = {severity: rank for rank, severity in enumerate(Severity)}


class CourseError(Exception):
    """A course folder that cannot be watched; the message says why and what
    to do."""


@dataclass(frozen=True)
class WatchedFinding:
    """
    A finding as a watcher sees it.

    Attributes:
        key (str): Its key (see stable_keys).
        finding (Finding): The finding; its fix is the one an AI verdict
            decided, when there is a verdict (see fix_source).
        fix_source (str | None): CHECK_SOURCE, AI_SOURCE, or None (no fix).
        verdict (Verdict | None): The AI's verdict on its word, when asked.
        ignore (Ignore | None): The ignore that covers it, for an ignored one.
    """

    key: str
    finding: Finding
    fix_source: str | None = None
    verdict: Verdict | None = None
    ignore: Ignore | None = None


@dataclass(frozen=True)
class Changes:
    """
    What a re-check changed in the open findings.

    Attributes:
        resolved (tuple[WatchedFinding, ...]): Open before, gone now.
        new (tuple[WatchedFinding, ...]): Open now, not before.
    """

    resolved: tuple
    new: tuple


@dataclass(frozen=True)
class Snapshot:
    """
    A course's findings as of its latest check.

    Attributes:
        course_dir (Path): The course folder.
        site_url (str | None): Its published site's address, when known.
        checked_at (datetime): When the files were last checked (UTC).
        network_checked_at (datetime | None): When the checks that use the
            network last ran; None when they have not.
        stale_network (bool): The network checks' results are older than the
            files (or missing).
        findings (tuple[WatchedFinding, ...]): Open and ignored findings, in
            file and line order (fixes recorded in the web app are left out).
        failed (tuple[tuple[str, str], ...]): (check id, error) for each check
            that failed.
        titles (dict[str, str]): Each check's title, by id.
        path_ignores (tuple[PathIgnore, ...]): The files and folders not
            checked (core.ignores.PathIgnore); nothing in them is a finding.
    """

    course_dir: Path
    site_url: str | None
    checked_at: datetime
    network_checked_at: datetime | None
    stale_network: bool
    findings: tuple
    failed: tuple
    titles: dict
    path_ignores: tuple = ()

    def rows(self):
        """
        The findings as session.rows.Row (open and ignored), for
        session.view.overview.

        Returns:
            list[Row]: The rows.
        """
        return [Row(item.finding, ignore=item.ignore) for item in self.findings]

    def check_titles(self):
        """
        Returns:
            dict[str, str]: Each check's title, by id.
        """
        return self.titles

    def find(self, key):
        """
        Args:
            key (str): A finding's key.

        Returns:
            WatchedFinding | None: The finding with that key, if any.
        """
        return next((item for item in self.findings if item.key == key), None)


@dataclass(frozen=True)
class FindingDetail:
    """
    Everything about one finding, for a client about to edit its file.

    Attributes:
        watched (WatchedFinding): The finding.
        file (Path): Its file (absolute), or its folder.
        line_text (str | None): Its line, without the line ending; None for a
            finding about a whole file or folder.
        context (tuple[tuple[int, str], ...]): (number, text) for its line and
            the lines around it.
        span (tuple[int, int] | None): Where the problem is in line_text
            (session.view.problem_span).
        edits (tuple[TextEdit, ...] | None): Its fix as exact-search
            replacements (core.fixes.edit_strings); None without a fix, or
            when the file no longer fits it.
        page_url (str | None): Where its page is published.
    """

    watched: WatchedFinding
    file: Path
    line_text: str | None
    context: tuple
    span: tuple | None
    edits: tuple | None
    page_url: str | None


def stable_keys(findings):
    """
    Keys for findings that stay the same when lines move: the first 12 hex
    digits of a hash of each finding's check, path, message and how many
    findings with the same three come before it in its file.

    Args:
        findings (Iterable[Finding]): Findings in file and line order.

    Returns:
        list[str]: One key per finding, in the same order.
    """
    seen = Counter()
    keys = []
    for finding in findings:
        identity = (finding.check, finding.path, finding.message)
        text = "\0".join([*identity, str(seen[identity])])
        seen[identity] += 1
        keys.append(hashlib.sha256(text.encode("utf-8")).hexdigest()[:KEY_DIGITS])
    return keys


class CourseWatch:
    """
    One course, kept checked as its files change. Safe to use from several
    threads at once: they share one check.

    Args:
        course_dir (Path): The course folder.
        checks (Sequence[Check]): The checks to run.
        link_look_up (Callable[[bool], Callable]): Given whether to ask every
            web site afresh, the look_up_links function the network checks
            use (as core.web.look_up_links with the day's cache).
        ignore_path (Path): The web app's ignores (read, never written).
        path_ignore_path (Path | None): The files and folders the web app
            leaves unchecked (read, never written); None for none.
        verdict_path (Path): The AI's saved verdicts (read, never written).
        fingerprint (Callable[[Path], object]): Tells whether the files
            changed (core.course.course_fingerprint).
    """

    def __init__(
        self,
        course_dir,
        checks,
        *,
        link_look_up,
        ignore_path,
        verdict_path,
        path_ignore_path=None,
        fingerprint=course_fingerprint,
    ):
        self.course_dir = Path(course_dir)
        self._checks = tuple(checks)
        self._link_look_up = link_look_up
        self._ignore_path = Path(ignore_path)
        self._path_ignore_path = (
            None if path_ignore_path is None else Path(path_ignore_path)
        )
        self._verdict_path = Path(verdict_path)
        self._fingerprint = fingerprint
        self._lock = threading.Lock()
        self._results = {}  # check id: its latest CheckResult
        self._checked = None  # (fingerprint, time, skipped) of the latest offline run
        self._network = None  # (fingerprint, time) of the latest network run
        self._stamps = None  # the ignore and verdict files' times
        self._snapshot = None

    def current(self, *, recheck=False, network=False, fresh_links=False, only=None):
        """
        The course's findings as its files are now. The checks that need no
        network run again when the files changed since they last ran (or
        never ran), or when `recheck` is given; the network checks run only
        when `network` is given, and otherwise keep their latest results.
        Ignores and verdicts are read again when their files changed; the
        files and folders not to check are read every time, and a change to
        them checks again (a path no longer ignored has never been read).

        Args:
            recheck (bool): Run the checks again even if nothing changed.
            network (bool): Run the network checks too.
            fresh_links (bool): Ask every web site afresh (with `network`).
            only (Collection[str] | None): Run only these checks (by id);
                the others keep their latest results.

        Returns:
            tuple[Snapshot, Changes | None]: The findings, and what this call's
                check changed in the open ones (None when nothing ran, or on
                the first check).
        """
        with self._lock:
            # Taken before checking, so an edit made meanwhile shows next time.
            fingerprint = self._fingerprint(self.course_dir)
            path_ignores = self._path_ignores()
            skipped = tuple(ignore.path for ignore in path_ignores)
            offline = [check for check in self._checks if not check.network]
            stale = (
                self._checked is None
                or self._checked[0] != fingerprint
                or self._checked[2] != skipped
            )
            to_run = list(offline) if recheck or stale else []
            if network:
                to_run += [check for check in self._checks if check.network]
            if only is not None:
                to_run = [check for check in to_run if check.id in only]
            previous = self._snapshot
            if to_run:
                self._run(to_run, fingerprint, offline, fresh_links, skipped)
            stamps = (_stamp(self._ignore_path), _stamp(self._verdict_path))
            if to_run or stamps != self._stamps or self._snapshot is None:
                self._snapshot = self._build(path_ignores)
                self._stamps = stamps
            if not to_run or previous is None:
                return self._snapshot, None
            return self._snapshot, _changes(previous, self._snapshot)

    def _path_ignores(self):
        if self._path_ignore_path is None:
            return ()
        return tuple(load_path_ignores(self._path_ignore_path, self.course_dir))

    def _run(self, checks, fingerprint, offline, fresh_links, skipped):
        uses_network = any(check.network for check in checks)
        look_up = self._link_look_up(fresh_links) if uses_network else None
        _log.info(
            "checking %s (read-only%s)",
            self.course_dir,
            "" if uses_network else ", without the network",
            extra=activity(CHECK),
        )
        run = check_course(
            self.course_dir, checks, look_up_links=look_up, skipped=skipped
        )
        count = len(run.findings)
        _log.info(
            "checked %s: %d %s",
            self.course_dir,
            count,
            "finding" if count == 1 else "findings",
            extra=activity(CHECK),
        )
        for result in run.results:
            self._results[result.check.id] = result
        ran = {check.id for check in checks}
        if all(check.id in ran for check in offline):
            self._checked = (fingerprint, run.started_at, skipped)
        if uses_network:
            self._network = (fingerprint, run.started_at)

    def _build(self, path_ignores):
        ignores = load_ignores(self._ignore_path, self.course_dir)
        verdicts = load_verdicts(self._verdict_path, self.course_dir)
        found = sorted(
            (
                finding
                for result in self._results.values()
                for finding in result.findings
                # The network checks' results may predate an ignore.
                if covering(finding.path, path_ignores) is None
            ),
            key=lambda f: (f.path, -1 if f.line is None else f.line, f.check),
        )
        items = []
        lines = {}  # each file read once, for ignores of one line
        for key, finding in zip(stable_keys(found), found, strict=True):
            ignore = ignore_for(
                ignores,
                finding,
                lambda finding=finding: line_of(self.course_dir, finding, lines),
            )
            verdict = (
                verdict_for(self.course_dir, finding, verdicts) if verdicts else None
            )
            if verdict is not None:
                # As the web app shows it: the verdict's fix replaces the check's.
                finding = replace(
                    finding, fix=ai_fix(self.course_dir, finding, verdict)
                )
                source = AI_SOURCE if finding.fix else None
            else:
                source = CHECK_SOURCE if finding.fix else None
            items.append(WatchedFinding(key, finding, source, verdict, ignore))
        repo = github_repo(self.course_dir)
        checked_fingerprint = self._checked[0] if self._checked else None
        return Snapshot(
            course_dir=self.course_dir,
            site_url=published_site_url(repo) if repo else None,
            checked_at=self._checked[1] if self._checked else None,
            network_checked_at=self._network[1] if self._network else None,
            stale_network=self._network is None
            or self._network[0] != checked_fingerprint,
            findings=tuple(items),
            failed=tuple(
                (result.check.id, result.error)
                for result in self._results.values()
                if result.error
            ),
            titles={check.id: check.title for check in self._checks},
            path_ignores=path_ignores,
        )


def _stamp(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _changes(before, after):
    def open_keys(snapshot):
        return {item.key: item for item in snapshot.findings if item.ignore is None}

    old, new = open_keys(before), open_keys(after)
    return Changes(
        resolved=tuple(item for key, item in old.items() if key not in new),
        new=tuple(item for key, item in new.items() if key not in old),
    )


def select(
    snapshot,
    *,
    path=None,
    check=None,
    min_severity=Severity.WARNING,
    fixable_only=False,
    include_ignored=False,
):
    """
    The findings a client asked for, in file and line order.

    Args:
        snapshot (Snapshot): The findings.
        path (str | None): Only findings in this file or folder: relative to
            the course (either slash, "./" allowed) or absolute inside it.
        check (str | None): Only this check's findings.
        min_severity (Severity): The least severe kept (INFO keeps all).
        fixable_only (bool): Only findings with a fix.
        include_ignored (bool): Keep ignored findings too.

    Returns:
        list[WatchedFinding]: The findings.

    Raises:
        CourseError: `path` is outside the course.
    """
    within = None if path is None else _course_relative(snapshot.course_dir, path)
    least = _SEVERITY_RANK[Severity(min_severity)]
    chosen = []
    for item in snapshot.findings:
        finding = item.finding
        if (
            (item.ignore is not None and not include_ignored)
            or (check is not None and finding.check != check)
            or _SEVERITY_RANK[finding.severity] > least
            or (fixable_only and finding.fix is None)
            or (
                within
                and finding.path != within
                and not finding.path.startswith(within + "/")
            )
        ):
            continue
        chosen.append(item)
    return chosen


def _course_relative(course_dir, path):
    """A path as the findings name files: relative, with "/"; "" for the
    whole course."""
    given = Path(path)
    if given.is_absolute():
        try:
            relative = given.resolve().relative_to(Path(course_dir).resolve())
        except ValueError:
            raise CourseError(f"{path} is not in the course ({course_dir}).") from None
        text = relative.as_posix()
    else:
        text = str(path).replace("\\", "/")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise CourseError(f"{path} is not in the course ({course_dir}).")
    return "/".join(parts)


def detail(snapshot, watched, context_lines=3):
    """
    Everything about one finding (see FindingDetail), read from its file now.

    Args:
        snapshot (Snapshot): The findings it is from.
        watched (WatchedFinding): The finding.
        context_lines (int): Lines shown before and after its line.

    Returns:
        FindingDetail: The details.
    """
    finding = watched.finding
    file = snapshot.course_dir / finding.path
    try:
        page_url = published_page_url(snapshot.course_dir, finding.path)
    except ValueError:  # a file outside the published site folder
        page_url = None
    if finding.line is None or not file.is_file():
        return FindingDetail(watched, file, None, (), None, None, page_url)
    # Bytes decoded as they are, so "\r\n" lines stay as the fix expects them.
    text = file.read_bytes().decode("utf-8", errors="replace")
    lines = text.split("\n")
    if text.endswith("\n"):
        lines.pop()  # the empty piece after the last line ending is no line
    if not 1 <= finding.line <= len(lines):
        return FindingDetail(watched, file, None, (), None, None, page_url)
    line_text = lines[finding.line - 1].removesuffix("\r")
    first = max(1, finding.line - context_lines)
    last = min(len(lines), finding.line + context_lines)
    context = tuple(
        (number, lines[number - 1].removesuffix("\r"))
        for number in range(first, last + 1)
    )
    edits = None
    if finding.fix is not None:
        try:
            edits = edit_strings(text, finding.fix)
        except FixError:
            edits = None
    return FindingDetail(
        watched,
        file,
        line_text,
        context,
        problem_span(line_text, finding),
        edits,
        page_url,
    )


class Watches:
    """
    The courses being watched, one CourseWatch each, and which one is meant
    when none is named: the course given at start, else the working folder
    when it is a usable course, else the course saved in the settings.

    Args:
        config_path (Path): Birdwatcher's settings; the ignores, verdicts and
            link cache beside it are used.
        course_dir (Path | None): The course given at start.
        cwd (Path | None): The working folder.
        checks (Sequence[Check] | None): The checks; None means ALL_CHECKS.
        link_look_up (Callable[[bool], Callable] | None): See CourseWatch;
            None means core.web.look_up_links with the cache beside the
            settings.
        fingerprint (Callable[[Path], object]): See CourseWatch.

    Attributes:
        checks (tuple[Check, ...]): The checks run on every course.
    """

    def __init__(
        self,
        config_path,
        course_dir=None,
        cwd=None,
        checks=None,
        link_look_up=None,
        fingerprint=course_fingerprint,
    ):
        self._config_path = Path(config_path)
        self._course_dir = None if course_dir is None else Path(course_dir)
        self._cwd = None if cwd is None else Path(cwd)
        self.checks = tuple(ALL_CHECKS if checks is None else checks)
        cache = self._config_path.with_name(LINK_CACHE_FILE)
        self._link_look_up = link_look_up or (
            lambda fresh: partial(
                look_up_links,
                cache_path=cache,
                max_age=timedelta(0) if fresh else MAX_AGE,
            )
        )
        self._fingerprint = fingerprint
        self._watches = {}
        self._lock = threading.Lock()

    def default_course(self):
        """
        Returns:
            Path | None: The course meant when none is named, if any.
        """
        if self._course_dir is not None:
            return self._course_dir
        if self._cwd is not None and course_problem(self._cwd) is None:
            return self._cwd
        config = load_config(self._config_path)
        return None if config is None else config.course_dir

    def get(self, course=None):
        """
        The watch for a course.

        Args:
            course (str | Path | None): The course folder; None means the
                default course.

        Returns:
            CourseWatch: Its watch (the same one each time).

        Raises:
            CourseError: No course was named and there is no default, or the
                folder cannot be used; the message names the saved courses.
        """
        folder = Path(course) if course else self.default_course()
        if folder is None:
            raise CourseError(
                "No course was named, and Birdwatcher has none saved: name the "
                "folder of a local clone of a course repository." + self._saved()
            )
        problem = course_problem(folder)
        if problem is not None:
            raise CourseError(f"{problem}{self._saved()}")
        name = os.path.normcase(str(folder.resolve()))
        with self._lock:
            if name not in self._watches:
                self._watches[name] = CourseWatch(
                    folder,
                    self.checks,
                    link_look_up=self._link_look_up,
                    ignore_path=self._config_path.with_name(IGNORE_FILE),
                    path_ignore_path=self._config_path.with_name(PATH_IGNORE_FILE),
                    verdict_path=self._config_path.with_name(VERDICT_FILE),
                    fingerprint=self._fingerprint,
                )
            return self._watches[name]

    def _saved(self):
        config = load_config(self._config_path)
        if config is None:
            return ""
        courses = config.recent or (config.course_dir,)
        return " Courses saved in Birdwatcher: " + ", ".join(map(str, courses)) + "."
