"""
The Activity page: this launch's activity events (core.activity), newest
first, updating live, as the terminal shows them, with their details.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from django.http import HttpResponse
from django.shortcuts import render

from birdwatcher.core.activity import KINDS
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.site import app_state
from birdwatcher.ui.web.terminal import LOOKS, TIME_FORMAT

NO_CONTENT = 204  # htmx leaves the page as it is


def activity(request):
    """
    The Activity page: every event kept (newest first) with its time, kind
    (symbol and name) and message, its details behind a disclosure; a chip
    per kind to show or hide it; and a poller (activity_new) that adds new
    events at the top.
    """
    events = _events()
    context = {
        "rail": "activity",
        "notices": take_notices(),
        "rows": _rows(events),
        "last": events[-1].number if events else 0,
        "dropped": bool(events) and events[0].number > 1,
        "chips": [{"kind": kind, "symbol": LOOKS[kind][0]} for kind in KINDS],
    }
    return render(request, "web/activity.html", context)


def activity_new(request):
    """
    The events numbered after `after` (a query parameter), newest first,
    swapped in at the top of the Activity page's list, with a poller that
    asks after the newest of them; no content (204) when there are none.
    """
    try:
        after = int(request.GET.get("after", "0"))
    except ValueError:
        after = 0
    events = _events(after)
    if not events:
        return HttpResponse(status=NO_CONTENT)
    context = {"rows": _rows(events), "last": events[-1].number}
    return render(request, "web/_activity_new.html", context)


def _events(after=0):
    feed = app_state().activity
    return [] if feed is None else feed.events(after)


def _rows(events):
    """The events as the templates show them, newest first."""
    return [
        {
            "kind": event.kind,
            "symbol": LOOKS.get(event.kind, ("·",))[0],
            "time": event.time.strftime(TIME_FORMAT),
            "message": event.message,
            "details": event.details,
        }
        for event in reversed(events)
    ]
