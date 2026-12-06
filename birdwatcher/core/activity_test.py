"""
Contract tests for birdwatcher.core.activity.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from birdwatcher.core.activity import (
    AI,
    ERROR,
    FIX,
    WARNING,
    activity,
    start_activity,
    stop_activity,
)

_log = logging.getLogger("birdwatcher.core.activity_test")
ROUNDING = timedelta(milliseconds=1)


@contextmanager
def collecting():
    """A feed collecting this process's events while the block runs (other
    layers' tests use it to see what their actions record)."""
    started = start_activity()
    try:
        yield started
    finally:
        stop_activity(started)


def has_event(feed, kind, words):
    """Whether the feed has an event of `kind` whose message has `words`."""
    return any(event.kind == kind and words in event.message for event in feed.events())


def anywhere(feed):
    """Every event's message and details, as one text."""
    return "\n".join(f"{e.message}\n{e.details or ''}" for e in feed.events())


@pytest.fixture
def feed():
    with collecting() as started:
        yield started


def test_a_marked_log_line_is_an_event(feed):
    before = datetime.now()
    _log.info("fixed %s line %d", "Page.md", 3, extra=activity(FIX))
    [event] = feed.events()
    assert (event.number, event.kind, event.message) == (1, FIX, "fixed Page.md line 3")
    assert event.details is None
    # The log record's time and datetime.now() round fractions of a
    # microsecond differently: allow for it.
    assert before - ROUNDING <= event.time <= datetime.now() + ROUNDING


def test_an_event_carries_its_details(feed):
    _log.info("answer from a model", extra=activity(AI, details="the answer"))
    assert feed.events()[0].details == "the answer"


def test_unmarked_lines_stay_in_the_log_file_only(feed):
    _log.info("GET /pages/")
    _log.debug("prompt text")
    assert feed.events() == []


def test_every_warning_and_error_is_an_event(feed):
    _log.warning("request failed")
    _log.error("checking failed", extra=activity(FIX))
    assert [(e.kind, e.message) for e in feed.events()] == [
        (WARNING, "request failed"),
        (ERROR, "checking failed"),
    ]


def test_an_errors_traceback_is_its_details(feed):
    try:
        raise ValueError("boom")
    except ValueError as error:
        _log.error("asking the AI failed", exc_info=error)
    [event] = feed.events()
    assert event.message == "asking the AI failed"
    assert "ValueError: boom" in event.details


def test_a_message_is_one_line_and_the_rest_goes_to_the_details(feed):
    _log.warning("unusable answer, asking again:\nline one\nline two")
    [event] = feed.events()
    assert event.message == "unusable answer, asking again:"
    assert event.details == "line one\nline two"


def test_other_libraries_lines_are_not_events(feed):
    logging.getLogger("httpx").warning("headers with a key")
    assert feed.events() == []


def test_events_are_numbered_and_can_be_read_after_a_number(feed):
    for n in range(3):
        _log.info("fixed %d", n, extra=activity(FIX))
    assert [e.number for e in feed.events()] == [1, 2, 3]
    assert [e.message for e in feed.events(after=2)] == ["fixed 2"]


def test_the_feed_drops_its_oldest_events_but_never_reuses_numbers():
    small = start_activity(max_events=2)
    try:
        for n in range(3):
            _log.info("fixed %d", n, extra=activity(FIX))
        assert [(e.number, e.message) for e in small.events()] == [
            (2, "fixed 1"),
            (3, "fixed 2"),
        ]
    finally:
        stop_activity(small)


def test_listeners_get_each_new_event(feed):
    heard = []
    feed.listen(heard.append)
    _log.info("fixed it", extra=activity(FIX))
    _log.info("not an event")
    assert [e.message for e in heard] == ["fixed it"]


def test_a_stopped_feed_keeps_its_events_and_takes_no_more(feed):
    _log.info("fixed one", extra=activity(FIX))
    stop_activity(feed)
    _log.info("fixed two", extra=activity(FIX))
    assert [e.message for e in feed.events()] == ["fixed one"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
