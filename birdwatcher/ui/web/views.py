"""
The web app's pages: the setup page (the course, the editor, the theme, the
demo, resetting) and the findings page.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from http import HTTPStatus
from pathlib import Path

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from birdwatcher.core.ai import DEFAULT_PROVIDER, PROVIDERS
from birdwatcher.core.config import DEFAULT_EDITOR, THEME_AUTO, Config
from birdwatcher.core.course import course_problem
from birdwatcher.session.app import Choice
from birdwatcher.ui.web.ai_views import provider_context
from birdwatcher.ui.web.context import take_notices
from birdwatcher.ui.web.site import APP_NAME, app_state

THEME_CHOICES = (
    (THEME_AUTO, "Match the system"),
    ("light", "Light"),
    ("dark", "Dark"),
)
RECENT_ACTION = "recent:"  # the course list's buttons: recent:INDEX
REMOVE_ACTION = "remove:"  # and their Remove buttons: remove:INDEX
DEMO_ACTION, REFRESH_DEMO_ACTION = "demo", "refresh_demo"
SAVE_ACTION = "save"
_DEFAULTS = Config(course_dir=Path())


def health(request):
    """Says that this is Birdwatcher (so a second launch can find this one)."""
    return JsonResponse({"app": APP_NAME})


# The setup page


def setup(request):
    """
    The setup page. GET shows it, filled in with the saved settings; the new
    course box is empty unless the saved course cannot be opened (then it
    holds that course). POST (its form) acts on `action`: "save" saves the
    settings and adds the typed course folder (or a folder's courses) and
    opens it, staying on the page (with no folder typed, the open course is
    kept); "recent:N" opens the Nth course of the course list and goes
    Home; "remove:N" takes that course off the list (the page shows again);
    "demo" and "refresh_demo" open the demo (downloading it first when
    needed). A folder that cannot be used is explained on the page, with
    what was typed kept.
    """
    state = app_state()
    if request.method != "POST":
        return _setup_page(request, state)
    post = request.POST
    choice = _choice(post)
    action = post.get("action", "save")
    if action in (DEMO_ACTION, REFRESH_DEMO_ACTION):
        state.try_demo(choice, refresh=action == REFRESH_DEMO_ACTION)
        status = state.demo_status()
        if status.busy or status.problem:
            return _setup_page(request, state, choice=choice)
        return redirect("home")
    recent = state.config.recent if state.config else ()
    if action.startswith(REMOVE_ACTION):
        index = action.removeprefix(REMOVE_ACTION)
        problem = None
        if index.isdigit() and int(index) < len(recent):
            problem = state.remove_course(recent[int(index)])
        return _setup_page(request, state, choice=choice, problem=problem)
    if action.startswith(RECENT_ACTION):
        index = action.removeprefix(RECENT_ACTION)
        if index.isdigit() and int(index) < len(recent):
            choice = Choice(recent[int(index)], *_settings_of(choice))
    saving = action == SAVE_ACTION
    if saving and choice.course_dir is None and state.config is not None:
        # No new course: save the other settings, keeping the open course.
        choice = Choice(state.config.course_dir, *_settings_of(choice))
    problem = state.choose(choice)
    if problem:
        typed = post.get("course_dir", "").strip()
        return _setup_page(request, state, choice=choice, problem=problem, typed=typed)
    return redirect("setup" if saving else "home")


@require_POST
def preferences(request):
    """
    Saves the editor and theme as they are chosen on the setup page (POST
    editor, theme): no content (204), or 400 for an unknown editor or theme.
    Before any course is saved, nothing is saved (they go with the first).
    """
    state = app_state()
    editor = request.POST.get("editor", "")
    theme = request.POST.get("theme", "")
    themes = {value for value, _ in THEME_CHOICES}
    if editor not in state.editors or theme not in themes:
        return HttpResponse(status=HTTPStatus.BAD_REQUEST)
    state.save_preferences(editor, theme)
    return HttpResponse(status=HTTPStatus.NO_CONTENT)


def _choice(post):
    typed = post.get("course_dir", "").strip()
    return Choice(
        Path(typed) if typed else None,
        post.get("editor", DEFAULT_EDITOR),
        post.get("theme", THEME_AUTO),
        post.get("ai_provider", _DEFAULTS.ai_provider),
        post.get("ai_model", _DEFAULTS.ai_model).strip(),
        post.get("ai_url", "").strip(),
    )


def _settings_of(choice):
    return (
        choice.editor,
        choice.theme,
        choice.ai_provider,
        choice.ai_model,
        choice.ai_url,
    )


def _saved_choice(state):
    config = state.config
    if config is None:
        return Choice(None)
    course = state.session.course_dir if state.session else config.course_dir
    return Choice(
        course,
        config.editor,
        config.theme,
        config.ai_provider,
        config.ai_model,
        config.ai_url,
    )


def _setup_page(request, state, choice=None, problem=None, typed=None):
    choice = choice or _saved_choice(state)
    saved_problem = None
    if problem is None and state.session is None and state.config is not None:
        problem = saved_problem = course_problem(state.config.course_dir)
    if typed is None:
        # The box is for a new course; it holds the saved one only when that
        # cannot be opened, so Save can try it again (or add a folder's).
        typed = str(state.config.course_dir) if saved_problem else ""
    recent = state.config.recent if state.config else ()
    size = state.log_size()
    context = {
        "choice": choice,
        "course_dir": typed,
        "problem": problem,
        "recent": [
            {
                "index": index,
                "name": folder.name or str(folder),
                "path": str(folder),
                "demo": state.is_demo(folder),
                "open": state.config is not None
                and Path(folder).resolve() == Path(state.config.course_dir).resolve(),
            }
            for index, folder in enumerate(recent)
        ],
        "editors": [
            {
                "id": editor.id,
                "label": _editor_label(editor),
                "available": editor.available,
                "checked": editor.id == choice.editor,
            }
            for editor in state.editors.values()
        ],
        "themes": THEME_CHOICES,
        "providers": [(provider.id, provider.name) for provider in PROVIDERS.values()],
        "can_go_back": state.session is not None,
        "demo_ready": state.demo_ready(),
        "demo": state.demo_status(),
        "log_path": str(state.log_path),
        "log_size": f"{size / 1000:,.0f} KB" if size else "empty",
        "notices": take_notices(),
        "rail": "setup",
        "chat_lines": list(state.chat.lines),
    }
    provider = PROVIDERS.get(choice.ai_provider) or PROVIDERS[DEFAULT_PROVIDER]
    context.update(
        provider_context(state, provider, model=choice.ai_model, url=choice.ai_url)
    )
    return render(request, "web/setup.html", context)


def _editor_label(editor):
    where = "opens at the exact line" if editor.opens_at_line else "opens at the top"
    label = f"{editor.name}: {where}"
    return label if editor.available else f"{label} (not found)"


def demo_status(request):
    """How the demo download goes (polled by the setup page while it runs);
    once the demo is open, sends the browser to the findings."""
    state = app_state()
    status = state.demo_status()
    if not status.busy and not status.problem:
        response = HttpResponse(status=204)
        response["HX-Redirect"] = "/"
        return response
    return render(request, "web/_demo_status.html", {"demo": status})


@require_POST
def browse(request):
    """The folder picker: answers the setup page's path box, filled in with
    the chosen folder (or as typed, with why no picker could be shown)."""
    typed = request.POST.get("course_dir", "").strip()
    folder, problem = app_state().browse(Path(typed) if typed else None)
    context = {
        "course_dir": str(folder) if folder else typed,
        "browse_problem": problem,
    }
    return render(request, "web/_course_path.html", context)


@require_POST
def reset(request):
    """Forgets everything saved but the activity log, then starts over."""
    app_state().reset()
    return redirect("setup")


@require_POST
def delete_log(request):
    """Deletes the activity log."""
    app_state().delete_log()
    return redirect("setup")
