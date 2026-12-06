"""
What every page's frame shows: the open course (its folder's name, its path,
whether it is the demo) and the status strip in the top bar.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from birdwatcher.ui.web.findings import status_context
from birdwatcher.ui.web.site import app_state


def shell(request):
    """
    Django context processor: `course` (None while no course is open, else
    its name, path and whether it is the demo) and, with a course open, the
    status strip's context (findings.status_context).
    """
    state = app_state()
    if state is None or state.session is None:
        return {"course": None}
    course_dir = state.session.course_dir
    context = {
        "course": {
            "name": course_dir.name or str(course_dir),
            "path": str(course_dir),
            "demo": state.is_demo(course_dir),
        }
    }
    context.update(status_context(state))
    return context
