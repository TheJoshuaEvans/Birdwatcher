"""
Django, configured in code for a web app that only this computer can reach,
and the application state (session.app.AppState) the pages show.

There is no database: the settings, fix log, ignores and verdicts are the
files the session layer keeps. Requests must name this computer as their host
(127.0.0.1 or localhost), which keeps other web sites' pages from reaching
the app through DNS tricks, and every form posts with a CSRF token.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import secrets

import django
from django.conf import settings

ALLOWED_HOSTS = ("127.0.0.1", "localhost")
APP_NAME = "birdwatcher"  # what /health/ answers, so a second launch finds the first

_state = None


def configure():
    """Configure Django for the web app (once per process; later calls do
    nothing)."""
    if settings.configured:
        return
    settings.configure(
        DEBUG=False,
        # A new key each launch: it only signs this run's CSRF tokens.
        SECRET_KEY=secrets.token_urlsafe(50),
        ALLOWED_HOSTS=list(ALLOWED_HOSTS),
        ROOT_URLCONF="birdwatcher.ui.web.urls",
        INSTALLED_APPS=["django.contrib.staticfiles", "birdwatcher.ui.web"],
        MIDDLEWARE=[
            "django.middleware.security.SecurityMiddleware",
            "whitenoise.middleware.WhiteNoiseMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.middleware.clickjacking.XFrameOptionsMiddleware",
            "birdwatcher.ui.web.middleware.ActivityLog",
        ],
        TEMPLATES=[
            {
                "BACKEND": "django.template.backends.django.DjangoTemplates",
                "APP_DIRS": True,
                "OPTIONS": {
                    "context_processors": [
                        "django.template.context_processors.csrf",
                        "birdwatcher.ui.web.context.page",
                        "birdwatcher.ui.web.shell.shell",
                    ]
                },
            }
        ],
        DATABASES={},
        STATIC_URL="/static/",
        WHITENOISE_USE_FINDERS=True,  # serve the package's static files as they are
        # Browsers ask again every time: the files keep their names across
        # versions, and from this computer asking costs nothing.
        WHITENOISE_MAX_AGE=0,
        CSRF_COOKIE_SAMESITE="Strict",
        X_FRAME_OPTIONS="DENY",
        USE_TZ=True,
        LOGGING_CONFIG=None,  # Birdwatcher's activity log, not Django's logging setup
    )
    django.setup()


def set_state(state):
    """
    Make an application state the one the pages show.

    Args:
        state (AppState): The state.
    """
    global _state
    _state = state


def app_state():
    """
    The application state the pages show.

    Returns:
        AppState: The state given to set_state.
    """
    return _state


def wsgi_application():
    """
    The web app as a WSGI application (configuring Django first).

    Returns:
        Callable: The WSGI application.
    """
    configure()
    from django.core.wsgi import get_wsgi_application

    return get_wsgi_application()
