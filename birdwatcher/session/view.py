"""
The findings list as a page shows it: a session's rows filtered (severity,
search text, fixed and ignored findings), grouped (by check or by folder) and
counted, and what each branch of the list holds.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
from dataclasses import dataclass

from birdwatcher.checks.spelling import word_of
from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.findings import Severity
from birdwatcher.session.grouping import Grouping, group_rows
from birdwatcher.session.rows import FIXED, IGNORED, OPEN

NO_FINDINGS = "No findings. Every check came back clean: all quiet in the canopy."
ALL_HIDDEN = "Every finding is hidden by the filters above."
NOT_CHECKED = "Not checked yet."
SECTION_LINK = re.compile(r"'(#[^']+)'")  # a section link named in a message


@dataclass(frozen=True)
class Filters:
    """
    What the findings list shows.

    Attributes:
        severities (frozenset[Severity]): The severities shown.
        search (str): Shows only rows whose path, message, check id or check
            title contains this text (any case); empty shows all.
        show_fixed (bool): Whether fixed findings are shown.
        show_ignored (bool): Whether ignored findings are shown.
        grouping (Grouping): How the list is grouped.
    """

    severities: frozenset = DEFAULT_SHOWN_SEVERITIES
    search: str = ""
    show_fixed: bool = True
    show_ignored: bool = False
    grouping: Grouping = Grouping.CHECK


@dataclass(frozen=True)
class FindingsView:
    """
    The findings list, ready to show.

    Attributes:
        tree (tuple[Group | Row, ...]): The rows shown, grouped
            (grouping.group_rows).
        counts (dict[Severity, int]): Open findings per severity, whatever
            the filters (every severity, in Severity order).
        open_count (int): Open findings in all.
        showing (int): Open findings shown.
        fixed_count (int): Fixed findings.
        ignored_count (int): Ignored findings.
        empty (str | None): Why nothing is shown (NOT_CHECKED, NO_FINDINGS or
            ALL_HIDDEN), or None when something is.
    """

    tree: tuple
    counts: dict
    open_count: int
    showing: int
    fixed_count: int
    ignored_count: int
    empty: str | None


@dataclass(frozen=True)
class GroupSummary:
    """
    What a branch of the list holds (its open findings).

    Attributes:
        open_count (int): Open findings in it.
        counts (dict[Severity, int]): Those per severity (only severities
            present, in Severity order).
        by_check (tuple[tuple[str, int], ...]): Check title and count, in
            order of appearance, when the branch mixes checks; else empty.
        fixable (tuple[Finding, ...]): The open findings with a fix.
        fixable_files (int): The files those are in.
        askable (tuple[Finding, ...]): The open findings the AI could be asked
            about that have no verdict yet.
        typos (int): Open findings whose AI verdict is a typo.
        keeps (int): Open findings whose AI verdict is to keep the word.
    """

    open_count: int
    counts: dict
    by_check: tuple
    fixable: tuple
    fixable_files: int
    askable: tuple
    typos: int
    keeps: int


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


_SEVERITY_ORDER = {severity: index for index, severity in enumerate(Severity)}


def review_queue(session, check=None, fixable_only=False):
    """
    The open findings to review, one at a time, in order: errors, then
    warnings (then info), each in path and line order.

    Args:
        session (CourseSession): The course's session.
        check (str | None): Only this check's findings, of every severity;
            None means every check's errors and warnings (info is left out).
        fixable_only (bool): Only findings with a fix.

    Returns:
        list[Row]: The open rows, in review order.
    """
    queue = [
        row
        for row in session.rows()
        if row.is_open
        and (
            row.finding.check == check
            if check
            else row.finding.severity != Severity.INFO
        )
        and (row.finding.fix is not None or not fixable_only)
    ]

    def order(row):
        finding = row.finding
        line = -1 if finding.line is None else finding.line
        return (_SEVERITY_ORDER[finding.severity], finding.path, line, finding.check)

    return sorted(queue, key=order)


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


def build_view(session, filters):
    """
    The findings list of a session, as the filters show it.

    Args:
        session (CourseSession): The course's session.
        filters (Filters): What to show.

    Returns:
        FindingsView: The list.
    """
    rows = session.rows()
    titles = session.check_titles()
    open_rows = [row for row in rows if row.is_open]
    fixed = [row for row in rows if row.state == FIXED]
    ignored = [row for row in rows if row.state == IGNORED]
    wanted = {OPEN: True, FIXED: filters.show_fixed, IGNORED: filters.show_ignored}
    shown = [
        row
        for row in rows
        if wanted[row.state]
        and row.finding.severity in filters.severities
        and matches_search(row, filters.search, titles)
    ]
    counts = {
        severity: sum(1 for row in open_rows if row.finding.severity == severity)
        for severity in Severity
    }
    if not session.status().checked and not rows:
        empty = NOT_CHECKED
    elif not shown:
        empty = NO_FINDINGS if not open_rows else ALL_HIDDEN
    else:
        empty = None
    return FindingsView(
        tree=group_rows(
            shown,
            filters.grouping,
            titles,
            lambda path: (session.course_dir / path).is_dir(),
        ),
        counts=counts,
        open_count=len(open_rows),
        showing=sum(1 for row in shown if row.is_open),
        fixed_count=len(fixed),
        ignored_count=len(ignored),
        empty=empty,
    )


def matches_search(row, text, check_titles):
    """
    Whether a row matches the search text: its path, message, check id or
    check title contains it, in any case. Empty text matches every row.

    Args:
        row (Row): The row.
        text (str): The search text (surrounding spaces ignored).
        check_titles (Mapping[str, str]): Check id -> title.

    Returns:
        bool: The answer.
    """
    text = text.strip().lower()
    if not text:
        return True
    finding = row.finding
    where = [
        finding.path,
        finding.message,
        finding.check,
        check_titles.get(finding.check, finding.check),
    ]
    return text in " ".join(where).lower()


def summarize(session, group):
    """
    What a branch of the list holds.

    Args:
        session (CourseSession): The course's session.
        group (Group): The branch.

    Returns:
        GroupSummary: Its open findings, counted.
    """
    rows = [row for row in group.rows() if row.is_open]
    titles = session.check_titles()
    counts = {}
    for severity in Severity:
        count = sum(1 for row in rows if row.finding.severity == severity)
        if count:
            counts[severity] = count
    by_check = {}
    for row in rows:
        title = titles.get(row.finding.check, row.finding.check)
        by_check[title] = by_check.get(title, 0) + 1
    fixable = tuple(row.finding for row in rows if row.finding.fix is not None)
    verdicts = [session.verdict(row.finding) for row in rows]
    kinds = [verdict.kind for verdict in verdicts if verdict is not None]
    return GroupSummary(
        open_count=len(rows),
        counts=counts,
        by_check=tuple(by_check.items()) if len(by_check) > 1 else (),
        fixable=fixable,
        fixable_files=len({finding.path for finding in fixable}),
        askable=tuple(
            row.finding
            for row, verdict in zip(rows, verdicts, strict=True)
            if verdict is None and session.can_ask(row)
        ),
        typos=sum(1 for kind in kinds if kind != KEEP),
        keeps=kinds.count(KEEP),
    )
