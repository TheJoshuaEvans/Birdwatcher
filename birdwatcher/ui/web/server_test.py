"""
Contract tests for birdwatcher.ui.web.server, over real HTTP on this computer.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import logging
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from django.utils import autoreload

from birdwatcher.core.activity import RESTART, SERVER
from birdwatcher.core.activity_test import collecting, has_event
from birdwatcher.session.app_test import make_state
from birdwatcher.ui.web.server import (
    PORT_TAKEN_STATUS,
    RESTART_STATUS,
    is_serving_process,
    running_birdwatcher,
    serve,
    serve_dev,
    serving_process_environ,
    start_server,
    watch_dev,
)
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


class Runs:
    """A stand-in for subprocess.run: records each command and environment
    and answers with the next exit status, or runs `each` first."""

    def __init__(self, *statuses, each=None):
        self.statuses = list(statuses)
        self.calls = []
        self.each = each

    def __call__(self, args, env):
        self.calls.append((list(args), env))
        if self.each:
            self.each(len(self.calls))
        status = self.statuses.pop(0)
        if isinstance(status, BaseException):
            raise status
        return subprocess.CompletedProcess(args, status)


def watch(runs, port, **options):
    said, opened = [], []
    status = watch_dev(
        port=port,
        say=said.append,
        opener=opened.append,
        run=runs,
        command=["serve-me"],
        environ={"PATH": "here"},
        **options,
    )
    return status, said, opened


def test_developer_mode_restarts_its_server_after_each_python_change():
    port = free_port()
    runs = Runs(RESTART_STATUS, RESTART_STATUS, 0)
    status, said, _ = watch(runs, port, open_browser=False)
    assert status == 0
    assert len(runs.calls) == 3
    for args, env in runs.calls:
        assert args == ["serve-me", "--port", str(port)]
        assert is_serving_process(env)
        assert env["PATH"] == "here"
    assert any(f"http://127.0.0.1:{port}/" in line for line in said)


def test_developer_modes_serving_processes_rerun_this_command_by_default():
    port = free_port()
    runs = Runs(0)
    watch_dev(port=port, open_browser=False, say=list, run=runs, environ={})
    [(args, _)] = runs.calls
    assert args[:3] == [sys.executable, "-m", "birdwatcher"]
    assert args[-2:] == ["--port", str(port)]


def test_developer_mode_passes_on_a_failed_servers_status():
    runs = Runs(RESTART_STATUS, 7)
    assert watch(runs, free_port(), open_browser=False)[0] == 7


def test_ctrl_c_stops_developer_mode():
    runs = Runs(KeyboardInterrupt())
    assert watch(runs, free_port(), open_browser=False)[0] == 0


def test_developer_mode_never_changes_its_port():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        runs = Runs()
        status, said, opened = watch(runs, port)
    assert status == PORT_TAKEN_STATUS
    assert runs.calls == []
    assert opened == []
    assert any(str(port) in line for line in said)


def test_developer_mode_opens_the_browser_once_when_the_app_answers(tmp_path):
    port = free_port()
    state, _ = make_state(tmp_path)
    opened_at = []

    def serve_a_while(run_number):
        server = start_server(state, port=port)
        try:
            deadline = time.monotonic() + 5
            while not opened_at and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.3)  # long enough for a second opening to show
        finally:
            server.stop()
        opened_at.append(run_number)

    said, opened = [], []
    watch_dev(
        port=port,
        say=said.append,
        opener=opened.append,
        run=Runs(RESTART_STATUS, 0, each=serve_a_while),
        command=["serve-me"],
        environ={},
    )
    assert opened == [f"http://127.0.0.1:{port}/"]


def test_a_serving_process_ends_for_a_restart_when_python_changes():
    def changed(main):
        raise SystemExit(RESTART_STATUS)

    assert serve_dev(dict, port=free_port(), reloader=changed) == RESTART_STATUS


def test_a_serving_process_ends_normally_after_ctrl_c():
    assert serve_dev(dict, port=free_port(), reloader=lambda main: None) == 0


def test_a_serving_process_logs_each_changed_file(tmp_path, caplog):
    changed = tmp_path / "views.py"

    def change_a_file(main):
        autoreload.file_changed.send(sender=None, file_path=changed)

    with caplog.at_level(logging.INFO), collecting() as feed:
        serve_dev(dict, port=free_port(), reloader=change_a_file)
    assert any(str(changed) in record.getMessage() for record in caplog.records)
    assert has_event(feed, RESTART, str(changed))


def test_serving_and_stopping_are_activity(tmp_path):
    state, _ = make_state(tmp_path)
    with collecting() as feed:
        server = start_server(state, port=0)
        server.stop()
    assert has_event(feed, SERVER, f"serving at {server.url}")
    assert has_event(feed, SERVER, "stopped")


def test_a_serving_processes_environment_is_marked():
    assert not is_serving_process({})
    assert is_serving_process(serving_process_environ({}))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
