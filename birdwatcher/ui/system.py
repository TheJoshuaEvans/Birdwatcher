"""
Integrations with the user's desktop: editors (VS Code, Typora, the default
app), the file browser, the system's folder picker and its keyring.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import contextlib
import os
import shutil
import subprocess
import sys
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import keyring
import keyring.errors

from birdwatcher.core.ai import KeyStore

EDITOR_COMMAND = "code"  # VS Code's command-line launcher
VSCODE, TYPORA, DEFAULT_APP = "vscode", "typora", "default"  # editor ids
COMMAND_TIMEOUT = 3  # seconds to wait for a settings query
FOLDER_PICKER_TITLE = "Choose the course repository's folder"
KEYRING_SERVICE = "birdwatcher"  # the keyring entries' service name


def editor_url(path, line=None):
    """
    A link that opens a file in VS Code, at a line when one is given.

    Args:
        path (PurePath): The file's absolute path, Windows or POSIX style.
        line (int | None): The 1-based line, or None for the whole file.

    Returns:
        str: "vscode://file/<path with forward slashes>[:<line>]", with spaces,
            "#" and other unsafe characters percent-encoded.
    """
    # VS Code wants exactly one slash after "file", for drive letters and
    # POSIX roots alike.
    location = urllib.parse.quote(path.as_posix().lstrip("/"), safe="/:")
    url = f"vscode://file/{location}"
    return url if line is None else f"{url}:{line}"


def open_in_vscode(path, line):
    """
    Open a file in VS Code with the cursor on a line, without waiting for it.

    Args:
        path (Path): The file.
        line (int): The 1-based line number.

    Raises:
        FileNotFoundError: VS Code's `code` command is not on the PATH. (On a
            Mac, VS Code's command "Shell Command: Install 'code' command in
            PATH" adds it.)
    """
    command = shutil.which(EDITOR_COMMAND)
    if command is None:
        raise FileNotFoundError(
            f"VS Code's '{EDITOR_COMMAND}' command is not on the PATH"
        )
    subprocess.Popen(
        [command, "--goto", f"{path}:{line}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@dataclass(frozen=True)
class Editor:
    """
    An editor Birdwatcher can open course files in.

    Attributes:
        id (str): The id saved in the settings, e.g. "vscode".
        name (str): Its name for people, e.g. "VS Code".
        opens_at_line (bool): Whether it puts the cursor on the given line;
            when False, the file opens at the top.
        available (bool): Whether it was found on this computer.
        open (Callable[[Path, int], object]): Opens a file at a 1-based line
            (or at the top, see opens_at_line), without waiting. Raises
            OSError when the editor cannot be started.
    """

    id: str
    name: str
    opens_at_line: bool
    available: bool
    open: Callable[[Path, int], object]


def desktop_editors():
    """
    The editors Birdwatcher offers, looked up on this computer.

    Returns:
        dict[str, Editor]: "vscode" (VS Code, at the line, when its `code`
            command is on the PATH), "typora" (Typora, at the top of the file,
            when installed) and "default" (the system's default app for the
            file type, at the top, always available), in that order.
    """
    typora = find_typora()
    return {
        VSCODE: Editor(
            VSCODE,
            "VS Code",
            True,
            shutil.which(EDITOR_COMMAND) is not None,
            open_in_vscode,
        ),
        TYPORA: Editor(
            TYPORA,
            "Typora",
            False,
            typora is not None,
            lambda path, line: _launch([*(typora or ["typora"]), str(path)]),
        ),
        DEFAULT_APP: Editor(
            DEFAULT_APP,
            "The file's default app",
            False,
            True,
            lambda path, line: _open_with_system(path),
        ),
    }


def find_typora():
    """
    Find Typora on this computer.

    Looks where installers put it: on Windows, the App Paths registry entry
    (per user, then per machine, as the Microsoft Store and the installer
    register it) and the usual install folders; on a Mac, Typora.app in
    /Applications or ~/Applications; elsewhere, `typora` on the PATH.

    Returns:
        list[str] | None: The command that opens a file in Typora (the file's
            path goes after it), or None when Typora was not found.
    """
    if sys.platform == "win32":
        found = _typora_from_registry() or next(
            (str(path) for path in _windows_typora_folders() if path.is_file()), None
        )
        return [found] if found else None
    if sys.platform == "darwin":
        apps = [Path("/Applications"), Path.home() / "Applications"]
        if any((folder / "Typora.app").is_dir() for folder in apps):
            return ["open", "-a", "Typora"]
        return None
    found = shutil.which("typora")
    return [found] if found else None


def _typora_from_registry():
    import winreg  # Windows only, so imported here

    key = r"Software\Microsoft\Windows\CurrentVersion\App Paths\Typora.exe"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as entry:
                path = winreg.QueryValue(entry, None)
        except OSError:
            continue
        if path and Path(path).is_file():
            return path
    return None


def _windows_typora_folders():
    for variable in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            folder = "Programs/Typora" if variable == "LOCALAPPDATA" else "Typora"
            yield Path(base) / folder / "Typora.exe"


def _launch(command):
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _open_with_system(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        _launch(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def system_prefers_dark():
    """
    Whether the system is set to dark mode.

    Reads Windows' "apps use light theme" setting, a Mac's appearance, or
    GNOME's color scheme. This is the system's setting, not the terminal's:
    a terminal can use its own colors.

    Returns:
        bool | None: True for dark mode, False for light mode, None when it
            cannot be told.
    """
    try:
        if sys.platform == "win32":
            import winreg  # Windows only, so imported here

            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as entry:
                light, _ = winreg.QueryValueEx(entry, "AppsUseLightTheme")
            return light == 0
        if sys.platform == "darwin":
            # Prints "Dark" in dark mode; in light mode the key does not exist.
            answer = _ask(["defaults", "read", "-g", "AppleInterfaceStyle"])
            return answer is not None and "dark" in answer.lower()
        answer = _ask(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]
        )
        return None if answer is None else "dark" in answer.lower()
    except OSError:
        return None


def _ask(command):
    """A command's output, or None when it fails or is missing."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,  # the return code is read below
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def system_key_store():
    """
    API keys kept in the system's keyring (Windows Credential Manager, the
    macOS Keychain, or the Secret Service on Linux), one entry per provider
    under the service KEYRING_SERVICE.

    Returns:
        KeyStore: get returns None when the keyring has no key or cannot be
            read; set raises OSError when the keyring cannot store one;
            delete does nothing when there is no key or no keyring.
    """

    def get(provider_id):
        try:
            return keyring.get_password(KEYRING_SERVICE, provider_id)
        except keyring.errors.KeyringError:
            return None

    def set_key(provider_id, key):
        try:
            keyring.set_password(KEYRING_SERVICE, provider_id, key)
        except keyring.errors.KeyringError as error:
            raise OSError(
                f"The system keyring could not save the key: {error}"
            ) from error

    def delete(provider_id):
        # PasswordDeleteError (no such key) is a KeyringError too.
        with contextlib.suppress(keyring.errors.KeyringError):
            keyring.delete_password(KEYRING_SERVICE, provider_id)

    return KeyStore(get=get, set=set_key, delete=delete)


def show_in_file_browser(folder):
    """
    Show a folder in the system's file browser (Explorer on Windows, Finder on
    a Mac, the desktop's default elsewhere), without waiting for it.

    Args:
        folder (Path): The folder.

    Raises:
        OSError: The file browser could not be started.
    """
    _open_with_system(folder)


PICKER_FAILED = 3  # pick_folder's exit status when no picker can be shown


def choose_folder_in_process(start, run=subprocess.run):
    """
    Ask for a folder with choose_folder_dialog, run in a separate Python
    process (birdwatcher.ui.pick_folder), where it has a main thread of its
    own: so it can be called from any thread, such as a web request's.

    Args:
        start (Path | None): The folder to start in.
        run (Callable): Runs a command, as subprocess.run.

    Returns:
        Path | None: The chosen folder, or None when the picker was cancelled.

    Raises:
        OSError: No folder picker can be shown, or the process could not run;
            the message says why.
    """
    command = [sys.executable, "-m", "birdwatcher.ui.pick_folder"]
    if start is not None:
        command.append(str(start))
    try:
        # No timeout: the picker stays open as long as the person needs.
        result = run(command, capture_output=True, text=True, check=False)
    except OSError as error:
        raise OSError(f"Could not start the folder picker: {error}") from error
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or "No folder picker can be shown.")
    chosen = result.stdout.strip()
    return Path(chosen) if chosen else None


def choose_folder_dialog(start):
    """
    Ask for a folder with the system's own folder picker (Explorer's on
    Windows, Finder's on a Mac), shown in front of other windows. Blocks until
    it closes, so call it on the main thread (macOS requires that).

    Args:
        start (Path | None): The folder to start in; None or a missing folder
            starts in the picker's default place.

    Returns:
        Path | None: The chosen folder, or None when the picker was cancelled.

    Raises:
        OSError: No folder picker can be shown (for example, Python without
            Tk, or no desktop session).
    """
    # Imported here so the app still runs on a Python built without Tk.
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as error:
        raise OSError(f"Python has no Tk: {error}") from error
    try:
        root = tkinter.Tk()
    except tkinter.TclError as error:
        raise OSError(str(error)) from error
    try:
        # A hidden, topmost parent brings the picker in front of the terminal.
        root.withdraw()
        root.attributes("-topmost", True)
        options = {"title": FOLDER_PICKER_TITLE, "mustexist": True}
        if start is not None and Path(start).is_dir():
            options["initialdir"] = str(start)
        chosen = filedialog.askdirectory(parent=root, **options)
    finally:
        root.destroy()
    # Cancelling returns "" (or an empty tuple on some platforms).
    return Path(chosen) if chosen else None
