"""
A session's findings as the views show them: which ones the filters show, the
course's overview (Home), and where a finding's problem sits in its line.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
from dataclasses import dataclass

from birdwatcher.checks.spelling import word_of
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.findings import Severity

SECTION_LINK = re.compile(r"'(#[^']+)'")  # a section link named in a message


@dataclass(frozen=True)
class Filters:
    """
    Which findings the views show.

    Attributes:
        severities (frozenset[Severity]): The severities shown.
        show_fixed (bool): Whether fixed findings are shown.
        show_ignored (bool): Whether ignored findings are shown.
        hidden_checks (frozenset[str]): The checks (by id) whose findings are
            left out.
    """

    severities: frozenset = DEFAULT_SHOWN_SEVERITIES
    show_fixed: bool = True
    show_ignored: bool = False
    hidden_checks: frozenset = frozenset()


@dataclass(frozen=True)
class CheckSummary:
    """
    One check's open findings.

    Attributes:
        id (str): The check's id.
        title (str): Its title.
        counts (dict[Severity, int]): Open findings per severity (every
            severity, in Severity order).
        total (int): Open findings in all.
        fixable (tuple[Finding, ...]): The open ones with a fix.
    """

    id: str
    title: str
    counts: dict
    total: int
    fixable: tuple


@dataclass(frozen=True)
class PageSummary:
    """
    One file's open errors and warnings.

    Attributes:
        path (str): The file, relative to the course folder.
        errors (int): Open errors in it.
        warnings (int): Open warnings in it.
    """

    path: str
    errors: int
    warnings: int


@dataclass(frozen=True)
class Overview:
    """
    What is left to do in a course, for its home page.

    Attributes:
        counts (dict[Severity, int]): Open findings per severity.
        needs_look (int): Open errors and warnings.
        handled (int): Findings fixed or ignored.
        checks (tuple[CheckSummary, ...]): Every check with open findings:
            the ones with the most errors first, then the most findings.
        quick_wins (tuple[CheckSummary, ...]): Up to QUICK_WINS checks with at
            least QUICK_WIN_FIXES fixes ready, the most fixes first.
        pages (tuple[PageSummary, ...]): Up to TOP_PAGES files with open
            errors or warnings, the worst first (an error counts as
            ERROR_WEIGHT warnings).
    """

    counts: dict
    needs_look: int
    handled: int
    checks: tuple
    quick_wins: tuple
    pages: tuple


QUICK_WINS = 3
QUICK_WIN_FIXES = 3
TOP_PAGES = 8
ERROR_WEIGHT = 3


def overview(session):
    """
    What is left to do in a course (see Overview).

    Args:
        session (CourseSession): The course's session.

    Returns:
        Overview: The summary.
    """
    rows = session.rows()
    open_rows = [row for row in rows if row.is_open]
    titles = session.check_titles()
    by_check = {}
    for row in open_rows:
        by_check.setdefault(row.finding.check, []).append(row.finding)
    checks = []
    for check_id in [*titles, *(c for c in by_check if c not in titles)]:
        found = by_check.get(check_id)
        if found:
            checks.append(
                CheckSummary(
                    check_id,
                    titles.get(check_id, check_id),
                    _counts(found),
                    len(found),
                    tuple(finding for finding in found if finding.fix is not None),
                )
            )
    checks.sort(key=lambda c: (-c.counts[Severity.ERROR], -c.total))
    wins = [check for check in checks if len(check.fixable) >= QUICK_WIN_FIXES]
    wins.sort(key=lambda check: -len(check.fixable))
    pages = {}
    for row in open_rows:
        severity = row.finding.severity
        if severity != Severity.INFO:
            page = pages.setdefault(row.finding.path, [0, 0])
            page[severity == Severity.WARNING] += 1
    ranked = sorted(
        pages.items(),
        key=lambda item: (-(ERROR_WEIGHT * item[1][0] + item[1][1]), item[0]),
    )
    counts = _counts([row.finding for row in open_rows])
    return Overview(
        counts=counts,
        needs_look=counts[Severity.ERROR] + counts[Severity.WARNING],
        handled=sum(1 for row in rows if not row.is_open),
        checks=tuple(checks),
        quick_wins=tuple(wins[:QUICK_WINS]),
        pages=tuple(
            PageSummary(path, errors, warnings)
            for path, (errors, warnings) in ranked[:TOP_PAGES]
        ),
    )


def _counts(findings):
    return {
        severity: sum(1 for finding in findings if finding.severity == severity)
        for severity in Severity
    }


def problem_span(text, finding):
    """
    Where a finding's problem sits in its line: its fix's text (when the fix
    is on that line), its misspelled word, or the section link it names,
    whichever is found first.

    Args:
        text (str): The finding's line.
        finding (Finding): The finding.

    Returns:
        tuple[int, int] | None: The start and end (as for slicing), or None
            when the problem cannot be found in the line.
    """
    candidates = []
    if finding.fix is not None and finding.fix.line == finding.line:
        candidates.append(finding.fix.before)
    candidates.append(word_of(finding))
    candidates += SECTION_LINK.findall(finding.message)
    for candidate in candidates:
        if candidate and candidate in text:
            start = text.index(candidate)
            return start, start + len(candidate)
    return None
