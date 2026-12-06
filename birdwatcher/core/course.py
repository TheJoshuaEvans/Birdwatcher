"""
The course being watched: a local clone of the course repository.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import contextlib
import os
import re
import urllib.parse
from pathlib import Path

from birdwatcher.core.run import run_checks

DOCS_FOLDER = "docs"  # where a course publishes its site from, when it has one
# Pages a folder's own address shows (GitHub Pages serves README.md as the index)
FOLDER_INDEX_NAMES = frozenset({"index.md", "index.html", "readme.md"})
REPO_MARKER = ".birdwatcher-repo"  # names the GitHub repository of a copy without git
ORIGIN_SECTION = '[remote "origin"]'
GITDIR_PREFIX = "gitdir:"
# Folders no check reads (besides those starting with "."), left out of
# course_fingerprint.
UNCHECKED_FOLDERS = frozenset({"node_modules", "__pycache__"})
GITHUB_REMOTE = re.compile(
    r"^(?:https://(?:[^@/]+@)?|ssh://git@|git@)github\.com[/:]"
    r"(?P<owner>[^/]+)/(?P<name>[^/]+?)(?:\.git)?/?$"
)


def site_folder(course_dir):
    """
    The folder a course's site is published from.

    Args:
        course_dir (Path): The course folder.

    Returns:
        Path: Its docs/ folder when it has one (GitHub Pages' "/docs"
            option), otherwise the course folder itself (the "/" option).
    """
    docs = Path(course_dir) / DOCS_FOLDER
    return docs if docs.is_dir() else Path(course_dir)


def course_problem(path):
    """
    Say why a folder cannot be used as the course, if it can't.

    Args:
        path (Path | str): The folder to check. "~" is not expanded.

    Returns:
        str | None: A sentence explaining the problem (no folder there, a
            folder of courses rather than a course (see courses_in), or no
            Markdown pages in its site folder, see site_folder), or None
            when the folder can be used.
    """
    path = Path(path)
    if not path.exists():
        return f"There is no folder at {path}."
    if not path.is_dir():
        return f"{path} is a file, not a folder."
    found = courses_in(path)
    if found:
        return (
            f"{path} holds {len(found)} course{'s' if len(found) != 1 else ''} "
            "rather than being one: choose it on the setup page to add each."
        )
    if next(site_folder(path).rglob("*.md"), None) is None:
        return (
            f"{path} has no Markdown pages (in {DOCS_FOLDER}/ or anywhere else), "
            "so it does not look like a course repository."
        )
    return None


def is_repository(folder):
    """
    Whether a folder is the top of a repository, as every course is: it has
    a .git folder (a clone), a .git file (a submodule's or worktree's
    checkout), or REPO_MARKER (a copy without git, such as the demo).

    Args:
        folder (Path): The folder.

    Returns:
        bool: True for the top of a repository.
    """
    folder = Path(folder)
    return (folder / ".git").exists() or (folder / REPO_MARKER).is_file()


def courses_in(folder):
    """
    The courses a folder holds, when it is not a course itself: its direct
    subfolders that are the top of a repository (is_repository) with
    Markdown pages in their site folder. A repository's own subfolders never
    count (its submodules are part of it).

    Args:
        folder (Path): The folder.

    Returns:
        list[Path]: The courses, by name; empty for a repository, or a
            folder holding none.
    """
    folder = Path(folder)
    if not folder.is_dir() or is_repository(folder):
        return []
    return sorted(
        (
            child
            for child in folder.iterdir()
            if child.is_dir()
            and is_repository(child)
            and next(site_folder(child).rglob("*.md"), None) is not None
        ),
        key=lambda child: child.name.lower(),
    )


def github_repo(course_dir):
    """
    The GitHub repository a local clone came from, read from the "origin"
    remote in its git config (git itself is not needed). Submodules and
    worktrees, whose .git is a file pointing elsewhere, are followed.

    Args:
        course_dir (Path): The clone's root folder.

    Returns:
        str | None: "owner/name" when origin is a github.com address (HTTPS or
            SSH, with or without ".git"); None when there is no git folder, no
            origin remote, or origin is not on GitHub. A copy without git (the
            demo course) can name its repository in a REPO_MARKER file instead.
    """
    try:
        text = (_git_dir(Path(course_dir)) / "config").read_text(encoding="utf-8")
    except OSError:
        try:
            marked = (Path(course_dir) / REPO_MARKER).read_text(encoding="utf-8")
        except OSError:
            return None
        return marked.strip() or None
    section = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("["):
            section = line
            continue
        key, _, value = line.partition("=")
        if section == ORIGIN_SECTION and key.strip() == "url":
            match = GITHUB_REMOTE.match(value.strip().strip('"'))
            return f"{match['owner']}/{match['name']}" if match else None
    return None


def _git_dir(course_dir):
    """The clone's git folder: .git itself, or where a .git file points (as in
    submodules and worktrees: "gitdir: <path>", relative to the clone)."""
    dot_git = course_dir / ".git"
    if dot_git.is_file():
        first_line = dot_git.read_text(encoding="utf-8").splitlines()[0]
        if first_line.startswith(GITDIR_PREFIX):
            return course_dir / first_line[len(GITDIR_PREFIX) :].strip()
    return dot_git


def published_site_url(repo):
    """
    Return the GitHub Pages address of a repository's published site.

    Args:
        repo (str): GitHub repository as "owner/name".

    Returns:
        str: "https://owner.github.io/name/", with the trailing slash.
    """
    owner, name = repo.split("/")
    return f"https://{owner.lower()}.github.io/{name}/"


def published_page_url(course_dir, page, fragment=None):
    """
    The address a page of a course's site is published at on GitHub Pages:
    a Markdown page as .html, a folder's own page (index or README) as the
    folder's address, any other file as it is.

    Args:
        course_dir (Path): The course folder.
        page (str): The page, relative to the course folder (in its site
            folder, see site_folder).
        fragment (str | None): A section to add as "#fragment".

    Returns:
        str | None: The address, or None when the course's GitHub repository
            is not known (see github_repo).
    """
    repo = github_repo(course_dir)
    if repo is None:
        return None
    course_dir = Path(course_dir)
    relative = (course_dir / page).relative_to(site_folder(course_dir))
    return site_page_url(published_site_url(repo), relative, fragment)


def site_page_url(site_url, relative, fragment=None):
    """
    The address a page of a published site is at, given the site's address
    (see published_page_url for how pages map to addresses).

    Args:
        site_url (str): The site's address, ending in "/".
        relative (PurePath): The page, relative to the site folder.
        fragment (str | None): A section to add as "#fragment".

    Returns:
        str: The address.
    """
    if relative.name.lower() in FOLDER_INDEX_NAMES:
        parent = relative.parent.as_posix()
        address = "" if parent == "." else f"{parent}/"
    elif relative.suffix.lower() == ".md":
        address = relative.with_suffix(".html").as_posix()
    else:
        address = relative.as_posix()
    url = site_url + urllib.parse.quote(address)
    return url if fragment is None else f"{url}#{fragment}"


def course_fingerprint(course_dir):
    """
    What the course's files are like now, cheaply: two fingerprints are equal
    when no file the checks can read was added, removed or changed between
    them. Covers every file in the course folder (root files such as
    cspell.json and .lycheeignore included) but those in folders starting
    with "." (.git, .venv), node_modules and __pycache__, plus the git
    configuration that names the course's published site.

    Args:
        course_dir (Path): The course folder.

    Returns:
        frozenset: The fingerprint (comparable with ==).
    """
    course_dir = Path(course_dir)
    seen = set()
    for folder, subfolders, files in os.walk(course_dir):
        subfolders[:] = [name for name in subfolders if not _skipped(name)]
        for name in files:
            with contextlib.suppress(FileNotFoundError):  # deleted while walking
                seen.add(_file_state(Path(folder) / name, course_dir))
    git_config = _git_dir(course_dir) / "config"
    if git_config.is_file():
        seen.add(_file_state(git_config, course_dir))
    return frozenset(seen)


def _skipped(folder_name):
    return folder_name.startswith(".") or folder_name in UNCHECKED_FOLDERS


def _file_state(path, course_dir):
    stat = path.stat()
    try:
        name = path.relative_to(course_dir).as_posix()
    except ValueError:  # a submodule's git folder lies outside the course
        name = path.as_posix()
    return (name, stat.st_mtime_ns, stat.st_size)


def check_course(
    course_dir,
    checks,
    on_event=None,
    should_stop=None,
    look_up_links=None,
    skipped=(),
):
    """
    Run checks over a local clone of the course.

    Each check's context carries the course's published site address when the
    clone's origin is on GitHub (see published_site_url), and None otherwise.

    Args:
        course_dir (Path): The clone's root folder.
        checks (Sequence[Check]): The checks to run, in order (usually
            checks.ALL_CHECKS).
        on_event (Callable[[CheckStarted | CheckProgress | CheckFinished],
            object] | None): Receives progress events.
        should_stop (Callable[[], bool] | None): Stops the run once it returns
            True (see run.run_checks).
        look_up_links (Callable | None): How checks ask web servers about
            addresses (see run.run_checks); None keeps them off the network.
        skipped (Sequence[str]): Files and folders not to check (see
            run.run_checks).

    Returns:
        RunResult: The results.
    """
    repo = github_repo(course_dir)
    site_url = published_site_url(repo) if repo else None
    return run_checks(
        course_dir,
        checks,
        site_url=site_url,
        on_event=on_event,
        should_stop=should_stop,
        look_up_links=look_up_links,
        skipped=skipped,
    )
