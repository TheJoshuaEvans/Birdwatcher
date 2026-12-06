"""
The web app's main views: Home (what is left, quick wins, by check, the
worst pages), Review (one finding at a time, in a queue) and Pages (the
course's pages rendered as readers see them, with each note beside its
block). They act through the findings page's actions (/act/...), which ask
the page to fetch its parts again (the findings-changed event).

Addresses: / and /home/part/; /review/ and /review/card/ (check= keeps to
one check, of every severity; fixable=1 keeps to findings with a fix;
skip= is a comma-separated list of finding ids to put last); /pages/ and
/pages/reader/ (page= the page, info=1 shows info notes, line= a line to
show); /act/fix-check/ (POST, check=) fixes a check's fixable findings.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from collections import Counter
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlencode

from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from birdwatcher.checks.spelling import word_of
from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.course import published_page_url
from birdwatcher.core.findings import Severity
from birdwatcher.session.app import Choice
from birdwatcher.session.course import ERROR, WARNING, Notice
from birdwatcher.session.pages import course_pages, page_blocks
from birdwatcher.session.rows import FIXED, IGNORED, OPEN
from birdwatcher.session.view import overview, problem_span, review_queue
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.findings import (
    FILTERS_MARK,
    SEVERITY_NAMES,
    answer,
    filter_query,
    filters_from,
)
from birdwatcher.ui.web.render import fixed_lines, marked_line, render_page
from birdwatcher.ui.web.site import app_state

UP_NEXT = 4  # findings shown after the review's card
# The colours of notes, blocks, pages and the minimap, the most pressing first:
# a block or page takes the tone of its most pressing note.
TONES = ("error", "warning", "info", FIXED, IGNORED)
CARD_CONTEXT = 2  # lines shown above and below a review card's line
OPEN_DEPTH = 2  # folder levels of the pages tree open at first
# The course files Pages serves (render.render_page), by extension.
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
    text = _line_text(session, finding, cache)
    fixed = fixed_lines(text, finding) if text else None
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
    Where Pages shows a check's open findings best: the page with the most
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
        return "/pages/"
    per_page = Counter(finding.path for finding in chosen)
    page = min(per_page, key=lambda path: (-per_page[path], path))
    lines = [f.line for f in chosen if f.path == page and f.line is not None]
    values = [("page", page)] + ([("line", min(lines))] if lines else [])
    if not visible:
        wanted = shown | {finding.severity for finding in chosen}
        values = [
            (FILTERS_MARK, "1"),
            *[("sev", level.value) for level in Severity if level in wanted],
            ("fixed", "1"),  # as Pages shows them unless told otherwise
            *values,
        ]
    return "/pages/?" + urlencode(values)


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
    report = state.session.fix_all(
        [f.id for f in check.fixable], ("check", check.title)
    )
    text = f"Fixed {report.fixed} of {report.total}."
    if report.failures:
        text += f" {len(report.failures)} could not be fixed (their lines changed)."
    notice = Notice(text, WARNING if report.failures else "info")
    return answer(request, [notice], started=True)


# Review


def _review_context(state, params):
    session = state.session
    check = params.get("check") or None
    fixable_only = params.get("fixable") == "1"
    skipped = [item for item in params.get("skip", "").split(",") if item]
    queue = review_queue(session, check, fixable_only)
    queue = [r for r in queue if r.finding.id not in skipped] + [
        r for r in queue if r.finding.id in skipped
    ]

    def in_scope(row):
        finding = row.finding
        if check and finding.check != check:
            return False
        if not check and finding.severity == Severity.INFO:
            return False
        return finding.fix is not None or not fixable_only

    scope_ids = {row.finding.id for row in session.rows() if in_scope(row)}
    open_ids = {row.finding.id for row in queue}
    titles = session.check_titles()
    per_check = {}
    for row in session.rows():
        if row.is_open:
            per_check[row.finding.check] = per_check.get(row.finding.check, 0) + 1
    cache = {}
    return {
        "check": check or "",
        "fixable_only": fixable_only,
        "skip": ",".join(skipped),
        "title": titles.get(check, check) if check else "Everything that needs a look",
        "card": finding_item(state, queue[0], cache) if queue else None,
        "excerpt": _excerpt(session, queue[0].finding) if queue else [],
        "next": [finding_item(state, row, cache) for row in queue[1 : 1 + UP_NEXT]],
        "left": len(queue),
        "done": len(scope_ids - open_ids),
        "progress": 100 * len(scope_ids - open_ids) / len(scope_ids)
        if scope_ids
        else 100,
        "pills": [
            {"id": check_id, "title": titles.get(check_id, check_id), "count": count}
            for check_id, count in per_check.items()
        ],
    }


def _excerpt(session, finding):
    """The lines around a finding, the finding's own line left for the card."""
    excerpt = session.excerpt(finding)
    if excerpt is None:
        return []
    return [
        {
            "number": excerpt.first + index,
            "text": text,
            "current": excerpt.first + index == excerpt.line,
        }
        for index, text in enumerate(excerpt.lines)
        if abs(excerpt.first + index - excerpt.line) <= CARD_CONTEXT
    ]


def review(request):
    """Review: the findings one at a time."""
    state = app_state()
    if state.session is None:
        return _no_course()
    context = _review_context(state, request.GET)
    context.update({"rail": "review", "notices": take_notices()})
    return render(request, "web/review.html", context)


def review_card(request):
    """Review's card, progress and what is next, fetched after each action."""
    state = app_state()
    if state.session is None:
        return _no_course()
    return render(request, "web/_review.html", _review_context(state, request.GET))


# Pages


def _tree(pages, counts, tones, current):
    """The pages as nested folders: {"name", "path", "folders", "files",
    "total"}."""
    root = {"name": "", "path": "", "folders": {}, "files": [], "total": 0}
    for path in pages:
        node = root
        parts = path.split("/")
        for depth, part in enumerate(parts[:-1]):
            node = node["folders"].setdefault(
                part,
                {
                    "name": part,
                    "path": "/".join(parts[: depth + 1]),
                    "folders": {},
                    "files": [],
                    "total": 0,
                },
            )
        node["files"].append(
            {
                "path": path,
                "name": parts[-1].removesuffix(".md"),
                "count": counts.get(path, 0),
                "tone": tones.get(path, ""),
                "current": path == current,
            }
        )

    def finish(node, depth):
        folders = [
            finish(child, depth + 1) for _, child in sorted(node["folders"].items())
        ]
        node["folders"] = folders
        node["total"] = sum(f["count"] for f in node["files"]) + sum(
            f["total"] for f in folders
        )
        node["has_current"] = any(f["current"] for f in node["files"]) or any(
            f["has_current"] for f in folders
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
                if finding.severity not in filters.severities or (
                    item.ignore is not None and not filters.show_ignored
                ):
                    continue
                tone = IGNORED if item.ignore is not None else finding.severity.value
                counts[finding.path] = counts.get(finding.path, 0) + 1
                tones[finding.path] = worst([tones.get(finding.path, ""), tone])
            tree = _tree(course_pages(other.course_dir), counts, tones, None)
            node.update(tree=tree, total=tree["total"], tone=worst(tones.values()))
        others.append(node)
    return {
        "others": others,
        "others_busy": state.other_courses_busy(),
        "others_version": state.other_courses_version(),
    }


def other_courses(request):
    """
    The Pages tree's other courses (polled while they are being checked):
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
        # Polling only reads: showing Pages is what has the courses checked.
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
        if wanted[row.state] and row.finding.severity in filters.severities
    ]
    counts, tones = {}, {}
    for row in notes:
        path = row.finding.path
        counts[path] = counts.get(path, 0) + 1
        tones[path] = worst([tones.get(path, ""), tone_of(row)])
    return rows, notes, counts, tones


def course_tree(request):
    """The open course's part of the Pages tree, fetched again whenever the
    findings change (page= marks the page shown)."""
    state = app_state()
    if state.session is None:
        return _no_course()
    filters = filters_from(request.GET, state)
    _, _, counts, tones = _notes(state.session, filters)
    page = request.GET.get("page", "")
    tree = _tree(course_pages(state.session.course_dir), counts, tones, page)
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


def _reader_context(state, params):
    session = state.session
    filters = filters_from(params, state)
    rows, notes, counts, tones = _notes(session, filters)
    pages = course_pages(session.course_dir)
    page = params.get("page") or max(pages, key=lambda p: counts.get(p, 0), default="")
    mine = sorted(
        (row for row in notes if row.finding.path == page),
        key=lambda row: (row.finding.line or 0, row.finding.check),
    )
    cache = {}
    items = [finding_item(state, row, cache) for row in mine]
    blocks = page_blocks(session.course_dir, page) if page else None
    open_rows = [row for row in rows if row.is_open]
    context = {
        "page": page,
        "page_name": Path(page).name.removesuffix(".md") if page else "",
        "folder": Path(page).parent.as_posix() if page else "",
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
        "fixed_count": sum(1 for row in rows if row.state == FIXED),
        "ignored_count": sum(1 for row in rows if row.state == IGNORED),
        "line": params.get("line", ""),
        "site_url": published_page_url(session.course_dir, page) if page else None,
        "tree": _tree(pages, counts, tones, page),
        **_others_context(state, filters),
        **_course_naming(state),
        "notes": items,
        "missing": page and blocks is None and page.lower().endswith(".md"),
    }
    if blocks is None:
        context["rows"] = None
        return context
    placed = set()
    rows = []
    for block, html in zip(blocks, render_page(blocks, page), strict=True):
        here = [item for item in items if block.holds(item["finding"].line)]
        placed.update(item["key"] for item in here)
        rows.append(
            {
                "block": block,
                "html": html,
                "notes": here,
                "tone": worst(item["tone"] for item in here),
            }
        )
    context["rows"] = rows
    context["loose"] = [item for item in items if item["key"] not in placed]
    return context


def course_file(request, path):
    """
    An image from the open course's files, for the pages Pages shows (see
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


def pages(request):
    """Pages: the course as readers see it, with its notes, and the other
    courses on the list in its tree; course= (a folder on the list) opens
    that course first."""
    state = app_state()
    _open_listed_course(state, request.GET.get("course"))
    if state.session is None:
        return _no_course()
    context = _reader_context(state, request.GET)
    context.update({"rail": "pages", "notices": take_notices()})
    return render(request, "web/pages.html", context)


def reader(request):
    """A page and its notes, fetched again when the findings change."""
    state = app_state()
    if state.session is None:
        return _no_course()
    return render(request, "web/_reader.html", _reader_context(state, request.GET))
