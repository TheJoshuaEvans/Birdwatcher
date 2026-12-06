"""
The activity feed: what Birdwatcher does that touches files, the network or
the AI, and every problem, as numbered events kept in memory for this launch.
The web app's terminal prints them and its Activity page lists them.

An event comes from the activity log (core.log): a log call marked with
activity() is an event of its kind, and every warning or error of the
"birdwatcher" logger is one of kind WARNING or ERROR. Unmarked lines (page
views, per-check timings) stay in the log file only.

    _log.info("fixed %s", where, extra=activity(FIX))
    _log.info("answer from %s", model, extra=activity(AI, details=text))

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime

from birdwatcher.core.log import LOGGER

SERVER = "server"  # the web app starting and stopping
CHECK = "check"  # a check run starting, stopping and ending
FIX = "fix"  # a fix applied, or cleared from the list
UNDO = "undo"  # a fix undone
IGNORE = "ignore"  # a finding ignored or brought back
WORD = "word"  # a word added to a dictionary
AI = "ai"  # a request to an AI model, its answer, and what came of it
DOWNLOAD = "download"  # something downloaded
KEY = "key"  # an API key saved or forgotten (never the key)
OPEN = "open"  # a file opened in an editor, or a page in the browser
SETTINGS = "settings"  # settings saved or reset, the activity log deleted
RESTART = "restart"  # developer mode: a changed file
WARNING = "warning"  # any warning
ERROR = "error"  # any error

KINDS = (
    SERVER,
    CHECK,
    FIX,
    UNDO,
    IGNORE,
    WORD,
    AI,
    DOWNLOAD,
    KEY,
    OPEN,
    SETTINGS,
    RESTART,
    WARNING,
    ERROR,
)
MAX_EVENTS = 1000  # the feed keeps this many, dropping the oldest
_KIND = "activity_kind"  # the log record attributes activity() sets
_DETAILS = "activity_details"
_TRACEBACKS = logging.Formatter()


@dataclass(frozen=True)
class Event:
    """
    One thing Birdwatcher did.

    Attributes:
        number (int): Its place in the feed, from 1, never reused.
        time (datetime): When it happened (local time).
        kind (str): One of KINDS.
        message (str): What happened, one line.
        details (str | None): More, for those who want it: a prompt, an
            answer, a traceback.
    """

    number: int
    time: datetime
    kind: str
    message: str
    details: str | None = None


def activity(kind, details=None):
    """
    Mark a log call as an activity event (its `extra` argument).

    Args:
        kind (str): One of KINDS.
        details (str | None): The event's details.

    Returns:
        dict: The log call's `extra`.
    """
    return {_KIND: kind, _DETAILS: details}


class ActivityFeed(logging.Handler):
    """
    The events of this launch, newest last, numbered from 1, at most
    MAX_EVENTS (the oldest are dropped). Safe to use from any thread.

    Attach it with start_activity. Each new event is also given to every
    listener, on the thread that logged it.
    """

    def __init__(self, max_events=MAX_EVENTS):
        super().__init__(logging.DEBUG)
        self._max_events = max_events
        self._events = []
        self._listeners = []
        self._number = 0
        self._guard = threading.Lock()

    def events(self, after=0):
        """
        The events kept, oldest first.

        Args:
            after (int): Only events numbered higher than this.

        Returns:
            list[Event]: The events.
        """
        with self._guard:
            return [event for event in self._events if event.number > after]

    def listen(self, listener):
        """
        Give every new event to a function as well.

        Args:
            listener (Callable[[Event], object]): Called with each new event.
        """
        with self._guard:
            self._listeners.append(listener)

    def emit(self, record):
        """Keep a log record that is an event (see the module's description)."""
        if record.levelno >= logging.ERROR:
            kind = ERROR
        elif record.levelno >= logging.WARNING:
            kind = WARNING
        else:
            kind = getattr(record, _KIND, None)
            if kind is None:
                return
        message, _, rest = record.getMessage().partition("\n")
        more = [rest, getattr(record, _DETAILS, None)]
        if record.exc_info:
            more.append(_TRACEBACKS.formatException(record.exc_info))
        details = "\n\n".join(part for part in more if part) or None
        with self._guard:
            self._number += 1
            event = Event(
                self._number,
                datetime.fromtimestamp(record.created),
                kind,
                message,
                details,
            )
            self._events.append(event)
            del self._events[: -self._max_events]
            listeners = list(self._listeners)
        for listener in listeners:
            listener(event)


def start_activity(max_events=MAX_EVENTS):
    """
    Start collecting this process's activity events.

    Args:
        max_events (int): How many events the feed keeps.

    Returns:
        ActivityFeed: The feed, attached to the "birdwatcher" logger (which
            then passes on DEBUG and up, as core.log.start_logging does).
    """
    feed = ActivityFeed(max_events)
    logger = logging.getLogger(LOGGER)
    logger.setLevel(logging.DEBUG)
    logger.addHandler(feed)
    return feed


def stop_activity(feed):
    """
    Stop collecting events into a feed; it keeps those it has.

    Args:
        feed (ActivityFeed): What start_activity returned.
    """
    logging.getLogger(LOGGER).removeHandler(feed)
