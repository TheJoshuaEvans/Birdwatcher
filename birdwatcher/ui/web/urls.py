"""
The web app's addresses.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from django.apps import apps
from django.urls import include, path

from birdwatcher.ui.web import activity_views, ai_views, findings, views, workspace
from birdwatcher.ui.web.site import BROWSER_RELOAD_APP

urlpatterns = [
    path("", workspace.home, name="home"),
    path("home/part/", workspace.home_part, name="home-part"),
    path("review/", workspace.review, name="review"),
    path("review/card/", workspace.review_card, name="review-card"),
    path("pages/", workspace.pages, name="pages"),
    path("pages/reader/", workspace.reader, name="reader"),
    path("pages/courses/", workspace.other_courses, name="other-courses"),
    path("pages/tree/", workspace.course_tree, name="course-tree"),
    path("course-file/<path:path>", workspace.course_file, name="course-file"),
    path("act/fix-check/", workspace.act_fix_check, name="act-fix-check"),
    path("findings/", findings.findings, name="findings"),
    path("list/", findings.findings_list, name="list"),
    path("detail/", findings.detail, name="detail"),
    path("status/", findings.status, name="status"),
    path("act/fix/", findings.act_fix, name="act-fix"),
    path("act/fix-all/", findings.act_fix_all, name="act-fix-all"),
    path("act/undo/", findings.act_undo, name="act-undo"),
    path("act/clear/", findings.act_clear, name="act-clear"),
    path("act/clear-all/", findings.act_clear_all, name="act-clear-all"),
    path("act/ignore/", findings.act_ignore, name="act-ignore"),
    path("act/unignore/", findings.act_unignore, name="act-unignore"),
    path("act/add-word/", findings.act_add_word, name="act-add-word"),
    path("act/open/", findings.act_open, name="act-open"),
    path("act/view-editor/", findings.act_view_editor, name="act-view-editor"),
    path("act/view-site/", findings.act_view_site, name="act-view-site"),
    path("act/rerun/", findings.act_rerun, name="act-rerun"),
    path("act/stop/", findings.act_stop, name="act-stop"),
    path("act/ask/", findings.act_ask, name="act-ask"),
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
