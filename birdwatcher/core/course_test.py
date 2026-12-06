"""
Contract tests for birdwatcher.core.course.

Joshua Evans, 2026-11-10 (written with Claude Opus 5.5)
"""

import os
import sys

import pytest

from birdwatcher.core.check import Check
from birdwatcher.core.course import (
    REPO_MARKER,
    check_course,
    course_fingerprint,
    course_problem,
    courses_in,
    github_repo,
    is_repository,
    published_page_url,
    published_site_url,
    site_folder,
)
from birdwatcher.core.findings import Finding, Severity

SITE = "https://lcc-cit.github.io/CS212-CourseMaterials/"


def make_course(root, page="# Title\n"):
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "Page.md").write_text(page, encoding="utf-8")
    return root


def add_remote(root, url, name="origin"):
    git = root / ".git"
    git.mkdir()
    (git / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n"
        f'[remote "{name}"]\n\turl = {url}\n'
        f"\tfetch = +refs/heads/*:refs/remotes/{name}/*\n",
        encoding="utf-8",
    )


def test_a_folder_with_docs_can_be_used(tmp_path):
    assert course_problem(make_course(tmp_path)) is None


def test_a_missing_folder_cannot_be_used(tmp_path):
    problem = course_problem(tmp_path / "nowhere")
    assert problem and "nowhere" in problem


def test_a_file_cannot_be_used(tmp_path):
    file = tmp_path / "notes.txt"
    file.write_text("x", encoding="utf-8")
    assert course_problem(file)


def test_a_folder_without_pages_cannot_be_used(tmp_path):
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    problem = course_problem(tmp_path)
    assert problem and "Markdown" in problem


def test_a_course_published_from_its_top_folder_can_be_used(tmp_path):
    (tmp_path / "Labs").mkdir()
    (tmp_path / "Labs" / "Lab01.md").write_text("# Lab 1\n", encoding="utf-8")
    assert course_problem(tmp_path) is None


# Courses and folders of courses


def repository(folder, how="git folder", page=True):
    """A course-like folder: the top of a repository (how) with a page."""
    folder.mkdir(parents=True)
    if how == "git folder":
        (folder / ".git").mkdir()
    elif how == "git file":  # a submodule's checkout
        (folder / ".git").write_text("gitdir: ../.git/modules/x\n", encoding="utf-8")
    elif how == "marker":  # the demo's copy
        (folder / REPO_MARKER).write_text(
            "lcc-cit/CS212-CourseMaterials\n", encoding="utf-8"
        )
    if page:
        (folder / "Page.md").write_text("# Page\n", encoding="utf-8")
    return folder


@pytest.mark.parametrize("how", ["git folder", "git file", "marker"])
def test_the_top_of_a_repository_is_one(tmp_path, how):
    assert is_repository(repository(tmp_path / "course", how))


def test_a_plain_folder_is_no_repository(tmp_path):
    assert not is_repository(tmp_path)


def test_a_folder_of_courses_names_the_courses_in_it(tmp_path):
    second = repository(tmp_path / "CS212", "git file")
    first = repository(tmp_path / "CIS195")
    repository(tmp_path / "Empty", page=False)  # a repository, but no pages
    (tmp_path / "notes").mkdir()  # not a repository
    assert courses_in(tmp_path) == [first, second]


def test_a_repository_is_no_folder_of_courses(tmp_path):
    course = repository(tmp_path / "LCC-CS212")
    repository(course / "course-materials", "git file")  # its submodule
    assert courses_in(course) == []


def test_a_folder_of_courses_is_not_a_course_itself(tmp_path):
    repository(tmp_path / "CS212")
    problem = course_problem(tmp_path)
    assert problem and "courses" in problem


def test_the_site_folder_is_docs_when_there_is_one(tmp_path):
    assert site_folder(make_course(tmp_path)) == tmp_path / "docs"


def test_the_site_folder_is_the_course_folder_without_docs(tmp_path):
    (tmp_path / "Page.md").write_text("# Page\n", encoding="utf-8")
    assert site_folder(tmp_path) == tmp_path


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/lcc-cit/CS212-CourseMaterials.git",
        "https://github.com/lcc-cit/CS212-CourseMaterials",
        "git@github.com:lcc-cit/CS212-CourseMaterials.git",
        "ssh://git@github.com/lcc-cit/CS212-CourseMaterials.git",
    ],
    ids=["https-git", "https", "scp-ssh", "ssh-url"],
)
def test_github_repo_reads_the_origin_remote(tmp_path, url):
    add_remote(tmp_path, url)
    assert github_repo(tmp_path) == "lcc-cit/CS212-CourseMaterials"


def test_github_repo_follows_a_submodule_git_file(tmp_path):
    parent_git = tmp_path / ".git" / "modules" / "course"
    parent_git.mkdir(parents=True)
    (parent_git / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/lcc-cit/CS212-CourseMaterials\n',
        encoding="utf-8",
    )
    course = tmp_path / "course"
    course.mkdir()
    (course / ".git").write_text("gitdir: ../.git/modules/course\n", encoding="utf-8")
    assert github_repo(course) == "lcc-cit/CS212-CourseMaterials"


def test_github_repo_is_none_without_a_git_folder(tmp_path):
    assert github_repo(tmp_path) is None


def test_github_repo_is_none_for_other_hosts(tmp_path):
    add_remote(tmp_path, "https://gitlab.com/someone/course.git")
    assert github_repo(tmp_path) is None


def test_github_repo_is_none_without_an_origin(tmp_path):
    add_remote(
        tmp_path, "https://github.com/lcc-cit/CS212-CourseMaterials.git", "upstream"
    )
    assert github_repo(tmp_path) is None


def test_published_site_url():
    assert published_site_url("lcc-cit/CS212-CourseMaterials") == SITE


def published_course(tmp_path):
    """A course with a docs/ site whose copy names its GitHub repository."""
    course = make_course(tmp_path / "course")
    (course / REPO_MARKER).write_text(
        "lcc-cit/CS212-CourseMaterials\n", encoding="utf-8"
    )
    return course


@pytest.mark.parametrize(
    ("page", "address"),
    [
        ("docs/Page.md", "Page.html"),  # Jekyll publishes Markdown as HTML
        ("docs/Labs/Lab 01/Lab01.md", "Labs/Lab%2001/Lab01.html"),
        ("docs/Labs/index.md", "Labs/"),  # a folder's own page is the folder
        ("docs/Labs/README.md", "Labs/"),
        ("docs/index.md", ""),
        ("docs/notes.html", "notes.html"),
    ],
)
def test_a_pages_published_address(tmp_path, page, address):
    course = published_course(tmp_path)
    assert published_page_url(course, page) == SITE + address
    assert published_page_url(course, page, "setup") == f"{SITE}{address}#setup"


def test_a_page_has_no_published_address_without_a_github_repository(tmp_path):
    assert published_page_url(make_course(tmp_path), "docs/Page.md") is None


def recording_check(seen):
    """A check that records the context it is given and finds one problem."""

    def run(context):
        seen.append(context)
        return [Finding("rec", Severity.INFO, "docs/Page.md", 1, "seen")]

    return Check(id="rec", title="Recorder", description="d", run=run)


def test_check_course_runs_the_checks_over_the_folder(tmp_path):
    course = make_course(tmp_path)
    seen = []
    run = check_course(course, [recording_check(seen)])
    assert run.course_dir == course
    assert [context.root for context in seen] == [course]
    assert len(run.findings) == 1


def test_checks_get_the_site_url_when_origin_is_on_github(tmp_path):
    course = make_course(tmp_path)
    add_remote(course, "https://github.com/lcc-cit/CS212-CourseMaterials.git")
    seen = []
    check_course(course, [recording_check(seen)])
    assert seen[0].site_url == SITE


def test_checks_get_no_site_url_without_a_github_origin(tmp_path):
    course = make_course(tmp_path)
    seen = []
    check_course(course, [recording_check(seen)])
    assert seen[0].site_url is None


def test_check_course_passes_on_the_link_look_up(tmp_path):
    course = make_course(tmp_path)
    seen = []

    def look_up(urls, report_progress):
        return {}

    check_course(course, [recording_check(seen)], look_up_links=look_up)
    assert seen[0].look_up_links is look_up


# The course's fingerprint


def changed(path):
    """Change a file's contents, size and time (some file systems keep times
    to the second or coarser)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else b""
    path.write_bytes(old + b"more\n")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


@pytest.mark.parametrize(
    "where",
    ["docs/Page.md", "docs/new.md", "cspell.json", ".lycheeignore", ".git/config"],
)
def test_the_fingerprint_changes_when_a_file_the_checks_read_does(tmp_path, where):
    course = make_course(tmp_path)
    add_remote(course, "https://github.com/lcc-cit/CS212-CourseMaterials.git")
    (course / "cspell.json").write_text("{}", encoding="utf-8")
    (course / ".lycheeignore").write_text("", encoding="utf-8")
    before = course_fingerprint(course)
    assert course_fingerprint(course) == before  # looking changes nothing
    changed(course / where)
    assert course_fingerprint(course) != before


def test_a_removed_file_changes_the_fingerprint(tmp_path):
    course = make_course(tmp_path)
    (course / "docs" / "Other.md").write_text("# Other\n", encoding="utf-8")
    before = course_fingerprint(course)
    (course / "docs" / "Other.md").unlink()
    assert course_fingerprint(course) != before


@pytest.mark.parametrize(
    "where",
    [".git/objects/ab/cdef", "node_modules/x/index.js", "docs/__pycache__/a.pyc"],
)
def test_files_no_check_reads_leave_the_fingerprint_alone(tmp_path, where):
    course = make_course(tmp_path)
    add_remote(course, "https://github.com/lcc-cit/CS212-CourseMaterials.git")
    before = course_fingerprint(course)
    changed(course / where)
    assert course_fingerprint(course) == before


def test_check_course_can_be_stopped(tmp_path):
    course = make_course(tmp_path)
    seen = []
    run = check_course(course, [recording_check(seen)], should_stop=lambda: True)
    assert run.stopped is True
    assert seen == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
