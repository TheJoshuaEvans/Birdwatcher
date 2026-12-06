"""
Contract tests for birdwatcher.ui.web.site's settings: the shipped app and
developer mode.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.ui.web.site import (
    ALLOWED_HOSTS,
    BROWSER_RELOAD_APP,
    browser_reload_installed,
    django_settings,
)

CSRF = "django.middleware.csrf.CsrfViewMiddleware"


def reloads_pages(settings):
    return BROWSER_RELOAD_APP in settings["INSTALLED_APPS"] or any(
        BROWSER_RELOAD_APP in middleware for middleware in settings["MIDDLEWARE"]
    )


def test_the_shipped_app_reads_its_files_once_and_never_reloads_pages():
    settings = django_settings()
    assert settings["DEBUG"] is False
    assert settings["WHITENOISE_AUTOREFRESH"] is False
    assert not reloads_pages(settings)


def test_developer_mode_reads_files_fresh_and_reloads_pages():
    assert browser_reload_installed(), "the dev dependencies are not installed"
    settings = django_settings(dev=True)
    assert settings["DEBUG"] is True
    assert settings["WHITENOISE_AUTOREFRESH"] is True
    assert BROWSER_RELOAD_APP in settings["INSTALLED_APPS"]
    assert any(BROWSER_RELOAD_APP in item for item in settings["MIDDLEWARE"])


@pytest.mark.parametrize("dev", [False, True])
def test_both_modes_take_only_this_computers_requests_with_csrf_tokens(dev):
    settings = django_settings(dev=dev)
    assert settings["ALLOWED_HOSTS"] == list(ALLOWED_HOSTS)
    assert CSRF in settings["MIDDLEWARE"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
