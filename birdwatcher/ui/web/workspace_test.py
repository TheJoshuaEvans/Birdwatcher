"""
Contract tests for the web app's Home and Pages views and the rail
(birdwatcher.ui.web.workspace, templates/web/base.html), through Django's
test client.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import re
import sys
from urllib.parse import quote, unquote

import pytest

from birdwatcher.core.config import load_config
from birdwatcher.core.findings import Edit, Finding, Fix, Severity
from birdwatcher.session.app import Choice
from birdwatcher.session.course_test import (
    BROKEN,
    LINKS_TITLE,
    SCKIT,
    SECOND,
    SLOW,
    SLOW_TITLE,
    Checks,
    make_course,
)
from birdwatcher.session.watch_test import FakeCourse
from birdwatcher.ui.web.actions_test import NOTE, course_page, key, triggers
from birdwatcher.ui.web.views_test import html, settled, text, web

# Home


def home_links(client):
    """The addresses Home's own content links to (not the rail's)."""
    return re.findall(r'href="([^"]+)"', html(client.get("/home/part/")))


def test_home_shows_the_open_course_with_its_counts_and_pages(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    shown = text(client.get("/"))
    assert "course" in shown  # the open course, by name
    assert "1 error" in shown and "1 warning" in shown and "1 info" in shown
    assert "1 with a fix ready" in shown  # BROKEN's
    links = home_links(client)
    assert "/files/" in links  # Open in Files: the first note in the course
    assert "/files/?page=docs%2FA.md" in links  # the page with the most to fix
    assert "/files/?page=docs%2FB.md" in links


def test_home_shows_at_most_five_pages_to_fix(tmp_path):
    many = [
        Finding("links", Severity.ERROR, f"docs/P{n}.md", 1, f"Problem {n}.")
        for n in range(7)
    ]
    client, _, _, _ = course_page(tmp_path, many)
    pages = [link for link in home_links(client) if link.startswith("/files/?page=")]
    assert len(pages) == 5


def test_home_shows_the_other_courses_with_their_counts(tmp_path):
    client, state, _, other = with_other_course(tmp_path)
    part = html(client.get("/home/part/"))
    card = part[part.index(f'href="/?course={quote(str(other))}"') :]
    card = card[: card.index("</a>")]
    assert "other" in text_of(card) and "1 warning" in text_of(card)
    settled(state)


def test_choosing_another_course_on_home_opens_it(tmp_path):
    client, state, _, other = with_other_course(tmp_path)
    response = client.get("/", {"course": str(other)})
    assert response.status_code == 302 and response.url == "/"  # Home, plainly
    assert state.session.course_dir == other
    settled(state)


def test_the_home_courses_part_is_sent_again_only_when_it_changed(tmp_path):
    client, state, _, other = with_other_course(tmp_path)
    version = state.other_courses_version()
    part = client.get("/home/courses/", {"v": version})
    assert part.status_code == 200
    assert str(other) in unquote(html(part))
    assert "every 1s" not in html(part)  # nothing is being checked: no polling
    settled(state)


def test_home_with_nothing_left_is_quiet(tmp_path):
    client, _, _, _ = course_page(tmp_path, [])
    assert "All quiet" in text(client.get("/"))


# Pages


MARKDOWN = "# Title\n\nthe broken line\n\nA paragraph.\n\n<script>alert(1)</script>\n"


def test_pages_lists_the_sites_pages_with_their_notes(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    page = client.get("/files/")
    shown = text(page)
    assert "A" in shown and "B" in shown  # the course's pages, by name
    assert re.search(r'data-page="docs/A.md"[^>]*>.*?\b1\b', html(page), re.DOTALL)


def test_a_page_is_rendered_with_each_note_beside_its_block(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    (state.session.course_dir / "docs" / "A.md").write_text(MARKDOWN, encoding="utf-8")
    page = client.get("/files/", {"page": "docs/A.md"})
    body = html(page)
    assert '<h1 id="title">Title</h1>' in body  # with the id the site gives it
    block = re.search(
        r'<div class="block[^"]*" data-start="3" data-end="3"[^>]*>.*?</div>\s*<div class="notes">(.*?)</div>\s*</div>',
        body,
        re.DOTALL,
    )
    assert block and "Broken link." in block.group(1)
    assert "<script>alert" not in body  # the course's page cannot run anything


def test_a_note_shows_every_line_its_fix_changes(tmp_path):
    two_lines = Fix(
        3, "the broken line", "the fixed line", also=(Edit(4, "four", "4"),)
    )
    finding = Finding("links", Severity.ERROR, "docs/A.md", 3, "Two lines.", two_lines)
    client, _, _, _ = course_page(tmp_path, [finding])
    body = html(client.get("/files/", {"page": "docs/A.md"}))
    assert "<del>the broken line</del>" in body and "<ins>the fixed line</ins>" in body
    assert "<del>four</del>" in body and "<ins>4</ins>" in body


def notes_beside(body, start, end):
    found = re.search(
        rf'<div class="block[^"]*" data-start="{start}" data-end="{end}"[^>]*>.*?</div>\s*<div class="notes">(.*?)</div>\s*</div>',
        body,
        re.DOTALL,
    )
    return found.group(1) if found else ""


def test_a_note_on_a_blank_line_sits_beside_the_block_above(tmp_path):
    blank = Finding("links", Severity.ERROR, "docs/A.md", 4, "On a blank line.")
    client, state, _, _ = course_page(tmp_path, [blank])
    (state.session.course_dir / "docs" / "A.md").write_text(MARKDOWN, encoding="utf-8")
    body = html(client.get("/files/", {"page": "docs/A.md"}))
    assert "On a blank line." in notes_beside(body, 3, 3)
    assert "Notes about the whole file" not in text_of(body)


def test_a_note_above_every_block_is_about_the_whole_file(tmp_path):
    top = Finding("links", Severity.ERROR, "docs/A.md", 2, "In the front matter.")
    client, state, _, _ = course_page(tmp_path, [top])
    page = state.session.course_dir / "docs" / "A.md"
    page.write_text("---\ntitle: A\n---\n# Title\n", encoding="utf-8")
    body = html(client.get("/files/", {"page": "docs/A.md"}))
    whole = body[body.index('class="whole-file"') :]
    assert "In the front matter." in whole[: whole.index("</section>")]


def test_a_page_that_is_not_there_says_so(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert "not in the course" in text(client.get("/files/", {"page": "docs/nope.md"}))


ALL = {"filters": "1", "sev": ["error", "warning", "info"]}


def test_pages_have_the_lists_filters_with_counts(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND, NOTE])
    page = client.get("/files/", {"page": "docs/B.md"})
    shown = text(page)
    for chip in ("Errors 1", "Warnings 1", "Info 1", "Fixed 0", "Ignored 0"):
        assert chip in shown
    assert "A note." not in shown  # info is hidden by default, as on the list
    with_info = text(client.get("/files/", {"page": "docs/B.md", **ALL}))
    assert "A note." in with_info


def test_the_severities_chosen_on_pages_are_remembered(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    client.get("/files/", {"page": "docs/B.md", **ALL})
    assert load_config(state.config_path).shown_severities == set(Severity)
    assert "A note." in text(client.get("/files/", {"page": "docs/B.md"}))


def test_moving_between_pages_keeps_the_filters(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    page = client.get("/files/", {"page": "docs/A.md", **ALL})
    [link] = re.findall(r'href="(/files/\?page=docs(?:%2F|/)B\.md[^"]*)"', html(page))
    assert "sev=info" in link.replace("&amp;", "&")


def test_fixed_and_ignored_notes_show_when_chosen(tmp_path):
    client, state, _, checks = course_page(tmp_path, [BROKEN, SECOND])
    checks.links = [SECOND]
    client.post("/act/fix/", {"f": key(BROKEN)})
    settled(state)
    client.post("/act/ignore/", {"f": key(SECOND)})
    shown = html(client.get("/files/", {"page": "docs/A.md"}))
    assert "FIXED" in text_of(shown)  # fixed notes show by default, as on the list
    assert 'data-act="undo"' in shown
    hidden = client.get("/files/", {"page": "docs/B.md"})
    assert "Second problem." not in text(hidden)
    ignored = client.get(
        "/files/",
        {"page": "docs/B.md", "filters": "1", "sev": ["warning"], "ignored": "1"},
    )
    assert "IGNORED" in text(ignored)
    assert 'data-act="unignore"' in html(ignored)


def test_each_block_carries_the_tone_of_its_worst_note(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN, NOTE])
    (state.session.course_dir / "docs" / "A.md").write_text(MARKDOWN, encoding="utf-8")
    body = html(client.get("/files/", {"page": "docs/A.md"}))
    assert re.search(r'data-start="3" data-end="3" data-tone="error"', body)
    assert (
        'data-nav="next"' in body and 'data-nav="previous"' in body
    )  # the note buttons


def test_a_page_links_to_its_published_copy(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    page = html(client.get("/files/", {"page": "docs/A.md"}))
    assert 'data-act="view-site"' not in page  # no GitHub repository known
    marker = state.session.course_dir / ".birdwatcher-repo"
    marker.write_text("lcc-cit/CS212-CourseMaterials\n", encoding="utf-8")
    page = html(client.get("/files/", {"page": "docs/A.md"}))
    assert 'href="https://lcc-cit.github.io/CS212-CourseMaterials/A.html"' in page


def text_of(body):
    return " ".join(re.sub(r"<[^>]+>", " ", body).split())


def rail_links(body):
    """The rail's links in order, with what sits between its two ends."""
    rail = re.search(r'<nav class="rail".*?</nav>', body, re.DOTALL).group(0)
    return re.findall(r'href="([^"]+)"|class="(spacer)"', rail)


@pytest.mark.parametrize("address", ["/", "/files/", "/activity/", "/setup/"])
def test_every_view_has_the_rail_with_the_aids_at_the_bottom(tmp_path, address):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    links = [href or spacer for href, spacer in rail_links(html(client.get(address)))]
    assert links == ["/", "/", "/files/", "spacer", "/activity/", "/setup/"]


@pytest.mark.parametrize("address", ["/review/", "/findings/", "/detail/", "/pages/"])
def test_the_old_views_are_gone(tmp_path, address):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert client.get(address).status_code == 404


def test_a_note_shows_its_fix_in_its_line_and_marks_a_word(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SCKIT])
    fixed = html(client.get("/files/reader/", {"page": "docs/A.md"}))
    assert "<del>the broken line</del>" in fixed
    assert "<ins>the fixed line</ins>" in fixed
    spelled = html(client.get("/files/reader/", {"page": "docs/S.md"}))
    assert "<mark>sckit</mark>" in spelled


# Files beyond the Markdown pages

SCRIPT = Finding("spelling", Severity.ERROR, "docs/js/app.js", 2, "Odd word: retuns.")
LAB_PAGE = Finding("labels", Severity.WARNING, "docs/lab.html", 3, "Lab page note.")
NOTEBOOK = Finding("python-style", Severity.WARNING, "docs/a.ipynb", None, "Cell 2.")
FOLDER_NOTE = Finding("numbering", Severity.WARNING, "docs/Labs", None, "Leftover.")
CODE = "function a() {\n  // retuns one\n  return 1;\n}\n\nconst b = a();\n"
HTML = "<html>\n<body>\n<script>alert(1)</script>\n</body>\n</html>\n"


def with_files(tmp_path, findings):
    client, state, desktop, checks = course_page(tmp_path, findings)
    course = state.session.course_dir
    (course / "docs" / "js").mkdir()
    (course / "docs" / "js" / "app.js").write_text(CODE, encoding="utf-8")
    (course / "docs" / "js" / "clean.js").write_text(CODE, encoding="utf-8")
    (course / "docs" / "lab.html").write_text(HTML, encoding="utf-8")
    (course / "docs" / "a.ipynb").write_text('{"cells": []}', encoding="utf-8")
    (course / "docs" / "Labs").mkdir()
    return client, state, desktop, checks


def tree_entry(body, path):
    found = re.search(
        rf'<a [^>]*data-page="{re.escape(path)}"[^>]*>.*?</a>', body, re.DOTALL
    )
    return found and found.group(0)


def test_the_tree_holds_other_files_with_findings_by_their_full_name(tmp_path):
    client, _, _, _ = with_files(tmp_path, [BROKEN, SCRIPT])
    body = html(client.get("/files/"))
    script = tree_entry(body, "docs/js/app.js")
    assert script and "app.js" in text_of(script) and "other" in script
    page = tree_entry(body, "docs/A.md")
    assert page and "A.md" not in text_of(page) and "other" not in page
    assert tree_entry(body, "docs/js/clean.js") is None  # nothing found in it


def test_a_code_file_shows_as_source_with_notes_beside_its_lines(tmp_path):
    client, _, _, _ = with_files(tmp_path, [SCRIPT])
    body = html(client.get("/files/", {"page": "docs/js/app.js"}))
    block = re.search(
        r'<div class="block[^"]*" data-start="1" data-end="5"[^>]*>(.*?)</div>\s*<div class="notes">(.*?)</div>\s*</div>',
        body,
        re.DOTALL,
    )
    assert block, "the first block, lines 1 to 5 (its blank line), with its notes"
    source, notes = block.groups()
    assert "// retuns one" in text_of(source) and "2" in text_of(source)
    assert "Odd word: retuns." in text_of(notes)
    assert "app.js" in text(client.get("/files/", {"page": "docs/js/app.js"}))


def test_a_files_source_is_shown_never_run(tmp_path):
    client, _, _, _ = with_files(tmp_path, [LAB_PAGE])
    body = html(client.get("/files/", {"page": "docs/lab.html"}))
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "<script>alert" not in body
    assert "Lab page note." in text_of(body)


def test_a_notebook_shows_its_notes(tmp_path):
    client, _, _, _ = with_files(tmp_path, [NOTEBOOK])
    shown = text(client.get("/files/", {"page": "docs/a.ipynb"}))
    assert "Cell 2." in shown
    assert "cells" not in shown  # not its JSON


def test_a_folder_with_findings_of_its_own_opens_with_its_notes(tmp_path):
    client, _, _, _ = with_files(tmp_path, [FOLDER_NOTE])
    body = html(client.get("/files/"))
    assert re.search(r'href="/files/\?page=docs(?:%2F|/)Labs[^"]*"', body)
    shown = text(client.get("/files/", {"page": "docs/Labs"}))
    assert "Leftover." in shown and "folder" in shown


def test_a_file_opens_in_the_editor_from_its_header(tmp_path):
    client, state, desktop, _ = with_files(tmp_path, [SCRIPT])
    reader = html(client.get("/files/reader/", {"page": "docs/js/app.js"}))
    assert 'data-act="open-file"' in reader
    client.post("/act/open-file/", {"path": "docs/js/app.js"})
    assert desktop.editors["vscode"].opened == [
        (state.session.course_dir / "docs" / "js" / "app.js", 1)
    ]
    response = client.post("/act/open-file/", {"path": "../elsewhere.md"})
    assert 'class="notice error"' in html(response)


# The filters, in the top bar


def test_the_filters_sit_in_the_top_bar_on_files(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    page = html(client.get("/files/"))
    topbar = re.search(r'<header class="topbar">.*?</header>', page, re.DOTALL).group(0)
    assert 'id="filter-chips"' in topbar and "Errors" in text_of(topbar)
    assert page.count('id="filter-chips"') == 1
    home = html(client.get("/"))
    assert 'id="filter-chips"' not in home  # nothing on Home for them to filter


def test_the_reader_brings_the_filters_counts_up_to_date(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN, SECOND])
    part = html(client.get("/files/reader/", {"page": "docs/A.md"}))
    assert re.search(r'<form [^>]*id="filter-chips"[^>]*hx-swap-oob="true"', part)
    assert "Errors 1" in text_of(part)


def two_checks(tmp_path):
    """A course checked by "links" (BROKEN) and "slow" (SLOW, in docs/B.md)."""
    checks = Checks([BROKEN], slow=[SLOW])
    client, state, _ = web(tmp_path, checks=checks)
    state.choose(Choice(make_course(tmp_path / "course")))
    settled(state)
    return client, state


def test_more_filters_lists_every_check_with_its_count(tmp_path):
    client, _ = two_checks(tmp_path)
    page = html(client.get("/files/"))
    row = page[page.index('id="more-filters"') :]
    row = row[: row.index("</div>")]
    assert f"{LINKS_TITLE} 1" in text_of(row) and f"{SLOW_TITLE} 1" in text_of(row)
    assert "Select all" in text_of(row) and "Deselect all" in text_of(row)
    assert "More filters" in text_of(page)


def check_chip_count(page, check_id):
    found = re.search(
        rf'value="{check_id}"[^>]*>[^<]*<span class="chip-count">(\d+)', page
    )
    return int(found.group(1))


def test_a_check_chip_counts_only_the_severities_shown(tmp_path):
    moved = Finding("links", Severity.INFO, "docs/A.md", 3, "Moved permanently.")
    client, state, _ = web(tmp_path, checks=Checks([BROKEN, moved]))
    state.choose(Choice(make_course(tmp_path / "course")))
    settled(state)
    assert check_chip_count(html(client.get("/files/")), "links") == 1  # no info
    with_info = {"filters": "1", "sev": ["error", "warning", "info"]}
    assert check_chip_count(html(client.get("/files/", with_info)), "links") == 2


def more_filters_open(client):
    page = html(client.get("/files/"))
    row = re.search(r'<div class="more-filters" id="more-filters"[^>]*>', page).group()
    pill = re.search(r"<button[^>]*data-more-filters[^>]*>", page).group()
    return " hidden" not in row, 'aria-expanded="true"' in pill


def test_more_filters_opens_as_it_was_left(tmp_path):
    client, _ = two_checks(tmp_path)
    assert more_filters_open(client) == (False, False)
    client.cookies["more_filters"] = "1"
    assert more_filters_open(client) == (True, True)  # no closed first frame
    client.cookies["more_filters"] = "0"
    assert more_filters_open(client) == (False, False)


def test_a_hidden_check_leaves_every_view_and_is_remembered(tmp_path):
    client, state = two_checks(tmp_path)
    hide_slow = {
        "filters": "1",
        "sev": ["error", "warning"],
        "known": ["links", "slow"],
        "check": "links",
    }
    shown = html(client.get("/files/", {"page": "docs/B.md", **hide_slow}))
    assert "Slow problem." not in text_of(shown)
    assert "1 check hidden" in text_of(shown)
    assert "hide=slow" in shown  # the tree's links keep it hidden
    assert load_config(state.config_path).hidden_checks == {"slow"}
    later = text(client.get("/files/", {"page": "docs/B.md"}))  # a later visit
    assert "Slow problem." not in later
    back = {
        "filters": "1",
        "sev": ["error", "warning"],
        "known": ["links", "slow"],
        "check": ["links", "slow"],
    }
    assert "Slow problem." in text(client.get("/files/", {"page": "docs/B.md", **back}))


# Where Files opens


def test_files_opens_at_the_first_note_in_tree_order(tmp_path):
    more = Finding("links", Severity.WARNING, "docs/B.md", 1, "More on B.")
    client, _, _, _ = course_page(tmp_path, [SECOND, more, BROKEN])
    body = html(client.get("/files/"))
    # B.md has more notes, but A.md comes first in the tree.
    assert re.search(r'<a [^>]*data-page="docs/A.md"[^>]*class="active', body)
    assert 'id="reader" data-line="3"' in body  # BROKEN's line: its first note


def test_a_file_asked_for_opens_where_asked(tmp_path):
    client, _, _, _ = course_page(tmp_path, [SECOND, BROKEN])
    body = html(client.get("/files/", {"page": "docs/B.md"}))
    assert 'id="reader" data-line=""' in body


# The tree's width


def tree_width(client):
    found = re.search(
        r'class="pages-view" style="--tree-width: (\d+)px"', html(client.get("/files/"))
    )
    return found and int(found.group(1))


def test_the_tree_opens_at_the_width_it_was_dragged_to(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert tree_width(client) is None  # the stylesheet's own width
    client.cookies["tree_width"] = "420"
    assert tree_width(client) == 420


@pytest.mark.parametrize("value", ["wide", "40", "99999", ""])
def test_a_width_that_makes_no_sense_is_ignored(tmp_path, value):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    client.cookies["tree_width"] = value
    assert tree_width(client) is None


# Moving note by note across files


def neighbours(client, page, **params):
    """The files with notes before and after `page`, as its reader names them."""
    part = html(client.get("/files/reader/", {"page": page, **params}))
    found = re.search(
        r'id="note-neighbours" data-previous="([^"]*)" data-next="([^"]*)"', part
    )
    assert found, "the reader names its neighbours"
    return found.groups()


def test_the_reader_names_the_files_with_notes_on_either_side_in_tree_order(tmp_path):
    client, _, _, _ = with_files(tmp_path, [BROKEN, SECOND, SCRIPT, FOLDER_NOTE])
    # As the tree lists them: a folder's folders first (its own notes before
    # what is in it), then its files.
    assert neighbours(client, "docs/Labs") == ("", "docs/js/app.js")
    assert neighbours(client, "docs/js/app.js") == ("docs/Labs", "docs/A.md")
    assert neighbours(client, "docs/A.md") == ("docs/js/app.js", "docs/B.md")
    assert neighbours(client, "docs/B.md") == ("docs/A.md", "")  # the course's end


def test_files_whose_notes_are_all_hidden_are_passed_over(tmp_path):
    hint = Finding("links", Severity.INFO, "docs/S.md", 1, "Only a hint.")
    client, _, _, _ = with_files(tmp_path, [BROKEN, hint, SECOND])
    assert neighbours(client, "docs/A.md") == ("", "docs/B.md")  # info hidden
    shown = {"filters": "1", "sev": ["error", "warning", "info"]}
    assert neighbours(client, "docs/A.md", **shown) == ("", "docs/B.md")
    assert neighbours(client, "docs/B.md", **shown) == ("docs/A.md", "docs/S.md")


# Ignoring files and folders

WITH_IGNORED = {"filters": "1", "sev": ["error", "warning"], "ignored": "1"}


def test_the_reader_part_holds_the_file_and_not_the_tree(tmp_path):
    client, _, _, _ = with_files(tmp_path, [BROKEN, SCRIPT])
    part = html(client.get("/files/reader/", {"page": "docs/js/app.js"}))
    assert "Odd word: retuns." in part
    assert 'id="course-tree"' not in part
    # It names the file it shows (app.js reads it: what refreshes, what to keep).
    assert re.findall(r'data-page="([^"]*)"', part) == ["docs/js/app.js"]


def test_every_folders_name_opens_its_view_and_unfolds_it(tmp_path):
    client, _, _, _ = with_files(tmp_path, [SCRIPT])
    body = html(client.get("/files/"))
    summary = re.search(r"<summary[^>]*>.*?</summary>", body, re.DOTALL).group(0)
    assert re.search(
        r'<a class="folder-name[^"]*"[^>]*href="/files/\?page=docs&', summary
    )
    opened = html(client.get("/files/", {"page": "docs/js"}))
    assert re.search(r'<details[^>]*\|docs/js" open>', opened)
    assert "Ignore folder" in opened


def test_a_file_and_a_folder_offer_to_be_ignored(tmp_path):
    client, _, _, _ = with_files(tmp_path, [SCRIPT, FOLDER_NOTE])
    page = html(client.get("/files/reader/", {"page": "docs/js/app.js"}))
    assert 'data-act="ignore-path"' in page and "Ignore file" in page
    folder = html(client.get("/files/reader/", {"page": "docs/Labs"}))
    assert "Ignore folder" in folder


def test_an_ignored_folder_leaves_the_tree_unless_ignored_ones_are_shown(tmp_path):
    client, state, _, _ = with_files(tmp_path, [BROKEN, SCRIPT])
    response = client.post("/act/ignore-path/", {"path": "docs/js", "reason": "jQuery"})
    assert "findings-changed" in triggers(response)
    assert state.session.ignored_path("docs/js/app.js").reason == "jQuery"
    body = html(client.get("/files/"))
    assert tree_entry(body, "docs/js/app.js") is None
    assert tree_entry(body, "docs/A.md")  # the rest is still there
    shown = html(client.get("/files/", WITH_IGNORED))
    # The folder comes back, tagged, opening to say why; nothing in it was
    # read, so its files have nothing to show.
    assert re.search(
        r'class="own ignored-tag[^"]*" href="/files/\?page=docs(?:%2F|/)js', shown
    )
    assert tree_entry(shown, "docs/js/app.js") is None
    assert "Ignored 1" in text_of(shown)  # the chip counts it


def test_an_ignored_file_says_why_and_can_be_checked_again(tmp_path):
    client, state, _, checks = with_files(tmp_path, [SCRIPT])
    client.post("/act/ignore-path/", {"path": "docs/js", "reason": "jQuery"})
    shown = text(client.get("/files/", {"page": "docs/js/app.js", **WITH_IGNORED}))
    assert "Ignored" in shown and "jQuery" in shown and "docs/js" in shown
    assert "Stop ignoring" in shown
    assert "Ignore file" not in shown
    client.post("/act/unignore-path/", {"path": "docs/js"})
    settled(state)
    assert state.session.path_ignores() == []
    assert checks.skipped[-1] == ()


def test_only_the_courses_own_paths_can_be_ignored(tmp_path):
    client, _, _, _ = with_files(tmp_path, [SCRIPT])
    response = client.post("/act/ignore-path/", {"path": "../elsewhere"})
    assert 'class="notice error"' in html(response)


# Every course in Pages


def test_the_open_courses_tree_catches_up_with_its_check(tmp_path):
    checks = Checks([], slow=[SECOND])  # SECOND is found only once the gate opens
    checks.gate.clear()
    client, state, _ = web(tmp_path, checks=checks)
    state.choose(Choice(make_course(tmp_path / "course")))
    page = html(client.get("/files/", {"page": "docs/B.md"}))
    tree = re.search(r'<div id="course-tree"[^>]*>', page)
    assert tree and "findings-changed" in tree.group(0)  # it fetches itself again
    assert "tone-warning" not in html(client.get("/files/tree/", {"page": "docs/B.md"}))
    checks.gate.set()
    settled(state)
    after = html(client.get("/files/tree/", {"page": "docs/B.md"}))
    assert re.search(r'data-page="docs/B.md"[^>]*>.*?class="n tone-warning">1<', after)


def test_folders_keep_a_name_for_staying_unfolded(tmp_path):
    client, _, _, _ = course_page(tmp_path, [BROKEN])
    assert 'data-fold="' in html(client.get("/files/"))


def with_other_course(tmp_path):
    """A client on `course` (checked as BROKEN), with `other` on the list too
    (checked as SECOND), and both checked."""
    client, state, _ = web(
        tmp_path,
        checks=Checks([BROKEN]),
        course_checks=FakeCourse(links=[SECOND]).checks(),
    )
    other = make_course(tmp_path / "other")
    course = make_course(tmp_path / "course")
    state.choose(Choice(other))
    state.choose(Choice(course))
    settled(state)
    state.other_courses()  # its first check
    settled(state)
    return client, state, course, other


def course_block(page, folder):
    """The tree's part for one other course."""
    found = re.search(
        rf'<details class="course"[^>]*data-course="{re.escape(str(folder))}".*?</details>\s*(?=<details class="course"|</div>)',
        page,
        re.DOTALL,
    )
    assert found, f"no tree part for {folder}"
    return found.group(0)


def test_pages_shows_every_course_with_its_counts(tmp_path):
    client, state, course, other = with_other_course(tmp_path)
    page = html(client.get("/files/"))
    current = re.search(
        r'<details class="course current"[^>]* open>\s*<summary[^>]*>(.*?)</summary>',
        page,
        re.DOTALL,
    )
    assert current and course.name in current.group(1)  # the open one, unfolded
    block = course_block(page, other)
    assert "other" in block
    assert "docs/B.md" in block  # its pages, with SECOND's
    assert re.search(r'class="n tone-warning">1<', block)
    settled(state)


def test_a_page_of_another_course_opens_that_course(tmp_path):
    client, state, _, other = with_other_course(tmp_path)
    page = client.get("/files/", {"course": str(other), "page": "docs/B.md"})
    assert page.status_code == 200
    assert state.session.course_dir == other
    assert "B" in text(page)
    settled(state)


def test_a_course_not_on_the_list_is_never_opened(tmp_path):
    client, state, course, _ = with_other_course(tmp_path)
    elsewhere = make_course(tmp_path / "elsewhere")
    client.get("/files/", {"course": str(elsewhere)})
    assert state.session.course_dir == course
    settled(state)


def test_the_other_courses_part_is_sent_again_only_when_it_changed(tmp_path):
    client, state, _, other = with_other_course(tmp_path)
    version = state.other_courses_version()
    part = client.get("/files/courses/", {"v": version})
    assert part.status_code == 200
    assert str(other) in html(part)
    assert "every 1s" not in html(part)  # nothing is being checked: no polling
    settled(state)


# The course's own images

PNG = b"\x89PNG\r\n\x1a\n"  # enough of a PNG for a browser to know it


def with_image(tmp_path):
    client, state, _, _ = course_page(tmp_path, [BROKEN])
    images = state.session.course_dir / "docs" / "Images"
    images.mkdir()
    (images / "a.png").write_bytes(PNG)
    return client, state


def test_a_pages_images_are_served_from_the_course(tmp_path):
    client, state = with_image(tmp_path)
    (state.session.course_dir / "docs" / "A.md").write_text(
        "# A\n\n![a](Images/a.png)\n", encoding="utf-8"
    )
    page = html(client.get("/files/", {"page": "docs/A.md"}))
    assert 'src="/course-file/docs/Images/a.png"' in page
    image = client.get("/course-file/docs/Images/a.png")
    assert image.status_code == 200
    assert b"".join(image.streaming_content) == PNG
    assert image["Content-Type"] == "image/png"


def test_a_course_file_can_run_nothing(tmp_path):
    client, _ = with_image(tmp_path)
    image = client.get("/course-file/docs/Images/a.png")
    assert "sandbox" in image["Content-Security-Policy"]
    assert image["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    ["docs/A.md", "docs/Images/missing.png", "docs/../../outside.png"],
    ids=["not an image", "missing", "outside the course"],
)
def test_only_the_courses_own_images_are_served(tmp_path, path):
    client, _ = with_image(tmp_path)
    (tmp_path / "outside.png").write_bytes(PNG)
    assert client.get(f"/course-file/{path}").status_code == 404


def test_no_course_files_without_a_course(tmp_path):
    client, _, _ = web(tmp_path)
    assert client.get("/course-file/docs/Images/a.png").status_code == 404


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
