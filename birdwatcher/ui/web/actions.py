"""
What the views share: the filters in an address, the status strip (how a
check run or an AI ask goes) and the actions on findings (fix, undo, clear,
ignore, add a word, ask the AI, open, check again, stop) and on files and
folders (ignore one, check it again, open it).

Addresses: /status/ (the strip, which the page asks every moment while
something runs), /act/NAME/ (the actions, POST).

The filters are in the address: filters=1 marks a filter form's values, sev
(repeated) the severities shown, fixed=1 and ignored=1 the fixed and ignored
findings shown. Without filters=1 they are the defaults, with the severities
last chosen (saved with the settings). An action names its finding with
f=ID.STATE.

Every action answers with its notices and an HX-Trigger header:
findings-changed when the findings may have changed, status-changed when a
check or an ask started.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import json
from urllib.parse import urlencode

from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from birdwatcher.core.ai import AiError
from birdwatcher.core.config import DEFAULT_SHOWN_SEVERITIES
from birdwatcher.core.findings import Severity
from birdwatcher.session.course import ERROR, INFO, WARNING, Notice
from birdwatcher.session.rows import FIXED, IGNORED
from birdwatcher.session.view import Filters
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.site import app_state

FILTERS_MARK = "filters"
STATUS_POLL = "700ms"  # how often the page asks while something runs
GONE_ROW = "That finding is no longer there; it may have changed."
SEVERITY_NAMES = {
    Severity.ERROR: "Errors",
    Severity.WARNING: "Warnings",
    Severity.INFO: "Info",
}


# Filters


def filters_from(params, state):
    """
    The filters from an address's or a form's values (see the module docs);
    what a filter form chooses is saved with the settings. The checks hidden
    come from a form's known= (every check it lists) less its check= (those
    ticked), or from an address's hide= (one per hidden check); with
    neither, the ones last hidden stay hidden.

    Args:
        params (QueryDict): The values.
        state (AppState): The application state.

    Returns:
        Filters: The filters.
    """
    saved = state.config.shown_severities if state.config else DEFAULT_SHOWN_SEVERITIES
    hidden = state.config.hidden_checks if state.config else frozenset()
    if not params.get(FILTERS_MARK):
        return Filters(severities=saved, hidden_checks=hidden)
    names = {severity.value for severity in Severity}
    severities = frozenset(
        Severity(value) for value in params.getlist("sev") if value in names
    )
    state.save_severities(severities)
    if params.getlist("known"):
        hidden = frozenset(params.getlist("known")) - set(params.getlist("check"))
        state.save_hidden_checks(hidden)
    elif params.getlist("hide"):
        hidden = frozenset(params.getlist("hide"))
        state.save_hidden_checks(hidden)
    return Filters(
        severities=severities,
        show_fixed=params.get("fixed") == "1",
        show_ignored=params.get("ignored") == "1",
        hidden_checks=hidden,
    )


def filter_query(filters, **values):
    """
    The filters as an address's query, which filters_from reads back.

    Args:
        filters (Filters): The filters.
        **values (str): More values to add (empty ones are left out).

    Returns:
        str: The query, without its "?".
    """
    query = [(FILTERS_MARK, "1")]
    query += [
        ("sev", severity.value)
        for severity in Severity
        if severity in filters.severities
    ]
    if filters.show_fixed:
        query.append(("fixed", "1"))
    if filters.show_ignored:
        query.append(("ignored", "1"))
    query += [("hide", check_id) for check_id in sorted(filters.hidden_checks)]
    query += [(name, value) for name, value in values.items() if value]
    return urlencode(query)


def _find_row(session, key):
    finding_id, _, state = key.partition(".")
    return next(
        (r for r in session.rows() if r.finding.id == finding_id and r.state == state),
        None,
    )


# The status strip


def _minutes(seconds):
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}:{rest:02d}"


def status_context(state, version=None):
    """
    The status strip's context: how the check run or the AI ask goes.

    Args:
        state (AppState): The application state, with a course open.
        version (int | None): The findings' version the page shows; None for
            the session's current one.

    Returns:
        dict: The template's values.
    """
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
        "checking": session.course_dir.name or str(session.course_dir),
    }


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


def answer(request, notices, changed=True, started=False):
    """
    An action's answer: its notices, and the page events it asks for.

    Args:
        request (HttpRequest): The action's request.
        notices (Iterable[Notice | None]): What to tell (None is left out);
            notices from background work are added.
        changed (bool): Whether the findings may have changed
            (findings-changed).
        started (bool): Whether a check or an ask started (status-changed).

    Returns:
        HttpResponse: The answer.
    """
    notices = [notice for notice in notices if notice is not None]
    body = render_to_string(
        "web/_notices_oob.html", {"notices": notices + take_notices()}, request
    )
    response = HttpResponse(body)
    events = {}
    if changed:
        events["findings-changed"] = {}
    if started:
        events["status-changed"] = True
    if events:
        response["HX-Trigger"] = json.dumps(events)
    return response


def _row_or_none(state, request):
    return _find_row(state.session, request.POST.get("f", ""))


def _gone(request):
    return answer(request, [Notice(GONE_ROW, ERROR)], changed=True)


@require_POST
def act_fix_alike(request):
    """Fix a finding (f=) and every finding like it in its file that has a
    fix (CourseSession.alike), checking once afterwards."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    session = state.session
    ids = session.alike(row.finding.path).get(row.finding.id, (row.finding.id,))
    report = session.fix_all(ids)
    text = f"Fixed {report.fixed} of {report.total}."
    if report.failures:
        text += f" {len(report.failures)} could not be fixed (their lines changed)."
    notice = Notice(text, WARNING if report.failures else INFO)
    return answer(request, [notice], started=report.fixed > 0)


@require_POST
def act_fix(request):
    """Fix a finding (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    notice = state.session.fix(row.finding.id)
    return answer(request, [notice], started=notice.level != ERROR)


@require_POST
def act_undo(request):
    """Undo a fixed finding's fix (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != FIXED:
        return _gone(request)
    notice = state.session.undo(row.finding.id)
    return answer(request, [notice], started=notice.level != ERROR)


@require_POST
def act_clear(request):
    """Forget a fixed finding (f=); the file keeps the fix."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != FIXED:
        return _gone(request)
    return answer(request, [state.session.clear(row.finding.id)])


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
def act_ignore_alike(request):
    """Ignore an open finding (f=) and every finding like it in its file,
    now and later (CourseSession.ignore with alike), with an optional reason
    (reason=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or not row.is_open:
        return _gone(request)
    reason = request.POST.get("reason", "")
    notice = state.session.ignore(row.finding.id, reason, alike=True)
    return answer(request, [notice])


@require_POST
def act_unignore(request):
    """Bring an ignored finding back (f=)."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None or row.state != IGNORED:
        return _gone(request)
    return answer(request, [state.session.unignore(row.finding.id)])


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
    """Open what a finding (f=) is about in the editor: its file at its line
    (a fixed finding at its fix's line), or its folder."""
    state = app_state()
    row = _row_or_none(state, request)
    if row is None:
        return _gone(request)
    finding = row.finding
    if row.state == FIXED:
        return answer(
            request, [state.open_file(finding.path, finding.fix.line)], changed=False
        )
    return answer(request, [state.open_finding(finding)], changed=False)


@require_POST
def act_ignore_path(request):
    """Stop checking a file or folder of the course (path=), with an
    optional reason (reason=)."""
    state = app_state()
    notice = state.session.ignore_path(
        request.POST.get("path", ""), request.POST.get("reason", "")
    )
    return answer(request, [notice], changed=notice.level != ERROR)


@require_POST
def act_unignore_path(request):
    """Check an ignored file or folder (path=, as ignored) again."""
    state = app_state()
    notice = state.session.unignore_path(request.POST.get("path", ""))
    return answer(request, [notice], started=notice.level != ERROR)


@require_POST
def act_open_file(request):
    """Open a file of the course (path=) in the editor at its top, or show a
    folder in the file browser."""
    state = app_state()
    return answer(
        request, [state.open_path(request.POST.get("path", ""))], changed=False
    )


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
    """Ask the AI model about a spelling error (f=), or about a file's
    spelling errors that have no verdict yet (page=, the file's path)."""
    state = app_state()
    try:
        connection = state.ai_connection()
    except AiError as error:
        return answer(request, [Notice(str(error), ERROR)], changed=False)
    session = state.session
    page = request.POST.get("page")
    if page:
        notice = session.ask_ai(session.unasked(page), connection)
    else:
        row = _row_or_none(state, request)
        if row is None or not session.can_ask(row):
            return _gone(request)
        notice = session.ask_ai([row.finding.id], connection)
    notice = notice or Notice("There is nothing here to ask about.")
    return answer(request, [notice], changed=False, started=notice.level != ERROR)
