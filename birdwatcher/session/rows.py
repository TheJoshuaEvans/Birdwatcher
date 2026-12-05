"""
Rows of the findings list: a finding, plus whether it was fixed or ignored.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

from dataclasses import dataclass

from birdwatcher.core.findings import Finding
from birdwatcher.core.fix_log import FixedFinding
from birdwatcher.core.ignores import Ignore

OPEN, FIXED, IGNORED = "open", "fixed", "ignored"


@dataclass(frozen=True)
class Row:
    """
    One row of the findings list.

    Attributes:
        finding (Finding): The finding.
        fixed (FixedFinding | None): Its fix log entry when it was fixed; None
            for a finding from the latest run.
        ignore (Ignore | None): The ignore that covers it, for an ignored
            finding that is shown; else None.
    """

    finding: Finding
    fixed: FixedFinding | None = None
    ignore: Ignore | None = None

    @property
    def state(self):
        """OPEN, FIXED or IGNORED."""
        return FIXED if self.fixed else IGNORED if self.ignore else OPEN

    @property
    def label(self):
        """What the row is labelled with: the severity in capitals, or FIXED
        or IGNORED."""
        if self.state == OPEN:
            return self.finding.severity.value.upper()
        return self.state.upper()

    @property
    def is_open(self):
        """Whether it is a finding to act on: neither fixed nor ignored."""
        return self.state == OPEN

    @property
    def key(self):
        """Identifies the row across rebuilds of the list: the finding's id and
        its state."""
        return (self.finding.id, self.state)


def row_order(row):
    """
    Sort key for rows: path, then line (whole-file first), then check. A fixed
    row comes before an open one on the same line, so the cursor stays on a
    fix's outcome.
    """
    finding = row.finding
    line = -1 if finding.line is None else finding.line
    return (finding.path, line, row.fixed is None, finding.check)
