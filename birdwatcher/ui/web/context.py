"""
What every page knows: the theme to show and the notices to give.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from birdwatcher.ui.web.site import app_state

# The theme settings that force one; anything else follows the system.
THEMES = ("light", "dark")


def take_notices():
    """
    The notices for the page being shown: the open course's
    (CourseSession.take_notices); each is given once.

    Returns:
        list[Notice]: The notices, oldest first.
    """
    state = app_state()
    if state is None or state.session is None:
        return []
    return state.session.take_notices()


def page(request):
    """
    Django context processor: `theme` ("light", "dark" or None to follow the
    system), for every page. (Notices are given by the views that show them,
    so a fragment never takes one it does not show.)
    """
    state = app_state()
    config = None if state is None else state.config
    theme = None if config is None or config.theme not in THEMES else config.theme
    return {"theme": theme}
