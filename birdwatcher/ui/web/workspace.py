"""
The web app's main views: Home (what is left, quick wins, by check, the
worst pages) and Files (the course's Markdown pages rendered as readers see
them, its other files with findings as source, each note beside its block,
and the other courses on the list). They act through the actions (/act/...,
ui/web/actions.py), which ask the page to fetch its parts again (the
findings-changed event).

Addresses: / and /home/part/; /files/ and /files/reader/ (page= a file or
folder of the course, line= a line to show, course= a course on the list to
open first); /files/tree/ and /files/courses/ (the tree's parts, fetched
again); /course-file/PATH (the course's images); /act/fix-check/ (POST,
check=) fixes a check's fixable findings.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from collections import Counter
from http import HTTPStatus
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode

from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from birdwatcher.checks.spelling import word_of
from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.ai import AiError
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.course import published_page_url
from birdwatcher.core.findings import Severity
from birdwatcher.core.ignores import covering
from birdwatcher.session.app import Choice
from birdwatcher.session.course import ERROR, WARNING, Notice
from birdwatcher.session.pages import course_pages, page_blocks, source_blocks
from birdwatcher.session.rows import FIXED, IGNORED, OPEN
from birdwatcher.session.view import overview, problem_span
from birdwatcher.ui.web.actions import (
    FILTERS_MARK,
    SEVERITY_NAMES,
    answer,
    filter_query,
    filters_from,
)
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.render import (
    fixed_lines,
    marked_line,
    render_page,
    render_source,
)
from birdwatcher.ui.web.site import app_state

# The colours of notes, blocks, pages and the minimap, the most pressing first:
# a block or page takes the tone of its most pressing note.
TONES = ("error", "warning", "info", FIXED, IGNORED)
OPEN_DEPTH = 2  # folder levels of the files tree open at first
# The files tree's width as last dragged (app.js sets the cookie), in pixels.
TREE_WIDTH_COOKIE = "tree_width"
TREE_WIDTHS = range(180, 1201)
# Whether the More filters row was left open ("1"; app.js sets the cookie).
MORE_FILTERS_COOKIE = "more_filters"
# How the reader shows a path: a Markdown page rendered, a text file as source,
# only the notes of a file it cannot show (a notebook, a picture), a folder's
# own notes, or a path that is not in the course.
PAGE, SOURCE, NOTES_ONLY, FOLDER, MISSING = (
    "page",
    "source",
    "notes",
    "folder",
    "missing",
)
# The course files Files serves (render.render_page), by extension.
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
}
# Nothing in a served file may run, even opened by itself (an SVG can hold
# scripts); its own styles may apply.
COURSE_FILE_POLICY = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def _no_course():
    return redirect("setup")


def _key(row):
    return f"{row.finding.id}.{row.state}"


def _line_text(session, finding, cache=None):
    """A finding's line from its file ("" when there is none)."""
    if finding.line is None:
        return ""
    cache = {} if cache is None else cache
    if finding.path not in cache:
        file = session.course_dir / finding.path
        try:
            cache[finding.path] = file.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            cache[finding.path] = []
    lines = cache[finding.path]
    return lines[finding.line - 1] if finding.line <= len(lines) else ""


def tone_of(row):
    """A row's tone (see TONES): its severity while open, else fixed or ignored."""
    return row.finding.severity.value if row.is_open else row.state


def worst(tones):
    """The first of some tones in TONES order ("" when there are none)."""
    present = set(tones)
    return next((tone for tone in TONES if tone in present), "")


def finding_item(state, row, cache=None):
    """What a card or a note shows about a finding (open, fixed or ignored)."""
    session = state.session
    finding = row.finding
    cache = {} if cache is None else cache
    text = _line_text(session, finding, cache)  # reads the file into cache
    lines = cache.get(finding.path, [])
    fixed = fixed_lines(lines, finding) if finding.line is not None else None
    verdict = session.verdict(finding) if row.is_open else None
    return {
        "row": row,
        "key": _key(row),
        "finding": finding,
        "severity": finding.severity.value,
        "tone": tone_of(row),
        "label": row.label,
        "is_fixed": row.state == FIXED,
        "is_ignored": row.state == IGNORED,
        "title": session.check_titles().get(finding.check, finding.check),
        "where": "whole file" if finding.line is None else f"line {finding.line}",
        "line": marked_line(text, problem_span(text, finding))
        if text and not fixed
        else "",
        "fixed": fixed,
        "verdict": verdict,
        "keep": verdict is not None and verdict.kind == KEEP,
        "can_fix": row.is_open and finding.fix is not None,
        "can_add_word": row.is_open and word_of(finding) is not None,
        "can_ask": session.can_ask(row) and session.status().asking is None,
        "is_page": finding.path.lower().endswith(".md"),
    }


# Home


def _pages_for_check(rows, check_id, shown, fixable_only=False):
    """
    Where Files shows a check's open findings best: the page with the most
    of them (those the shown severities show, when there are any), at the
    first. A check whose findings are all hidden turns their severity on.
    """
    found = [
        row.finding
        for row in rows
        if row.finding.check == check_id and (row.finding.fix or not fixable_only)
    ]
    visible = [finding for finding in found if finding.severity in shown]
    chosen = visible or found
    if not chosen:
        return "/files/"
    per_page = Counter(finding.path for finding in chosen)
    page = min(per_page, key=lambda path: (-per_page[path], path))
    lines = [f.line for f in chosen if f.path == page and f.line is not None]
    values = [("page", page)] + ([("line", min(lines))] if lines else [])
    if not visible:
        wanted = shown | {finding.severity for finding in chosen}
        values = [
            (FILTERS_MARK, "1"),
            *[("sev", level.value) for level in Severity if level in wanted],
            ("fixed", "1"),  # as Files shows them unless told otherwise
            *values,
        ]
    return "/files/?" + urlencode(values)


def _home_context(state):
    summary = overview(state.session)
    open_rows = [row for row in state.session.rows() if row.is_open]
    shown = state.config.shown_severities if state.config else DEFAULT_SHOWN_SEVERITIES
    counts = summary.counts
    total = sum(counts.values()) or 1
    return {
        "summary": summary,
        "bars": [
            {
                "severity": severity.value,
                "count": counts[severity],
                "share": 100 * counts[severity] / total,
            }
            for severity in Severity
        ],
        "checks": [
            {
                "check": check,
                "bars": _bars(check.counts),
                "errors": check.counts[Severity.ERROR],
                "href": _pages_for_check(open_rows, check.id, shown),
            }
            for check in summary.checks
        ],
        "wins": [
            {
                "check": check,
                "example": check.fixable[0],
                "href": _pages_for_check(open_rows, check.id, shown, True),
            }
            for check in summary.quick_wins
        ],
        "pages": [
            {
                "page": page,
                "name": Path(page.path).name,
                "folder": str(Path(page.path).parent.as_posix()),
                "bars": _bars(
                    {
                        Severity.ERROR: page.errors,
                        Severity.WARNING: page.warnings,
                        Severity.INFO: 0,
                    }
                ),
                "total": page.errors + page.warnings,
            }
            for page in summary.pages
        ],
    }


def _bars(counts):
    total = sum(counts.values()) or 1
    return [
        {"severity": severity.value, "share": 100 * counts.get(severity, 0) / total}
        for severity in Severity
    ]


def home(request):
    """Home: what is left to do in the course."""
    state = app_state()
    if state.session is None:
        return _no_course()
    context = _home_context(state)
    context.update({"rail": "home", "notices": take_notices()})
    return render(request, "web/home.html", context)


def home_part(request):
    """Home's content, fetched again when the findings change."""
    state = app_state()
    if state.session is None:
        return _no_course()
    return render(request, "web/_home.html", _home_context(state))


@require_POST
def act_fix_check(request):
    """Fix every fixable open finding of a check (check=)."""
    state = app_state()
    check_id = request.POST.get("check", "")
    check = next((c for c in overview(state.session).checks if c.id == check_id), None)
    if check is None or not check.fixable:
        return answer(
            request, [Notice("There is nothing in that check to fix now.", ERROR)]
        )
    report = state.session.fix_all([f.id for f in check.fixable])
    text = f"Fixed {report.fixed} of {report.total}."
    if report.failures:
        text += f" {len(report.failures)} could not be fixed (their lines changed)."
    notice = Notice(text, WARNING if report.failures else "info")
    return answer(request, [notice], started=True)


# Files


def _tree_files(course_dir, found, path_ignores=(), show_ignored=False):
    """
    What the tree shows: the site's Markdown pages and every other file with
    findings, in path order, and apart from them the folders with findings
    of their own. Ignored files and folders (core.ignores.PathIgnore) and
    what is in them are left out, unless they are shown, when the ignored
    paths themselves are added.

    Args:
        course_dir (Path): The course folder.
        found (Iterable[str]): The paths with findings, in any state.
        path_ignores (Sequence[PathIgnore]): The course's path ignores.
        show_ignored (bool): Whether ignored paths are shown.

    Returns:
        tuple[list[str], set[str]]: The files, and the folders.
    """
    course_dir = Path(course_dir)
    files, folders = set(course_pages(course_dir)), set()
    paths = set(found)
    if show_ignored:
        paths.update(ignore.path for ignore in path_ignores)
    for path in paths:
        (folders if (course_dir / path).is_dir() else files).add(path)
    if not show_ignored:
        files = {f for f in files if covering(f, path_ignores) is None}
        folders = {f for f in folders if covering(f, path_ignores) is None}
    return sorted(files), folders


def _file_tree(course_dir, found, counts, tones, current, path_ignores, filters):
    """The tree of a course's files (_tree_files, then _tree), as the filters
    show it."""
    files, folders = _tree_files(course_dir, found, path_ignores, filters.show_ignored)
    return _tree(files, counts, tones, current, folders, path_ignores)


def _in_tree_order(course_dir, paths):
    """
    Paths in the order the tree lists them: in each folder its folders first
    (a folder's notes about itself before what is in it), then its files,
    each by name.

    Args:
        course_dir (Path): The course folder.
        paths (Iterable[str]): Files and folders of the course.

    Returns:
        list[str]: The paths, in that order.
    """
    course_dir = Path(course_dir)

    def place(path):
        parts = path.split("/")
        last = 0 if (course_dir / path).is_dir() else 1
        return [(0, part) for part in parts[:-1]] + [(last, parts[-1])]

    return sorted(paths, key=place)


def _neighbours(course_dir, page, counts):
    """The files (or folders) with notes shown just before and after a page,
    in tree order: ("", "") at the course's ends."""
    order = _in_tree_order(course_dir, {*(p for p, n in counts.items() if n), page})
    at = order.index(page)
    previous = order[at - 1] if at > 0 else ""
    following = order[at + 1] if at + 1 < len(order) else ""
    return previous, following


def _is_page(path):
    return path.lower().endswith(".md")


def _shown_name(path):
    """A file's name in the tree and the reader: a page's without ".md"."""
    name = PurePosixPath(path).name
    return name[: -len(".md")] if _is_page(name) else name


def _tree(files, counts, tones, current, folders=(), path_ignores=()):
    """The files as nested folders: {"name", "path", "folders", "files",
    "total", "own", "tone", "current", "ignored", "ignored_here"}; a folder's
    own count and tone are its findings about itself (those in `folders`);
    "ignored" marks a file or folder a path ignore covers, "ignored_here" the
    folder that is ignored itself."""
    ignored_paths = {ignore.path for ignore in path_ignores}

    def folder_node(path):
        return {
            "name": PurePosixPath(path).name,
            "path": path,
            "folders": {},
            "files": [],
            "total": 0,
        }

    root = folder_node("")

    def folder_at(parts):
        node = root
        for depth, part in enumerate(parts):
            path = "/".join(parts[: depth + 1])
            node = node["folders"].setdefault(part, folder_node(path))
        return node

    for path in folders:
        folder_at(path.split("/"))
    for path in files:
        parts = path.split("/")
        folder_at(parts[:-1])["files"].append(
            {
                "path": path,
                "name": _shown_name(path),
                "other": not _is_page(path),
                "count": counts.get(path, 0),
                "tone": tones.get(path, ""),
                "current": path == current,
                "ignored": covering(path, path_ignores) is not None,
            }
        )

    def finish(node, depth):
        folders = [
            finish(child, depth + 1) for _, child in sorted(node["folders"].items())
        ]
        node["folders"] = folders
        node["own"] = counts.get(node["path"], 0) if node["path"] else 0
        node["tone"] = tones.get(node["path"], "")
        node["current"] = bool(node["path"]) and node["path"] == current
        node["ignored"] = (
            bool(node["path"]) and covering(node["path"], path_ignores) is not None
        )
        node["ignored_here"] = node["path"] in ignored_paths
        node["total"] = (
            node["own"]
            + sum(f["count"] for f in node["files"])
            + sum(f["total"] for f in folders)
        )
        node["has_current"] = (
            node["current"]
            or any(f["current"] for f in node["files"])
            or any(f["has_current"] for f in folders)
        )
        node["open"] = depth < OPEN_DEPTH or node["has_current"]
        return node

    return finish(root, 0)


def _others_context(state, filters, refresh=True):
    """The tree's parts for the other courses on the list, counted with the
    same filters as the open course's (see AppState.other_courses, which
    `refresh` is passed on to)."""
    others = []
    for other in state.other_courses(refresh):
        node = {
            "name": other.name,
            "path": str(other.course_dir),
            "demo": other.demo,
            "problem": other.problem,
            "pending": other.snapshot is None and other.problem is None,
            "tree": None,
        }
        if other.snapshot is not None:
            counts, tones = {}, {}
            for item in other.snapshot.findings:
                finding = item.finding
                if (
                    finding.severity not in filters.severities
                    or finding.check in filters.hidden_checks
                    or (item.ignore is not None and not filters.show_ignored)
                ):
                    continue
                tone = IGNORED if item.ignore is not None else finding.severity.value
                counts[finding.path] = counts.get(finding.path, 0) + 1
                tones[finding.path] = worst([tones.get(finding.path, ""), tone])
            tree = _file_tree(
                other.course_dir,
                (item.finding.path for item in other.snapshot.findings),
                counts,
                tones,
                None,
                other.snapshot.path_ignores,
                filters,
            )
            node.update(tree=tree, total=tree["total"], tone=worst(tones.values()))
        others.append(node)
    return {
        "others": others,
        "others_busy": state.other_courses_busy(),
        "others_version": state.other_courses_version(),
    }


def other_courses(request):
    """
    The Files tree's other courses (polled while they are being checked):
    no content (204) while they are still being checked and nothing changed
    since version `v`; otherwise their part of the tree.
    """
    state = app_state()
    if state.session is None:
        return _no_course()
    version = request.GET.get("v", "")
    if state.other_courses_busy() and version == str(state.other_courses_version()):
        return HttpResponse(status=HTTPStatus.NO_CONTENT)
    filters = filters_from(request.GET, state)
    context = {
        "query": filter_query(filters),
        # Polling only reads: showing Files is what has the courses checked.
        **_others_context(state, filters, refresh=False),
    }
    return render(request, "web/_other_courses.html", context)


def _open_listed_course(state, folder):
    """Open a course on the list (as the setup page's list does), when it is
    on the list and not open already."""
    config = state.config
    if config is None or not folder:
        return
    wanted = Path(folder).resolve()
    if wanted == Path(config.course_dir).resolve():
        return
    if not any(Path(listed).resolve() == wanted for listed in config.recent):
        return
    state.choose(
        Choice(
            wanted,
            config.editor,
            config.theme,
            config.ai_provider,
            config.ai_model,
            config.ai_url,
        )
    )


def _notes(session, filters):
    """The open course's rows, the ones the filters show, and their count
    and worst tone per page."""
    rows = session.rows()
    wanted = {OPEN: True, FIXED: filters.show_fixed, IGNORED: filters.show_ignored}
    notes = [
        row
        for row in rows
        if wanted[row.state]
        and row.finding.severity in filters.severities
        and row.finding.check not in filters.hidden_checks
    ]
    counts, tones = {}, {}
    for row in notes:
        path = row.finding.path
        counts[path] = counts.get(path, 0) + 1
        tones[path] = worst([tones.get(path, ""), tone_of(row)])
    return rows, notes, counts, tones


def course_tree(request):
    """The open course's part of the Files tree, fetched again whenever the
    findings change (page= marks the page shown)."""
    state = app_state()
    if state.session is None:
        return _no_course()
    filters = filters_from(request.GET, state)
    rows, _, counts, tones = _notes(state.session, filters)
    page = request.GET.get("page", "")
    tree = _file_tree(
        state.session.course_dir,
        (row.finding.path for row in rows),
        counts,
        tones,
        page,
        state.session.path_ignores(),
        filters,
    )
    return render(
        request,
        "web/_course_tree.html",
        {
            "tree": tree,
            "page": page,
            "query": filter_query(filters),
            **_course_naming(state),
        },
    )


def _course_naming(state):
    course_dir = state.session.course_dir
    return {
        "course_name": course_dir.name or str(course_dir),
        "course_path": str(course_dir),
        "has_others": bool(state.other_courses(refresh=False)),
    }


def _reader_context(state, params, with_tree=False):
    """The reader's context (a file or folder and its notes); with_tree adds
    the tree and the other courses, for the whole page."""
    session = state.session
    filters = filters_from(params, state)
    rows, notes, counts, tones = _notes(session, filters)
    path_ignores = session.path_ignores()
    page = params.get("page", "")
    line = params.get("line", "")
    chosen = not page
    if with_tree or chosen:
        files, folders = _tree_files(
            session.course_dir,
            (row.finding.path for row in rows),
            path_ignores,
            filters.show_ignored,
        )
    if chosen:
        # The first file with notes as the tree lists them (where stepping
        # through the notes starts), or the first file when none has any.
        noted = [p for p in [*files, *folders] if counts.get(p)]
        order = _in_tree_order(session.course_dir, noted) or files
        page = order[0] if order else ""
    mine = sorted(
        (row for row in notes if row.finding.path == page),
        key=lambda row: (row.finding.line or 0, row.finding.check),
    )
    if chosen and mine and mine[0].finding.line is not None:
        line = str(mine[0].finding.line)  # land on its first note
    cache = {}
    items = [finding_item(state, row, cache) for row in mine]
    _add_alike(session, page, rows, items)
    kind, blocks, shown = _shown_as(session.course_dir, page)
    open_rows = [row for row in rows if row.is_open]
    context = {
        "page": page,
        "kind": kind,
        "page_name": _shown_name(page) if page else "",
        "folder": PurePosixPath(page).parent.as_posix() if page else "",
        "filters": filters,
        "query": filter_query(filters),
        "chips": [
            {
                "value": severity.value,
                "name": SEVERITY_NAMES[severity],
                "count": sum(1 for r in open_rows if r.finding.severity == severity),
                "checked": severity in filters.severities,
            }
            for severity in Severity
        ],
        **_check_chips(session, open_rows, filters),
        "fixed_count": sum(1 for row in rows if row.state == FIXED),
        "ignored_count": sum(1 for row in rows if row.state == IGNORED)
        + len(path_ignores),
        "ignored": session.ignored_path(page) if page else None,
        "line": line,
        "site_url": published_page_url(session.course_dir, page)
        if kind == PAGE
        else None,
        "notes": items,
        "neighbours": _neighbours(session.course_dir, page, counts) if page else None,
        "missing": kind == MISSING,
        **_ask_context(state, page),
    }
    if with_tree:
        context.update(
            tree=_tree(files, counts, tones, page, folders, path_ignores),
            **_others_context(state, filters),
            **_course_naming(state),
        )
    if blocks is None:
        context["rows"] = None
        return context
    beside = {item["key"]: _block_for(blocks, item["finding"].line) for item in items}
    rows = []
    for index, (block, html) in enumerate(zip(blocks, shown, strict=True)):
        here = [item for item in items if beside[item["key"]] == index]
        rows.append(
            {
                "block": block,
                "html": html,
                "notes": here,
                "tone": worst(item["tone"] for item in here),
            }
        )
    context["rows"] = rows
    context["loose"] = [item for item in items if beside[item["key"]] is None]
    return context


def _block_for(blocks, line):
    """The index of the block a note on `line` shows beside: the block holding
    the line, else the nearest one above it (a blank line between blocks);
    None for no line or a line above every block (front matter)."""
    if line is None:
        return None
    above = None
    for index, block in enumerate(blocks):
        if block.start > line:
            break
        above = index
    return above


def _add_alike(session, page, rows, items):
    """Tell each note about the findings like it in the file (session.alike):
    item["alike"] = {"count", "lines", "fixable"}."""
    alike = session.alike(page) if page else {}
    if not alike:
        return
    found = {row.finding.id: row.finding for row in rows if row.is_open}
    for item in items:
        ids = alike.get(item["finding"].id) if item["row"].is_open else None
        if ids:
            group = [found[i] for i in ids if i in found]
            item["alike"] = {
                "count": len(group),
                "lines": sorted({f.line for f in group if f.line is not None}),
                "fixable": sum(1 for f in group if f.fix is not None),
            }


def _shown_as(course_dir, path):
    """How the reader shows a path: its kind (PAGE, SOURCE, NOTES_ONLY,
    FOLDER, MISSING, or "" for none), its blocks (None unless a page or
    source) and their HTML."""
    if not path:
        return "", None, None
    root = Path(course_dir).resolve()
    target = (root / path).resolve()
    if target == root or not target.is_relative_to(root):
        return MISSING, None, None
    if target.is_dir():
        return FOLDER, None, None
    blocks = page_blocks(course_dir, path)
    if blocks is not None:
        return PAGE, blocks, render_page(blocks, path)
    blocks = source_blocks(course_dir, path)
    if blocks is not None:
        return SOURCE, blocks, render_source(blocks)
    return (NOTES_ONLY if target.is_file() else MISSING), None, None


def _check_chips(session, open_rows, filters):
    """The More filters row: a chip per check (its open findings at the
    severities shown, whether shown), and how many of them are hidden."""
    counts = {}
    for row in open_rows:
        if row.finding.severity in filters.severities:
            counts[row.finding.check] = counts.get(row.finding.check, 0) + 1
    chips = [
        {
            "id": check_id,
            "title": title,
            "count": counts.get(check_id, 0),
            "shown": check_id not in filters.hidden_checks,
        }
        for check_id, title in session.check_titles().items()
    ]
    return {
        "check_chips": chips,
        "hidden_count": sum(1 for chip in chips if not chip["shown"]),
    }


def _ask_context(state, page):
    """What asking the AI about a page's spelling errors would take: the
    errors without a verdict, and the estimate and model (or why the AI
    cannot be asked) when there are any."""
    session = state.session
    unasked = session.unasked(page) if page and session.status().asking is None else []
    context = {"unasked": len(unasked)}
    if unasked:
        context["estimate"] = session.estimate(unasked)
        try:
            context["model"] = state.ai_connection().model
        except AiError as error:
            context["ai_problem"] = str(error)
    return context


def course_file(request, path):
    """
    An image from the open course's files, for the pages Files shows (see
    render.render_page). Only images inside the course folder are served
    (anything else is not found), never cached, and with a policy that lets
    nothing in them run (an SVG can hold scripts).

    Args:
        path (str): The image's path in the course ("docs/Images/a.png").
    """
    state = app_state()
    if state is None or state.session is None:
        raise Http404
    root = state.session.course_dir.resolve()
    file = (root / path).resolve()
    kind = IMAGE_TYPES.get(file.suffix.lower())
    if kind is None or not file.is_relative_to(root) or not file.is_file():
        raise Http404
    response = FileResponse(file.open("rb"), content_type=kind)
    response["Content-Security-Policy"] = COURSE_FILE_POLICY
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "no-cache"  # a changed image shows at once
    return response


def files(request):
    """Files: the course as readers see it, with its notes, and the other
    courses on the list in its tree; course= (a folder on the list) opens
    that course first."""
    state = app_state()
    _open_listed_course(state, request.GET.get("course"))
    if state.session is None:
        return _no_course()
    context = _reader_context(state, request.GET, with_tree=True)
    context.update(
        {
            "rail": "files",
            "notices": take_notices(),
            "tree_width": _tree_width(request),
            "more_filters_open": _more_filters_open(request),
        }
    )
    return render(request, "web/files.html", context)


def _tree_width(request):
    """The tree's width from its cookie, or None for the stylesheet's."""
    value = request.COOKIES.get(TREE_WIDTH_COOKIE, "")
    width = int(value) if value.isdigit() else None
    return width if width in TREE_WIDTHS else None


def _more_filters_open(request):
    """Whether the More filters row opens open, as it was left."""
    return request.COOKIES.get(MORE_FILTERS_COOKIE) == "1"


def reader(request):
    """A file or folder and its notes: fetched when a file is chosen in the
    tree, and again when the findings change."""
    state = app_state()
    if state.session is None:
        return _no_course()
    context = _reader_context(state, request.GET)
    # The filters sit in the top bar: their counts come along, out of band.
    context["chips_oob"] = True
    context["more_filters_open"] = _more_filters_open(request)
    return render(request, "web/_reader.html", context)
