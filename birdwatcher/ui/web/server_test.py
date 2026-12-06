"""
Contract tests for birdwatcher.ui.web.server, over real HTTP on this computer.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import socket
import sys
import urllib.request

import pytest

from birdwatcher.session.app_test import make_state
from birdwatcher.ui.web.server import running_birdwatcher, serve, start_server
from birdwatcher.ui.web.site import APP_NAME


def get(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read().decode("utf-8")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    state, _ = make_state(tmp_path)
    running = start_server(state, port=0)
    yield running
    running.stop()


def test_the_app_is_served_on_this_computer_only(server):
    assert server.url.startswith("http://127.0.0.1:")
    status, body = get(server.url + "health/")
    assert status == 200
    assert json.loads(body)["app"] == APP_NAME


def test_a_taken_port_means_another_free_port(tmp_path):
    state, _ = make_state(tmp_path)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        running = start_server(state, port=port)
        try:
            assert not running.url.endswith(f":{port}/")
            assert get(running.url + "health/")[0] == 200
        finally:
            running.stop()


def test_a_running_birdwatcher_is_recognized(server):
    port = int(server.url.rstrip("/").rsplit(":", 1)[1])
    assert running_birdwatcher(port)
    assert not running_birdwatcher(free_port())


def test_serving_says_where_and_opens_the_browser(tmp_path):
    state, _ = make_state(tmp_path)
    said, opened = [], []
    url = serve(
        state, port=0, say=said.append, opener=opened.append, until=lambda: True
    )
    assert opened == [url]
    assert any(url in line for line in said)


def test_serving_without_the_browser_only_says_where(tmp_path):
    state, _ = make_state(tmp_path)
    said, opened = [], []
    url = serve(
        state,
        port=0,
        open_browser=False,
        say=said.append,
        opener=opened.append,
        until=lambda: True,
    )
    assert opened == []
    assert any(url in line for line in said)


def test_a_second_launch_opens_the_birdwatcher_already_running(server, tmp_path):
    port = int(server.url.rstrip("/").rsplit(":", 1)[1])
    state, _ = make_state(tmp_path / "second")
    said, opened = [], []
    url = serve(state, port=port, say=said.append, opener=opened.append)
    assert url == server.url
    assert opened == [server.url]
    assert any("already" in line for line in said)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
