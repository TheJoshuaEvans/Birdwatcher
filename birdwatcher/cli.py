"""
Command line: open the web app, or check once and print a summary.

    birdwatcher                 start the web app and open it in the browser
    birdwatcher --no-browser    start it and only print where it is
    birdwatcher --dev           start it in developer mode (restarts and reloads
                                pages when Birdwatcher's files change)
    birdwatcher check           check once and print a summary, for scripts
    birdwatcher check --verbose also print progress and every finding
    birdwatcher mcp             serve the MCP server (read-only) for a coding
                                agent, over standard input and output

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import argparse
import logging
import os
import platform
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.core.config import default_config_path, load_config
from birdwatcher.core.course import check_course, course_problem
from birdwatcher.core.log import LOG_FILE, MCP_LOG_FILE, start_logging, stop_logging
from birdwatcher.core.web import LINK_CACHE_FILE, look_up_links
from birdwatcher.ui.console import print_event, print_findings, print_summary
from birdwatcher.ui.web.launch import run_web
from birdwatcher.ui.web.server import DEFAULT_PORT, is_serving_process, watch_dev
from birdwatcher.ui.web.terminal import Terminal

EXIT_OK = 0
EXIT_FAILED = 2  # no usable course folder (argparse also uses 2 for bad usage)
CHECK_COMMAND = "check"
MCP_COMMAND = "mcp"

_log = logging.getLogger(__name__)


def main(
    argv=None,
    *,
    config_path=None,
    console=None,
    serve_web=None,
    watch_web=None,
    environ=None,
    serve_mcp=None,
):
    """
    Run Birdwatcher with command-line arguments.

    Without a command, starts the web app (which starts on its setup page
    when no course folder is saved yet), prints where it is and opens it in
    the browser; --port PORT chooses the port to try first, --no-browser only
    prints the address. --dev runs it in developer mode (server.watch_dev):
    this process watches, and serving processes it starts (this command
    again, marked in their environment) serve the web app. `check` checks the
    course once and prints a summary.

    Options for `check`: --course-dir DIR (the course to check instead of the
    saved one), --check ID (repeatable; default: all checks), --list-checks
    (print the checks and exit), --verbose (also print progress and every
    finding).

    Args:
        argv (list[str] | None): Arguments without the program name; None means
            sys.argv[1:].
        config_path (Path | None): The settings file; None means
            config.default_config_path().
        console (rich.console.Console | None): Where `check` prints; None means a
            new console on standard output.
        serve_web (Callable[[Path, int, bool, bool], int | None] | None): Runs
            the web app until it is stopped, given the settings file, the
            port, whether to open the browser and developer mode, and returns
            the exit status (None means EXIT_OK); None means
            ui.web.launch.run_web.
        watch_web (Callable[[int, bool], int] | None): Runs developer mode's
            watcher, given the port and whether to open the browser, and
            returns the exit status; None means ui.web.server.watch_dev.
        environ (Mapping[str, str] | None): This process's environment, which
            tells a serving process from the watcher; None means os.environ.
        serve_mcp (Callable[[Path, Path | None], object] | None): Serves the
            MCP server until its client disconnects, given the settings file
            and the course given (absolute, or None); None means
            ui.mcp.server.serve_mcp.

    `mcp` serves the MCP server over standard input and output (prints
    nothing there itself); --course-dir DIR names the course meant when a
    tool names none (relative to the working folder).

    Every command but developer mode's watcher writes the activity log
    (core.log.LOG_FILE, next to the settings; the MCP server's own is
    core.log.MCP_LOG_FILE, so the two processes never share a file) while it
    runs, starting with the version, Python and system, and stops writing it
    before returning.

    Returns:
        int: EXIT_OK after the app stops, or after `check` finishes whatever
            it found; EXIT_FAILED if `check` has no usable course folder (none
            saved and none given, or the folder cannot be used); the web
            app's or the watcher's status in developer mode. Invalid
            arguments exit through argparse (status 2).
    """
    args = _parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    if args.dev and args.command is None and not is_serving_process(environ):
        watch_web = watch_web or partial(watch_dev, say=Terminal().say)
        return watch_web(args.port, not args.no_browser)
    config_path = Path(config_path or default_config_path())
    log_file = MCP_LOG_FILE if args.command == MCP_COMMAND else LOG_FILE
    handler = start_logging(config_path.with_name(log_file))
    try:
        _log.info(
            "Birdwatcher %s starting (%s) on Python %s, %s",
            _version(),
            args.command or "app",
            platform.python_version(),
            platform.platform(),
        )
        if args.command == CHECK_COMMAND:
            status = _check(args, config_path, console or Console())
        elif args.command == MCP_COMMAND:
            if serve_mcp is None:
                # Imported here, so the web app never loads the MCP SDK.
                from birdwatcher.ui.mcp.server import serve_mcp
            course_dir = None if args.course_dir is None else args.course_dir.absolute()
            serve_mcp(config_path, course_dir)
            status = EXIT_OK
        else:
            serve_web = serve_web or run_web
            status = serve_web(config_path, args.port, not args.no_browser, args.dev)
            status = EXIT_OK if status is None else status
        _log.info("Birdwatcher finished (exit status %d)", status)
        return status
    except BaseException:
        _log.exception("Birdwatcher stopped by an error")
        raise
    finally:
        stop_logging(handler)


def _version():
    try:
        return version("birdwatcher")
    except PackageNotFoundError:
        return "(version unknown)"


def _check(args, config_path, console):
    if args.list_checks:
        _print_checks(console)
        return EXIT_OK

    course_dir = args.course_dir
    if course_dir is None:
        config = load_config(config_path)
        if config is None:
            console.print(
                Text(
                    "No course folder is set up yet. Run `birdwatcher` to choose "
                    "one, or pass --course-dir.",
                    style="red",
                )
            )
            return EXIT_FAILED
        course_dir = config.course_dir
    course_dir = Path(course_dir).absolute()
    problem = course_problem(course_dir)
    if problem:
        console.print(Text(problem, style="red"))
        return EXIT_FAILED

    checks = [check for check in ALL_CHECKS if not args.check or check.id in args.check]
    on_event = partial(print_event, console) if args.verbose else None
    look_up = partial(
        look_up_links, cache_path=Path(config_path).with_name(LINK_CACHE_FILE)
    )
    run = check_course(course_dir, checks, on_event, look_up_links=look_up)
    if args.verbose:
        print_findings(console, run)
    print_summary(console, run)
    return EXIT_OK


def _parser():
    parser = argparse.ArgumentParser(
        prog="birdwatcher",
        description="Watch course materials for consistency problems and blind spots. "
        "Without a command, starts the web app and opens it in the browser.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"the port to serve the web app on (default {DEFAULT_PORT}; "
        "a free one when it is taken)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="print the web app's address without opening the browser",
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="developer mode: restart when Birdwatcher's Python changes and "
        "reload open pages when its files change (on a fixed port)",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    mcp = commands.add_parser(
        MCP_COMMAND,
        help="serve the read-only MCP server for a coding agent (standard I/O)",
        description="Serve Birdwatcher's findings to a coding agent (Claude Code, "
        "Copilot) over the Model Context Protocol, on standard input and output. "
        "Read-only: the agent makes the edits.",
    )
    mcp.add_argument(
        "--course-dir",
        type=Path,
        metavar="DIR",
        help="the course meant when a tool names none (default: the working "
        "folder when it is a course, else the one chosen in the app)",
    )
    check = commands.add_parser(
        CHECK_COMMAND,
        help="check once and print a summary",
        description="Check the course once and print a summary.",
    )
    check.add_argument(
        "--course-dir",
        type=Path,
        metavar="DIR",
        help="the course repository to check (default: the one chosen in the app)",
    )
    check.add_argument(
        "--check",
        action="append",
        choices=[check.id for check in ALL_CHECKS],
        metavar="ID",
        help="run only this check (repeatable; see --list-checks)",
    )
    check.add_argument(
        "--list-checks", action="store_true", help="list the checks and exit"
    )
    check.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="also print progress and every finding",
    )
    return parser


def _print_checks(console):
    table = Table(box=None, padding=(0, 2), show_edge=False)
    table.add_column("Check")
    table.add_column("What it looks for")
    for check in ALL_CHECKS:
        table.add_row(
            Text(check.id, style="bold"), Text(f"{check.title}. {check.description}")
        )
    console.print(table)
