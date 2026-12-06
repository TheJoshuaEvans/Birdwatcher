"""
The web app's line in the activity log for everything the user does.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging

_log = logging.getLogger(__name__)


class ActivityLog:
    """
    Django middleware: logs every request that changes something (any method
    but GET and HEAD) with the page or action it went to and the answer's
    status. Never the request's body, which can hold an API key.

    Args:
        get_response (Callable): The next step in Django's middleware chain.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method not in ("GET", "HEAD"):
            match = request.resolver_match
            name = match.view_name if match else request.path
            _log.info("action %s %s: %d", request.method, name, response.status_code)
        return response
