"""
The findings page: the open course's findings in a filtered, grouped list on
the left, the selected finding or branch in detail on the right, a status
strip while checks run or the AI is asked, and the actions (fix, fix all,
undo, clear, ignore, add a word, ask the AI, open, check again, stop).

Addresses: / (the page), /list/ and /detail/ (its parts, which the page
fetches again when the findings change), /status/ (the strip, which the page
asks every moment while something runs), /act/NAME/ (the actions, POST).

The list's filters are in the address: filters=1 marks a filter form's
values, sev (repeated) the severities shown, q the search text, fixed=1 and
ignored=1 the fixed and ignored findings shown, by=check or folder the
grouping. Without filters=1 they are the defaults, with the severities last
chosen (saved with the settings). The selection is f=ID.STATE (a row) or
g=GROUP_ID (a branch); with neither, the first row is selected.

Every action answers with its notices and an HX-Trigger header: findings-
changed (with the row or branch to select, "g:ID" for a branch) when the
list may have changed, status-changed when a check or an ask started.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
from urllib.parse import urlencode

from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from birdwatcher.checks.spelling import word_of
from birdwatcher.checks.spelling_triage import KEEP
from birdwatcher.core.ai import AiError
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.findings import Severity
from birdwatcher.session.course import ERROR, WARNING, Notice
from birdwatcher.session.grouping import Group, Grouping, find_group
from birdwatcher.session.rows import FIXED, IGNORED, OPEN
from birdwatcher.session.view import Filters, build_view, summarize
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.site import app_state

FILTERS_MARK = "filters"
GROUP_SELECTION = "g:"  # a selection that names a branch: g:GROUP_ID
STATUS_POLL = "700ms"  # how often the page asks while something runs
GONE_ROW = "That finding is no longer in the list; it may have changed."
GONE_GROUP = "That group is no longer in the list; the filters or the findings changed."
SEVERITY_NAMES = {
    Severity.ERROR: "Errors",
    Severity.WARNING: "Warnings",
    Severity.INFO: "Info",
}


# Filters and selection


def filters_from(params, state):
    """
    The list's filters from an address's or a form's values (see the module
    docs); severities chosen in a filter form are saved with the settings.

    Args:
        params (QueryDict): The values.
        state (AppState): The application state.

    Returns:
        Filters: The filters.
    """
    saved = state.config.shown_severities if state.config else DEFAULT_SHOWN_SEVERITIES
    by = params.get("by", Grouping.CHECK.value)
    grouping = Grouping(by) if by in {g.value for g in Grouping} else Grouping.CHECK
    if not params.get(FILTERS_MARK):
        return Filters(severities=saved, grouping=grouping)
    names = {severity.value for severity in Severity}
    severities = frozenset(
        Severity(value) for value in params.getlist("sev") if value in names
    )
    state.save_severities(severities)
    return Filters(
        severities=severities,
        search=params.get("q", ""),
        show_fixed=params.get("fixed") == "1",
        show_ignored=params.get("ignored") == "1",
        grouping=grouping,
    )


def filter_query(filters, **selection):
    values = [(FILTERS_MARK, "1")]
    values += [
        ("sev", severity.value)
        for severity in Severity
        if severity in filters.severities
    ]
    if filters.search:
        values.append(("q", filters.search))
    if filters.show_fixed:
        values.append(("fixed", "1"))
    if filters.show_ignored:
        values.append(("ignored", "1"))
    values.append(("by", filters.grouping.value))
    values += [(name, value) for name, value in selection.items() if value]
    return urlencode(values)


def _row_key(row):
    return f"{row.finding.id}.{row.state}"


def _find_row(session, key):
    finding_id, _, state = key.partition(".")
    return next(
        (r for r in session.rows() if r.finding.id == finding_id and r.state == state),
        None,
    )


def _first_row(tree):
    for node in tree:
        if isinstance(node, Group):
            found = _first_row(node.children)
            if found is not None:
                return found
        else:
            return node
    return None


def _selection(params, view):
    """The selected row key and branch id (one of them, or neither)."""
    group_id = params.get("g", "")
    row_key = params.get("f", "")
    if group_id:
        return "", group_id
    if not row_key:
        first = _first_row(view.tree)
        row_key = "" if first is None else _row_key(first)
    return row_key, ""


# Rows and branches, as the templates show them


def _row_item(row, row_key):
    finding = row.finding
    return {
        "kind": "row",
        "key": _row_key(row),
        "label": row.label,
        "css": row.label.lower(),
        "line": "" if finding.line is None else finding.line,
        "message": finding.message,
        "fixable": row.is_open and finding.fix is not None,
        "selected": _row_key(row) == row_key,
    }


def _tree_items(nodes, row_key, group_id):
    items = []
    for node in nodes:
        if isinstance(node, Group):
            items.append(
                {
                    "kind": "group",
                    "id": node.id,
                    "label": node.label,
                    "count": node.count,
                    "fixable": sum(
                        1 for row in node.rows() if row.is_open and row.finding.fix
                    ),
                    "selected": node.id == group_id,
                    "children": _tree_items(node.children, row_key, group_id),
                }
            )
        else:
            items.append(_row_item(node, row_key))
    return items


def _edits(fix):
    edits = [(fix.line, fix.before, fix.after)]
    edits += [(edit.line, edit.before, edit.after) for edit in fix.also]
    several = len(edits) > 1
    return [
        {"where": f"line {line}" if several else "", "before": before, "after": after}
        for line, before, after in edits
    ]


def _when(moment):
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _list_context(state, params):
    session = state.session
    filters = filters_from(params, state)
    view = build_view(session, filters)
    row_key, group_id = _selection(params, view)
    found = f"{view.open_count} {'finding' if view.open_count == 1 else 'findings'}"
    if view.showing != view.open_count:
        found = f"{view.showing} of {found}"
    return {
        "filters": filters,
        "view": view,
        "tree": _tree_items(view.tree, row_key, group_id),
        "found": found,
        "chips": [
            {
                "value": severity.value,
                "name": SEVERITY_NAMES[severity],
                "count": view.counts[severity],
                "checked": severity in filters.severities,
            }
            for severity in Severity
        ],
        "groupings": [(g.value, g.value.capitalize()) for g in Grouping],
        "row_key": row_key,
        "group_id": group_id,
        "checking": session.status().running,
    }


def _row_detail(state, row):
    session = state.session
    finding = row.finding
    titles = session.check_titles()
    verdict = session.verdict(finding) if row.is_open else None
    fix = finding.fix
    is_dir = (session.course_dir / finding.path).is_dir()
    destination = fix.destination if fix else None
    excerpt = session.excerpt(finding)
    lines = []
    if excerpt is not None:
        lines = [
            {
                "number": excerpt.first + index,
                "text": text,
                "current": excerpt.first + index == excerpt.line,
            }
            for index, text in enumerate(excerpt.lines)
        ]
    return {
        "lines": lines,
        "row": row,
        "key": _row_key(row),
        "label": row.label,
        "css": row.label.lower(),
        "title": titles.get(finding.check, finding.check),
        "where": "whole file" if finding.line is None else f"line {finding.line}",
        "fixed_at": _when(row.fixed.fixed_at) if row.fixed else None,
        "ignored_at": _when(row.ignore.ignored_at) if row.ignore else None,
        "reason": (row.ignore.reason or "no reason given") if row.ignore else None,
        "stale": row.state != FIXED and session.is_stale(finding),
        "running": session.status().running,
        "edits": _edits(fix) if fix else [],
        "fix_label": "AI fix" if verdict else "Suggested fix",
        "still_reported": session.still_reported(finding) if row.fixed else None,
        "verdict": verdict,
        "keep": verdict is not None and verdict.kind == KEEP,
        "is_dir": is_dir,
        "can_fix": row.is_open and fix is not None,
        "can_ignore": row.is_open,
        "can_add_word": row.is_open and word_of(finding) is not None,
        "can_ask": session.can_ask(row) and session.status().asking is None,
        "site_url": destination.url if row.fixed and destination else None,
    }


def _group_detail(state, group):
    session = state.session
    summary = summarize(session, group)
    fix_report, ask_report = session.reports(group.key)
    rows = [row for row in group.rows() if row.is_open]
    titles = session.check_titles()
    mixed = len({row.finding.check for row in rows}) > 1
    files = []
    for row in rows:
        if not files or files[-1]["path"] != row.finding.path:
            files.append({"path": row.finding.path, "rows": []})
        files[-1]["rows"].append(
            {
                "label": row.label,
                "css": row.label.lower(),
                "line": "" if row.finding.line is None else row.finding.line,
                "check": titles.get(row.finding.check, row.finding.check)
                if mixed
                else "",
                "message": row.finding.message,
                "edits": _edits(row.finding.fix) if row.finding.fix else [],
            }
        )
    estimate = model = ai_problem = None
    if summary.askable and session.status().asking is None:
        estimate = session.estimate([finding.id for finding in summary.askable])
        try:
            model = state.ai_connection().model
        except AiError as error:
            ai_problem = str(error)
    counts = [
        f"{count} {severity.value}{'' if count == 1 or severity == Severity.INFO else 's'}"
        for severity, count in summary.counts.items()
    ]
    return {
        "group": group,
        "summary": summary,
        "counts": ", ".join(counts),
        "files": files,
        "fix_report": fix_report,
        "ask_report": ask_report,
        "ask_minutes": _minutes(ask_report.seconds) if ask_report else "",
        "estimate": estimate,
        "model": model,
        "ai_problem": ai_problem,
    }


def _minutes(seconds):
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}:{rest:02d}"


def _detail_context(state, params):
    session = state.session
    filters = filters_from(params, state)
    view = build_view(session, filters)
    row_key, group_id = _selection(params, view)
    context = {"filters": filters, "empty": view.empty}
    if group_id:
        group = find_group(view.tree, group_id)
        if group is None:
            context["gone"] = GONE_GROUP
        else:
            context["group_detail"] = _group_detail(state, group)
    elif row_key:
        row = _find_row(session, row_key)
        if row is None:
            context["gone"] = GONE_ROW
        else:
            context["row_detail"] = _row_detail(state, row)
    return context


def status_context(state, version=None):
    session = state.session
    status = session.status()
    progress = status.progress
    percent = None
    if progress and progress.total:
        percent = max(0, min(100, round(100 * (progress.done or 0) / progress.total)))
    asking = status.asking
    return {
        "status": status,
        "active": status.running or asking is not None,
        "percent": percent,
        "asking_time": _minutes(asking.seconds) if asking else "",
        "asking_request": min(asking.done + 1, asking.total) if asking else 0,
        "version": session.version() if version is None else version,
        "poll": STATUS_POLL,
    }


# The page and its parts


def findings(request):
    """The findings page; the setup page while no course is open."""
    state = app_state()
    if state.session is None:
        return redirect("setup")
    context = _list_context(state, request.GET)
    context.update(_detail_context(state, request.GET))
    context.update(status_context(state))
    context.update(
        {
            "course_dir": str(state.session.course_dir),
            "is_demo": state.is_demo(state.session.course_dir),
            "notices": take_notices(),
            "rail": "findings",
        }
    )
    return render(request, "web/findings.html", context)


def findings_list(request):
    """The list part, for the filters and selection in the address."""
    state = app_state()
    if state.session is None:
        return _to_setup()
    context = _list_context(state, request.GET)
    response = render(request, "web/_list.html", context)
    query = filter_query(
        context["filters"], f=context["row_key"], g=context["group_id"]
    )
    # Replace, not push: the list is fetched again after every action and run.
    response["HX-Replace-Url"] = f"/?{query}"
    return response


def detail(request):
    """The detail part, for the selection in the address."""
    state = app_state()
    if state.session is None:
        return _to_setup()
    return render(request, "web/_detail.html", _detail_context(state, request.GET))


def status(request):
    """
    The status strip: how the check run or the AI ask goes, and the notices
    from background work. With v= (the version the page shows), asks the
    page to show the findings again when they changed since.
    """
    state = app_state()
    if state.session is None:
        return _to_setup()
    shown = request.GET.get("v")
    context = status_context(state)
    context["notices"] = take_notices()
    context["oob"] = True
    response = render(request, "web/_status.html", context)
    if shown is not None and shown != str(context["version"]):
        response["HX-Trigger"] = json.dumps({"findings-changed": {}})
    return response


def _to_setup():
    response = HttpResponse(status=204)
    response["HX-Redirect"] = "/setup/"
    return response


# Actions


def answer(request, notices, select=None, changed=True, started=False):
    """An action's answer: its notices, and the page events it asks for."""
    notices = [notice for notice in notices if notice is not None]
    body = render_to_string(
        "web/_notices_oob.html", {"notices": notices + take_notices()}, request
    )
    response = HttpResponse(body)
    events = {}
    if changed:
        events["findings-changed"] = {"select": select} if select else {}
    if started:
        events["status-changed"] = True
    if events:
        response["HX-Trigger"] = json.dumps(events)
    return response


def _row_or_none(state, request):
    return _find_row(state.session, request.POST.get("f", ""))


def _gone(request):
    return answer(request, [Notice(GONE_ROW, ERROR)], changed=True)


def _posted_group(state, request):
    view = build_view(state.session, filters_from(request.POST, state))
    return find_group(view.tree, request.POST.get("g", ""))


@require_POST
def act_fix(request):
    """Fix a finding (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    notice = state.session.fix(row.finding.id)
    fixed = notice.level != ERROR
    select = f"{row.finding.id}.{FIXED}" if fixed else None
    return answer(request, [notice], select=select, started=fixed)


@require_POST
def act_fix_all(request):
    """Fix every fixable finding of a branch (g=, with the list's filters)."""
    state = app_state()
    group = _posted_group(state, request)
    if group is None:
        return answer(request, [Notice(GONE_GROUP, ERROR)])
    fixable = summarize(state.session, group).fixable
    report = state.session.fix_all([finding.id for finding in fixable], group.key)
    text = f"Fixed {report.fixed} of {report.total}."
    if report.failures:
        text += f" {len(report.failures)} could not be fixed; see the group."
    notice = Notice(text, WARNING if report.failures else "info")
    return answer(
        request, [notice], select=f"{GROUP_SELECTION}{group.id}", started=True
    )


@require_POST
def act_undo(request):
    """Undo a fixed finding's fix (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != FIXED:
        return _gone(request)
    notice = state.session.undo(row.finding.id)
    undone = notice.level != ERROR
    select = f"{row.finding.id}.{OPEN}" if undone else None
    return answer(request, [notice], select=select, started=undone)


@require_POST
def act_clear(request):
    """Forget a fixed finding (f=); the file keeps the fix."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != FIXED:
        return _gone(request)
    return answer(request, [state.session.clear(row.finding.id)])


@require_POST
def act_clear_all(request):
    """Forget every fixed finding of the course."""
    app_state().session.clear_all()
    return answer(
        request, [Notice("Cleared every fix from the list; the files keep them.")]
    )


@require_POST
def act_ignore(request):
    """Ignore an open finding (f=), with an optional reason (reason=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    notice = state.session.ignore(row.finding.id, request.POST.get("reason", ""))
    return answer(request, [notice])


@require_POST
def act_unignore(request):
    """Bring an ignored finding back (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != IGNORED:
        return _gone(request)
    notice = state.session.unignore(row.finding.id)
    return answer(request, [notice], select=f"{row.finding.id}.{OPEN}")


@require_POST
def act_add_word(request):
    """Add a spelling finding's word (f=) to the course's dictionary."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    notice = state.session.add_word(row.finding.id)
    return answer(request, [notice], started=notice.level != ERROR)


@require_POST
def act_open(request):
    """Open what a finding (f=) is about: its file in the editor, or its folder."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None:
        return _gone(request)
    return answer(request, [state.open_finding(row.finding)], changed=False)


@require_POST
def act_view_editor(request):
    """Open a fixed finding's (f=) fixed line in the editor."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != FIXED:
        return _gone(request)
    finding = row.finding
    return answer(
        request, [state.open_file(finding.path, finding.fix.line)], changed=False
    )


@require_POST
def act_view_site(request):
    """Open the section a fixed link (f=) now leads to, on the published site."""
    state = app_state()
    row = _row_or_none(state, request)
    destination = row.finding.fix.destination if row and row.fixed else None
    if destination is None or not destination.url:
        return _gone(request)
    state.open_url(destination.url)
    return answer(request, [Notice(f"Opened {destination.url}")], changed=False)


@require_POST
def act_rerun(request):
    """Check the course again (fresh=1 asks every web site afresh)."""
    app_state().session.start_check(fresh=request.POST.get("fresh") == "1")
    return answer(request, [], started=True)


@require_POST
def act_stop(request):
    """Stop what is running: the AI ask (after its current request) or the checks."""
    app_state().session.stop()
    return answer(request, [], changed=False, started=True)


@require_POST
def act_ask(request):
    """Ask the AI model about a spelling error (f=), or about a branch's
    spelling errors without a verdict (g=, with the list's filters)."""
    state = app_state()
    try:
        connection = state.ai_connection()
    except AiError as error:
        return answer(request, [Notice(str(error), ERROR)], changed=False)
    session = state.session
    if request.POST.get("g"):
        group = _posted_group(state, request)
        if group is None:
            return answer(request, [Notice(GONE_GROUP, ERROR)])
        ids = [finding.id for finding in summarize(session, group).askable]
        notice = session.ask_ai(ids, connection, group.key)
    else:
        row = _row_or_none(state, request)
        if row is None or not session.can_ask(row):
            return _gone(request)
        notice = session.ask_ai([row.finding.id], connection)
    notice = notice or Notice("There is nothing here to ask about.")
    return answer(request, [notice], changed=False, started=notice.level != ERROR)
