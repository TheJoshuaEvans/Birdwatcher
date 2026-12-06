"""
Serving the web app on this computer, and opening it in the browser.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
import logging
import os
import socketserver
import threading
import time
import urllib.request
import webbrowser
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from birdwatcher.ui.web.site import APP_NAME, set_state, wsgi_application

_log = logging.getLogger(__name__)

HOST = "127.0.0.1"
DEFAULT_PORT = 8212  # CS 212
POLL_SECONDS = 0.5  # how often serve() asks `until`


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
        _log.info("web app stopped at %s", self.url)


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


def start_server(state, port=DEFAULT_PORT):
    """
    Serve the web app for an application state on a background thread, at
    127.0.0.1 only. When the port is taken, any free port is used instead.

    Args:
        state (AppState): What the pages show (site.set_state).
        port (int): The port to try first; 0 means any free port.

    Returns:
        Server: The server, serving.
    """
    set_state(state)
    application = wsgi_application()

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
        if port == 0:
            raise
        _log.info("port %d is taken: using a free port", port)
        httpd = made(0)
    url = f"http://{HOST}:{httpd.server_port}/"
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
    )
    thread.start()
    _log.info("web app serving at %s", url)
    return Server(url, httpd, thread)


def serve(
    state,
    port=DEFAULT_PORT,
    open_browser=True,
    say=print,
    opener=webbrowser.open,
    until=None,
):
    """
    Run the web app until stopped: say where it is, open it in the browser,
    and serve until Ctrl+C (or until `until` returns). When a Birdwatcher
    already answers on the port, open that one instead and return at once.

    Args:
        state (AppState): What the pages show.
        port (int): The port to try first.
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
    server = start_server(state, port)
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
