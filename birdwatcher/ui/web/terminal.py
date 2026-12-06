"""
The web app's terminal: what the person who started Birdwatcher sees while it
serves. A few plain lines say where the app is; then each activity event
(core.activity) gets a line with its time, its kind's symbol and name, and
its message. Details (prompts, answers, tracebacks) are left to the Activity
page.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from rich.console import Console
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from birdwatcher.core.activity import (
    AI,
    CHECK,
    DOWNLOAD,
    ERROR,
    FIX,
    IGNORE,
    KEY,
    OPEN,
    RESTART,
    SERVER,
    SETTINGS,
    UNDO,
    WARNING,
    WORD,
)

# Each kind's symbol, its stand-in where the terminal cannot show it, and its
# colour (the web app's tones: green fixed, grey set aside, amber warning,
# red error, blue checking; the rest by family).
LOOKS = {
    SERVER: ("◉", "o", "blue"),
    CHECK: ("●", "*", "blue"),
    FIX: ("✎", "+", "green"),
    UNDO: ("↶", "<", "bright_black"),
    IGNORE: ("⊘", "/", "bright_black"),
    WORD: ("✚", "+", "cyan"),
    AI: ("✦", "~", "magenta"),
    DOWNLOAD: ("⇣", "v", "cyan"),
    KEY: ("⚿", "k", "cyan"),
    OPEN: ("↗", ">", "bright_black"),
    SETTINGS: ("⚙", "=", "bright_black"),
    RESTART: ("↻", "@", "magenta"),
    WARNING: ("▲", "!", "yellow"),
    ERROR: ("✖", "x", "red"),
}
TIME_FORMAT = "%H:%M:%S"
KIND_WIDTH = max(len(kind) for kind in LOOKS)  # so messages line up
INDENT = (0, 0, 0, 2)  # every line starts two columns in


class Terminal:
    """
    The terminal's lines, safe to print from any thread.

    Args:
        console (rich.console.Console | None): Where to print; None means a
            new console on standard output. A console whose encoding cannot
            show the symbols gets their plain stand-ins.
    """

    def __init__(self, console=None):
        self._console = console or Console()
        self._plain = not _can_write(self._console.encoding)

    def say(self, text):
        """
        Print a plain line: where the app is, that it is stopping.

        Args:
            text (str): The line.
        """
        self._console.print(Padding(Text(text, style="bold"), INDENT))

    def show(self, event):
        """
        Print an event's line (an ActivityFeed listener). A message too long
        for the terminal wraps under itself, not under the time.

        Args:
            event (core.activity.Event): The event.
        """
        symbol, stand_in, colour = LOOKS.get(event.kind, ("·", ".", "default"))
        line = Table.grid(padding=(0, 1))
        line.add_column(no_wrap=True)
        line.add_column(no_wrap=True, width=1)
        line.add_column(no_wrap=True, width=KIND_WIDTH)
        line.add_column(overflow="fold")
        line.add_row(
            Text(event.time.strftime(TIME_FORMAT) + " ", style="dim"),
            Text(stand_in if self._plain else symbol, style=colour),
            Text(event.kind, style=colour),
            Text(event.message),
        )
        self._console.print(Padding(line, INDENT))


def _can_write(encoding):
    symbols = "".join(symbol for symbol, _, _ in LOOKS.values())
    try:
        symbols.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True
