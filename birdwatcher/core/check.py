"""
The interface every check implements.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


class CheckStopped(Exception):  # noqa: N818 - a signal, like StopIteration
    """Raised by CheckContext.report_progress when the run has been asked to
    stop. A check lets it propagate; the run then ends without that check's
    result."""


def ignore_progress(done, total, detail=None):
    """The report_progress of a context that nobody watches: does nothing."""


@dataclass(frozen=True)
class CheckContext:
    """What a check gets to look at.

    Attributes:
        root: Root folder of the course repository's files.
        site_url: Address of the repository's published site, ending in "/",
            or None when it is not known.
        report_progress: A long-running check calls report_progress(done,
            total, detail) as it goes: done of total units of work, and
            optionally what it is working on (a str, or None). It raises
            CheckStopped when the run has been asked to stop, so a check that
            reports progress can be stopped. Calling it is optional.
        look_up_links: Asks web servers about addresses, as
            core.web.look_up_links(addresses, report_progress) does; None
            when the network is not to be used.
        skipped: Files and folders not to check at all (relative to root,
            with forward slashes; a folder covers everything in it): checks
            leave them unread (see skips). They still exist, so a link to one
            still leads somewhere.
    """

    root: Path
    site_url: str | None
    report_progress: Callable[..., None] = ignore_progress
    look_up_links: Callable[..., dict] | None = None
    skipped: tuple = ()

    def skips(self, path):
        """
        Whether a file or folder is not to be checked (see skipped).

        Args:
            path (Path): A path inside root.

        Returns:
            bool: True for a skipped path or anything in a skipped folder;
                False outside root.
        """
        if not self.skipped:
            return False
        try:
            relative = Path(path).relative_to(self.root).as_posix()
        except ValueError:
            return False
        return any(
            relative == skipped or relative.startswith(f"{skipped}/")
            for skipped in self.skipped
        )


@dataclass(frozen=True)
class Check:
    """A registered check.

    Attributes:
        id: Short identifier, used in findings and on the command line.
        title: Human-readable name.
        description: One or two sentences on what it looks for and why it matters.
        run: Inspects a CheckContext and returns a list of findings.
        network: Whether it asks other computers (web sites), so its results
            depend on more than the course's files.
    """

    id: str
    title: str
    description: str
    run: Callable[[CheckContext], list]
    network: bool = False
