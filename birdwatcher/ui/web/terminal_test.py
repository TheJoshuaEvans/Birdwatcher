"""
Contract tests for birdwatcher.ui.web.terminal.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import io
import sys
from datetime import datetime

import pytest
from rich.console import Console

from birdwatcher.core.activity import AI, FIX, KINDS, Event
from birdwatcher.ui.web.terminal import LOOKS, Terminal

WHEN = datetime(2026, 12, 5, 19, 41, 20)


class Cp1252File(io.StringIO):
    """A text file that, like a redirected Windows console, can only write
    cp1252."""

    encoding = "cp1252"

    def write(self, text):
        text.encode(self.encoding)  # raises for what cp1252 cannot write
        return super().write(text)


def printed(event, width=100, file=None):
    file = file or io.StringIO()
    Terminal(Console(file=file, width=width, color_system=None)).show(event)
    return file.getvalue()


def test_an_event_is_one_line_with_its_time_symbol_kind_and_message():
    event = Event(1, WHEN, FIX, "fixed docs/Unit03.md line 42: 'teh' -> 'the'")
    [line] = printed(event).splitlines()
    assert line.split() == [
        "19:41:20",
        LOOKS[FIX][0],
        "fix",
        *["fixed", "docs/Unit03.md", "line", "42:", "'teh'", "->", "'the'"],
    ]


def test_every_kind_has_its_own_symbol():
    assert set(LOOKS) == set(KINDS)
    symbols = [symbol for symbol, _, _ in LOOKS.values()]
    assert len(set(symbols)) == len(symbols)


def test_messages_line_up_whatever_the_kind():
    lines = [
        printed(Event(1, WHEN, kind, "the message")).splitlines()[0] for kind in KINDS
    ]
    assert len({line.index("the message") for line in lines}) == 1


def test_a_long_message_wraps_under_itself():
    words = " ".join(f"word{n}" for n in range(30))
    first, *rest = printed(Event(1, WHEN, AI, words), width=60).splitlines()
    assert rest
    column = first.index("word0")
    for line in rest:
        assert line[:column].strip() == ""
        assert line[column] != " "


def test_details_stay_out_of_the_terminal():
    event = Event(1, WHEN, AI, "answer from a model", details="the whole answer")
    assert "the whole answer" not in printed(event)


def test_a_terminal_that_cannot_show_the_symbols_gets_their_stand_ins():
    file = Cp1252File()
    printed(Event(1, WHEN, FIX, "fixed it"), file=file)
    [line] = file.getvalue().splitlines()
    assert line.split()[:3] == ["19:41:20", LOOKS[FIX][1], "fix"]


def test_saying_prints_the_line():
    file = io.StringIO()
    Terminal(Console(file=file, width=100, color_system=None)).say("Running at x")
    assert file.getvalue().strip() == "Running at x"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
