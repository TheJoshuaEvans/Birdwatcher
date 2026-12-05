"""
The findings list as a page shows it: a session's rows filtered (severity,
search text, fixed and ignored findings), grouped (by check or by folder) and
counted, and what each branch of the list holds.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from dataclasses import dataclass

from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.findings import Severity
from birdwatcher.session.grouping import Grouping, group_rows
from birdwatcher.session.rows import FIXED, IGNORED, OPEN

NO_FINDINGS = "No findings. Every check came back clean: all quiet in the canopy."
ALL_HIDDEN = "Every finding is hidden by the filters above."
NOT_CHECKED = "Not checked yet."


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
