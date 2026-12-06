"""
The ignore list: findings the user chose to ignore, remembered per course
folder in a small JSON file.

An ignore is matched by the finding's check, file and message, and by the
text of its line rather than the line's number, so it survives lines being
added or removed above the finding. An ignore without a line's text covers
every finding alike in the file.

A path ignore is a file or folder of the course that is not checked at all
(someone else's library kept in the course, say), remembered the same way in
a file of its own.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from birdwatcher.core.course_store import read_entries, write_entries

IGNORE_FILE = "ignored.json"
PATH_IGNORE_FILE = "ignored-paths.json"  # files and folders not checked at all


@dataclass(frozen=True)
class Ignore:
    """
    One ignored finding.

    Attributes:
        check (str): The finding's check id.
        path (str): The finding's path.
        message (str): The finding's message.
        reason (str): Why it is ignored, as the user wrote it; "" for none.
        ignored_at (datetime): When it was ignored, timezone-aware.
        line_text (str | None): The text of the finding's line, when only the
            finding on a line with that text is ignored (it still is when the
            line moves); None ignores every finding alike in the file.
    """

    check: str
    path: str
    message: str
    reason: str
    ignored_at: datetime
    line_text: str | None = None

    def matches(self, finding):
        """
        Whether this ignore is about a finding like this one: the same check,
        path and message (the line and severity do not matter). An ignore of
        one line covers it only on that line too (see ignore_for).

        Args:
            finding (Finding): Any finding.

        Returns:
            bool: The answer.
        """
        return (self.check, self.path, self.message) == (
            finding.check,
            finding.path,
            finding.message,
        )


def ignore_for(ignores, finding, line_text):
    """
    The ignore that covers a finding, if any: one about findings like it
    (Ignore.matches) that names no line, or names the finding's line.

    Args:
        ignores (Iterable[Ignore]): The ignores.
        finding (Finding): The finding.
        line_text (Callable[[], str | None]): The finding's line as it is
            now; asked only when an ignore names a line.

    Returns:
        Ignore | None: The first that covers it.
    """
    line = None
    asked = False
    for ignore in ignores:
        if not ignore.matches(finding):
            continue
        if ignore.line_text is None:
            return ignore
        if not asked:
            line, asked = line_text(), True
        if ignore.line_text == line:
            return ignore
    return None


def line_of(course_dir, finding, cache):
    """
    The text of a finding's line, as the file has it now.

    Args:
        course_dir (Path): The course folder.
        finding (Finding): The finding.
        cache (dict): Lines read so far, by path; filled as files are read.

    Returns:
        str | None: The line without its line ending, or None for a finding
            about a whole file, a line past the end, or a file that is gone.
    """
    if finding.line is None:
        return None
    if finding.path not in cache:
        try:
            text = (Path(course_dir) / finding.path).read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            text = None
        cache[finding.path] = None if text is None else text.splitlines()
    lines = cache[finding.path]
    if lines is None or not 1 <= finding.line <= len(lines):
        return None
    return lines[finding.line - 1]


def ignore_finding(finding, reason, ignored_at, line_text=None):
    """
    Make the ignore for a finding.

    Args:
        finding (Finding): The finding to ignore.
        reason (str): Why; leading and trailing spaces are dropped.
        ignored_at (datetime): When, timezone-aware.
        line_text (str | None): Its line's text, to ignore only the finding
            on that line; None for every finding alike in the file.

    Returns:
        Ignore: An ignore that matches the finding.
    """
    return Ignore(
        finding.check,
        finding.path,
        finding.message,
        reason.strip(),
        ignored_at,
        line_text,
    )


def load_ignores(path, course_dir):
    """
    Read the ignores remembered for one course folder.

    Args:
        path (Path): The ignore file.
        course_dir (Path): The course folder (spelled any way, as for
            course_store.read_entries).

    Returns:
        list[Ignore]: In the order they were saved; entries that cannot be
            read are left out. Empty when there are none.
    """
    ignores = []
    for entry in read_entries(path, course_dir):
        try:
            ignored_at = datetime.fromisoformat(entry["ignored_at"])
            if ignored_at.tzinfo is None:
                continue
            ignores.append(
                Ignore(
                    check=entry["check"],
                    path=entry["path"],
                    message=entry["message"],
                    reason=entry["reason"],
                    ignored_at=ignored_at,
                    line_text=entry.get("line_text"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return ignores


def save_ignores(path, course_dir, ignores):
    """
    Remember the ignores for one course folder, replacing what was remembered
    for it before; other folders' ignores are kept.

    Args:
        path (Path): The ignore file.
        course_dir (Path): The course folder.
        ignores (Sequence[Ignore]): Everything to remember; empty forgets
            the folder.
    """
    entries = [
        {
            "check": ignore.check,
            "path": ignore.path,
            "message": ignore.message,
            "reason": ignore.reason,
            "ignored_at": ignore.ignored_at.isoformat(),
            **({} if ignore.line_text is None else {"line_text": ignore.line_text}),
        }
        for ignore in ignores
    ]
    write_entries(path, course_dir, entries)


@dataclass(frozen=True)
class PathIgnore:
    """
    A file or folder of the course that is not checked at all: someone
    else's code kept in the course (a library, a generated page), say.

    Attributes:
        path (str): The file or folder, relative to the course folder, with
            forward slashes.
        reason (str): Why it is ignored, as the user wrote it; "" for none.
        ignored_at (datetime): When it was ignored, timezone-aware.
    """

    path: str
    reason: str
    ignored_at: datetime

    def covers(self, path):
        """
        Whether this ignore covers a path: the path itself, or anything in it
        when it is a folder.

        Args:
            path (str): A path relative to the course folder, with forward
                slashes.

        Returns:
            bool: The answer ("docs/lib" covers "docs/lib/a.js", not
                "docs/library.md").
        """
        return path == self.path or path.startswith(f"{self.path}/")


def ignore_path(path, reason, ignored_at):
    """
    Make the ignore for a file or folder.

    Args:
        path (str): The path relative to the course folder; backslashes and
            surrounding slashes are tidied away.
        reason (str): Why; leading and trailing spaces are dropped.
        ignored_at (datetime): When, timezone-aware.

    Returns:
        PathIgnore: The ignore.
    """
    return PathIgnore(path.replace("\\", "/").strip("/"), reason.strip(), ignored_at)


def covering(path, ignores):
    """
    The path ignore that covers a path, if any.

    Args:
        path (str): A path relative to the course folder, with forward slashes.
        ignores (Iterable[PathIgnore]): The path ignores.

    Returns:
        PathIgnore | None: The first that covers it.
    """
    return next((ignore for ignore in ignores if ignore.covers(path)), None)


def load_path_ignores(path, course_dir):
    """
    Read the path ignores remembered for one course folder.

    Args:
        path (Path): The path ignore file (PATH_IGNORE_FILE beside the
            settings).
        course_dir (Path): The course folder (as for course_store.read_entries).

    Returns:
        list[PathIgnore]: In the order they were saved; entries that cannot
            be read are left out.
    """
    ignores = []
    for entry in read_entries(path, course_dir):
        try:
            ignored_at = datetime.fromisoformat(entry["ignored_at"])
            if ignored_at.tzinfo is None or not isinstance(entry["path"], str):
                continue
            ignores.append(PathIgnore(entry["path"], entry["reason"], ignored_at))
        except (KeyError, TypeError, ValueError):
            continue
    return ignores


def save_path_ignores(path, course_dir, ignores):
    """
    Remember the path ignores for one course folder, replacing what was
    remembered for it before; other folders' are kept.

    Args:
        path (Path): The path ignore file.
        course_dir (Path): The course folder.
        ignores (Sequence[PathIgnore]): Everything to remember; empty forgets
            the folder.
    """
    entries = [
        {
            "path": ignore.path,
            "reason": ignore.reason,
            "ignored_at": ignore.ignored_at.isoformat(),
        }
        for ignore in ignores
    ]
    write_entries(path, course_dir, entries)
