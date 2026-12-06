"""
The web app's addresses.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from django.apps import apps
from django.urls import include, path

from birdwatcher.ui.web import actions, activity_views, ai_views, views, workspace
from birdwatcher.ui.web.site import BROWSER_RELOAD_APP

urlpatterns = [
    path("", workspace.home, name="home"),
    path("home/part/", workspace.home_part, name="home-part"),
    path("files/", workspace.files, name="files"),
    path("files/reader/", workspace.reader, name="reader"),
    path("files/courses/", workspace.other_courses, name="other-courses"),
    path("files/tree/", workspace.course_tree, name="course-tree"),
    path("course-file/<path:path>", workspace.course_file, name="course-file"),
    path("act/fix-check/", workspace.act_fix_check, name="act-fix-check"),
    path("status/", actions.status, name="status"),
    path("act/fix/", actions.act_fix, name="act-fix"),
    path("act/fix-alike/", actions.act_fix_alike, name="act-fix-alike"),
    path("act/undo/", actions.act_undo, name="act-undo"),
    path("act/clear/", actions.act_clear, name="act-clear"),
    path("act/ignore/", actions.act_ignore, name="act-ignore"),
    path("act/ignore-alike/", actions.act_ignore_alike, name="act-ignore-alike"),
    path("act/unignore/", actions.act_unignore, name="act-unignore"),
    path("act/add-word/", actions.act_add_word, name="act-add-word"),
    path("act/open/", actions.act_open, name="act-open"),
    path("act/open-file/", actions.act_open_file, name="act-open-file"),
    path("act/ignore-path/", actions.act_ignore_path, name="act-ignore-path"),
    path("act/unignore-path/", actions.act_unignore_path, name="act-unignore-path"),
    path("act/rerun/", actions.act_rerun, name="act-rerun"),
    path("act/stop/", actions.act_stop, name="act-stop"),
    path("act/ask/", actions.act_ask, name="act-ask"),
    path("setup/", views.setup, name="setup"),
    path("setup/demo/", views.demo_status, name="demo-status"),
    path("setup/browse/", views.browse, name="browse"),
    path("setup/preferences/", views.preferences, name="preferences"),
    path("setup/reset/", views.reset, name="reset"),
    path("setup/delete-log/", views.delete_log, name="delete-log"),
    path("setup/ai/provider/", ai_views.provider_details, name="ai-provider"),
    path("setup/ai/key/", ai_views.save_key, name="ai-key"),
    path("setup/ai/forget-key/", ai_views.forget_key, name="ai-forget-key"),
    path("setup/ai/models/", ai_views.models, name="ai-models"),
    path("setup/ai/chat/", ai_views.chat, name="ai-chat"),
    path("setup/ai/chat/clear/", ai_views.clear_chat, name="ai-chat-clear"),
    path("health/", views.health, name="health"),
    path("activity/", activity_views.activity, name="activity"),
    path("activity/new/", activity_views.activity_new, name="activity-new"),
]

if apps.is_installed(BROWSER_RELOAD_APP):  # developer mode: see site.django_settings
    urlpatterns.append(
        path("__reload__/", include(f"{BROWSER_RELOAD_APP}.urls")),
    )
