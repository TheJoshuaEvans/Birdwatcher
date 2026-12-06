"""
Starting the web app on this computer's real desktop: its editors, file
browser, web browser, keyring and environment, and the demo in Birdwatcher's
cache folder.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import os
import webbrowser
from pathlib import Path

from platformdirs import user_cache_dir

from birdwatcher.core.activity import start_activity, stop_activity
from birdwatcher.core.ai import ENV_FILE
from birdwatcher.core.demo import DemoCourse
from birdwatcher.session.app import AppState
from birdwatcher.ui.system import (
    choose_folder_in_process,
    desktop_editors,
    show_in_file_browser,
    system_key_store,
)
from birdwatcher.ui.web.server import DEFAULT_PORT, serve, serve_dev
from birdwatcher.ui.web.terminal import Terminal


def desktop_state(config_path, activity=None):
    """
    An application state on this computer's desktop, with the saved course
    opened (when it can be).

    Args:
        config_path (Path): The settings file.
        activity (ActivityFeed | None): This launch's activity events, for
            the Activity page.

    Returns:
        AppState: The state.
    """
    state = AppState(
        config_path,
        editors=desktop_editors(),
        open_url=webbrowser.open,
        show_folder=show_in_file_browser,
        demo=DemoCourse(user_cache_dir("birdwatcher", appauthor=False)),
        keys=system_key_store(),
        environ=os.environ,
        choose_folder=choose_folder_in_process,
        activity=activity,
        env_file=Path.cwd() / ENV_FILE,
    )
    state.start()
    return state


def run_web(config_path, port=DEFAULT_PORT, open_browser=True, dev=False):
    """
    Run the web app on this computer until Ctrl+C (see server.serve), or as
    developer mode's serving process (see server.serve_dev), which never
    opens the browser: its watcher does. Either way the terminal shows each
    activity event (ui.web.terminal), and the Activity page lists them.

    Args:
        config_path (Path): The settings file.
        port (int): The port to try first (the only one in developer mode).
        open_browser (bool): Whether to open the page in the browser.
        dev (bool): Serve as developer mode's serving process.

    Returns:
        int: The process's exit status (server.RESTART_STATUS when developer
            mode should start a new serving process).
    """
    terminal = Terminal()
    feed = start_activity()
    feed.listen(terminal.show)
    try:
        if dev:
            # The watcher has said where the app is; restarts show as events.
            return serve_dev(
                lambda: desktop_state(config_path, feed),
                port=port,
                say=lambda text: None,
            )
        serve(
            desktop_state(config_path, feed),
            port=port,
            open_browser=open_browser,
            say=terminal.say,
        )
        return 0
    finally:
        stop_activity(feed)
