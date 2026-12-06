"""
Contract tests for the Activity page (birdwatcher.ui.web.activity_views).

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import re
import sys

import pytest

from birdwatcher.core.activity import AI, FIX, KINDS, activity
from birdwatcher.core.activity_test import collecting
from birdwatcher.ui.web.terminal import LOOKS
from birdwatcher.ui.web.views_test import html, text, web

_log = logging.getLogger("birdwatcher.ui.web.activity_views_test")


@pytest.fixture
def feed():
    with collecting() as started:
        yield started


def poller_after(response):
    """The number the page's poller asks after."""
    return int(re.search(r"/activity/new/\?after=(\d+)", html(response)).group(1))


def test_the_page_lists_this_launchs_events_newest_first(tmp_path, feed):
    client, _, _ = web(tmp_path, activity=feed)
    _log.info("fixed docs/A.md line 3", extra=activity(FIX))
    _log.info("asking a model about 2 errors", extra=activity(AI))
    response = client.get("/activity/")
    assert response.status_code == 200
    shown = text(response)
    assert shown.index("asking a model") < shown.index("fixed docs/A.md")
    assert f"{LOOKS[FIX][0]} fix" in shown
    assert f"{LOOKS[AI][0]} ai" in shown
    assert poller_after(response) == 2


def test_details_open_on_request_and_are_shown_as_text(tmp_path, feed):
    client, _, _ = web(tmp_path, activity=feed)
    _log.info("answer from a model", extra=activity(AI, details="<script>x()</script>"))
    page = html(client.get("/activity/"))
    assert "<details" in page
    assert "<script>x()</script>" not in page
    assert "&lt;script&gt;x()&lt;/script&gt;" in page


def test_there_is_a_chip_for_every_kind(tmp_path, feed):
    client, _, _ = web(tmp_path, activity=feed)
    page = html(client.get("/activity/"))
    for kind in KINDS:
        assert f'value="{kind}"' in page


def test_new_events_come_newest_first_with_a_poller_asking_after_them(tmp_path, feed):
    client, _, _ = web(tmp_path, activity=feed)
    for n in range(3):
        _log.info("fixed number %d", n, extra=activity(FIX))
    response = client.get("/activity/new/?after=1")
    assert response.status_code == 200
    shown = text(response)
    assert "fixed number 0" not in shown
    assert shown.index("fixed number 2") < shown.index("fixed number 1")
    assert poller_after(response) == 3


def test_no_new_events_leave_the_page_as_it_is(tmp_path, feed):
    client, _, _ = web(tmp_path, activity=feed)
    _log.info("fixed it", extra=activity(FIX))
    assert client.get("/activity/new/?after=1").status_code == 204


def test_without_a_feed_the_page_says_nothing_happened_yet(tmp_path):
    client, _, _ = web(tmp_path)
    response = client.get("/activity/")
    assert response.status_code == 200
    assert "Nothing yet" in text(response)


def test_every_page_links_to_the_activity_page(tmp_path):
    client, _, _ = web(tmp_path)
    assert 'href="/activity/"' in html(client.get("/setup/"))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
