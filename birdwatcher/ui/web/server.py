"""
Serving the web app on this computer, and opening it in the browser.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import logging
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from django.utils import autoreload

from birdwatcher.core.activity import RESTART, SERVER, activity
from birdwatcher.ui.web.site import (
    APP_NAME,
    browser_reload_installed,
    set_state,
    wsgi_application,
)

_log = logging.getLogger(__name__)

HOST = "127.0.0.1"
DEFAULT_PORT = 8212  # CS 212
POLL_SECONDS = 0.5  # how often serve() asks `until`
RESTART_STATUS = 3  # a serving process's exit status when a Python file changed
PORT_TAKEN_STATUS = 1  # developer mode's exit status when its port is taken
OPEN_WAIT_SECONDS = 60  # how long developer mode waits to open the browser
ANSWER_POLL_SECONDS = 0.2  # how often it asks whether the app answers


class _ThreadingServer(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True
    # On Windows, SO_REUSEADDR lets a second server bind a port already in
    # use, so a taken port would seem free; elsewhere it only skips TIME_WAIT.
    allow_reuse_address = os.name != "nt"


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        _log.debug("%s %s", self.address_string(), format % args)


class Server:
    """
    The web app, served on a background thread.

    Attributes:
        url (str): Where the app is, as http://127.0.0.1:PORT/.
    """

    def __init__(self, url, httpd, thread):
        self.url = url
        self._httpd = httpd
        self._thread = thread

    def stop(self):
        """Stop serving and wait for the server's thread to end."""
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()
        _log.info("web app stopped at %s", self.url, extra=activity(SERVER))


def running_birdwatcher(port, timeout=1.0):
    """
    Whether a Birdwatcher web app already answers on a port of this computer.

    Args:
        port (int): The port.
        timeout (float): Seconds to wait for an answer.

    Returns:
        bool: True when /health/ answers as Birdwatcher.
    """
    url = f"http://{HOST}:{port}/health/"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.loads(response.read()).get("app") == APP_NAME
    except (OSError, ValueError, AttributeError):
        return False


def start_server(state, port=DEFAULT_PORT, dev=False):
    """
    Serve the web app for an application state on a background thread, at
    127.0.0.1 only. When the port is taken, any free port is used instead,
    except in developer mode.

    Args:
        state (AppState): What the pages show (site.set_state).
        port (int): The port to try first; 0 means any free port.
        dev (bool): Developer mode (site.django_settings), on exactly `port`.

    Returns:
        Server: The server, serving.

    Raises:
        OSError: In developer mode, when the port is taken.
    """
    set_state(state)
    application = wsgi_application(dev)

    def made(on_port):
        return make_server(
            HOST,
            on_port,
            application,
            server_class=_ThreadingServer,
            handler_class=_QuietHandler,
        )

    try:
        httpd = made(port)
    except OSError:
        if port == 0 or dev:
            raise
        _log.info("port %d is taken: using a free port", port)
        httpd = made(0)
    url = f"http://{HOST}:{httpd.server_port}/"
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
    )
    thread.start()
    _log.info("web app serving at %s", url, extra=activity(SERVER))
    return Server(url, httpd, thread)


def serve(
    state,
    port=DEFAULT_PORT,
    open_browser=True,
    say=print,
    opener=webbrowser.open,
    until=None,
    dev=False,
):
    """
    Run the web app until stopped: say where it is, open it in the browser,
    and serve until Ctrl+C (or until `until` returns). When a Birdwatcher
    already answers on the port, open that one instead and return at once.

    Args:
        state (AppState): What the pages show.
        port (int): The port to try first (the only one in developer mode).
        dev (bool): Developer mode (see start_server).
        open_browser (bool): Whether to open the page in the browser.
        say (Callable[[str], object]): Prints a line for the person running it.
        opener (Callable[[str], object]): Opens an address in the browser.
        until (Callable[[], bool] | None): Asked every half second while
            serving; True stops. None serves until Ctrl+C.

    Returns:
        str: The address of the app that was opened.
    """
    if port and running_birdwatcher(port):
        url = f"http://{HOST}:{port}/"
        say(f"Birdwatcher is already running at {url}")
        if open_browser:
            opener(url)
        return url
    server = start_server(state, port, dev=dev)
    say(f"Birdwatcher is running at {server.url}  (press Ctrl+C to stop)")
    if open_browser:
        opener(server.url)
    try:
        while until is None or not until():
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        say("Stopping Birdwatcher.")
    finally:
        server.stop()
    return server.url


def is_serving_process(environ):
    """
    Whether this process is developer mode's serving process (started by
    watch_dev), rather than the command the developer ran.

    Args:
        environ (Mapping[str, str]): The process's environment.

    Returns:
        bool: True when the environment marks a serving process.
    """
    return environ.get(autoreload.DJANGO_AUTORELOAD_ENV) == "true"


def serving_process_environ(environ):
    """
    The environment for a serving process: a copy of `environ` with the mark
    is_serving_process looks for.

    Args:
        environ (Mapping[str, str]): The watcher's environment.

    Returns:
        dict[str, str]: The serving process's environment.
    """
    # Django's own mark: its autoreloader watches files only in a process
    # that carries it.
    return {**environ, autoreload.DJANGO_AUTORELOAD_ENV: "true"}


def watch_dev(
    port=DEFAULT_PORT,
    open_browser=True,
    say=print,
    opener=webbrowser.open,
    run=subprocess.run,
    command=None,
    environ=os.environ,
):
    """
    Run developer mode until Ctrl+C: start a serving process (serve_dev),
    and start a new one each time it ends with RESTART_STATUS, because a
    Python file changed. Every serving process uses the same port, so open
    pages find the next one; the browser opens once, when the app first
    answers. Says where the app is, and that developer mode is on.

    Args:
        port (int): The port; 0 means a free one, chosen once.
        open_browser (bool): Whether to open the page in the browser.
        say (Callable[[str], object]): Prints a line for the developer.
        opener (Callable[[str], object]): Opens an address in the browser.
        run (Callable): Runs a command until it ends, as subprocess.run(args,
            env=...), returning an object with `returncode`.
        command (list[str] | None): A serving process's command; None means
            this Python running `-m birdwatcher` with this process's
            arguments. `--port PORT` is added either way.
        environ (Mapping[str, str]): The environment serving processes start
            from (see serving_process_environ).

    Returns:
        int: 0 after Ctrl+C or when a serving process ends normally; a
            serving process's exit status when it fails; PORT_TAKEN_STATUS
            (nothing started) when the port is taken.
    """
    if port == 0:
        port = _free_port()
    elif _port_taken(port):
        say(
            f"Port {port} is taken (is Birdwatcher already running?). Developer "
            "mode keeps one port across restarts: stop what is using it, or "
            "choose another with --port."
        )
        return PORT_TAKEN_STATUS
    url = f"http://{HOST}:{port}/"
    if command is None:
        command = [sys.executable, "-m", "birdwatcher", *sys.argv[1:]]
    command = [*command, "--port", str(port)]
    pages = (
        "and reloads open pages when its files change"
        if browser_reload_installed()
        else "(`uv sync` installs the dev dependencies that reload open pages)"
    )
    say(
        f"Birdwatcher developer mode at {url}: it restarts when its Python "
        f"changes {pages}. Press Ctrl+C to stop."
    )
    if open_browser:
        threading.Thread(
            target=_open_when_answering, args=(url, port, opener), daemon=True
        ).start()
    environ = serving_process_environ(environ)
    try:
        while True:
            status = run(command, env=environ).returncode
            if status != RESTART_STATUS:
                return status
    except KeyboardInterrupt:
        say("Stopping Birdwatcher.")
        return 0


def serve_dev(make_state, port=DEFAULT_PORT, say=print, reloader=None):
    """
    Developer mode's serving process: serve the web app in developer mode
    (site.django_settings) on exactly `port`, without opening the browser,
    while Django's autoreloader watches Birdwatcher's files. A changed
    template or static file reloads the open pages; a changed Python file
    ends the process with RESTART_STATUS, so watch_dev starts a new one.
    Each changed file is logged.

    Args:
        make_state (Callable[[], AppState]): Makes what the pages show (called
            once, when serving starts).
        port (int): The port.
        say (Callable[[str], object]): Prints a line for the developer.
        reloader (Callable | None): Runs a function while watching the files,
            as django.utils.autoreload.run_with_reloader (which ends the
            process with SystemExit(RESTART_STATUS) when a Python file
            changes); None means that function.

    Returns:
        int: RESTART_STATUS when a Python file changed; 0 after Ctrl+C.
    """

    def main():
        serve(make_state(), port=port, open_browser=False, say=say, dev=True)

    autoreload.file_changed.connect(_log_changed_file, dispatch_uid=__name__)
    try:
        (reloader or autoreload.run_with_reloader)(main)
    except SystemExit as stop:
        return stop.code or 0
    return 0


def _log_changed_file(sender, file_path, **kwargs):
    # Returns None: whether the change restarts the process is up to
    # Django's and django-browser-reload's receivers.
    _log.info("developer mode: %s changed", file_path, extra=activity(RESTART))


def _port_taken(port):
    with socket.socket() as probe:
        if _ThreadingServer.allow_reuse_address:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((HOST, port))
        except OSError:
            return True
    return False


def _free_port():
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]


def _open_when_answering(url, port, opener):
    deadline = time.monotonic() + OPEN_WAIT_SECONDS
    while time.monotonic() < deadline:
        if running_birdwatcher(port, timeout=ANSWER_POLL_SECONDS):
            opener(url)
            return
        time.sleep(ANSWER_POLL_SECONDS)
    _log.info("the web app did not answer at %s: the browser was not opened", url)
