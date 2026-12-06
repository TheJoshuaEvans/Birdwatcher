"""
Contract tests for the setup page's AI MODEL tab in the web app
(birdwatcher.ui.web.ai_views), through Django's test client.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.core.ai import AiError, ModelInfo, Reply
from birdwatcher.ui.web.views_test import html, text, web

SECRET = "sk-or-v1-secret-test-key"


def test_the_ai_tab_says_which_key_is_used_without_showing_it(tmp_path):
    client, _, desktop = web(tmp_path)
    desktop.keys["openrouter"] = SECRET
    page = client.get("/setup/")
    assert "Using the key saved in Birdwatcher" in text(page)
    assert SECRET not in html(page)


def test_a_key_is_saved_and_forgotten_and_never_shown(tmp_path):
    client, _, desktop = web(tmp_path)
    saved = client.post(
        "/setup/ai/key/", {"ai_provider": "gemini", "key": f" {SECRET} "}
    )
    assert desktop.keys["gemini"] == SECRET
    assert "saved in Birdwatcher" in text(saved)
    assert SECRET not in html(saved)
    forgotten = client.post("/setup/ai/forget-key/", {"ai_provider": "gemini"})
    assert "gemini" not in desktop.keys
    assert "GEMINI_API_KEY" in text(forgotten)


def test_an_empty_key_is_not_saved(tmp_path):
    client, _, desktop = web(tmp_path)
    answer = client.post("/setup/ai/key/", {"ai_provider": "gemini", "key": "  "})
    assert desktop.keys == {}
    assert "Type or paste the key" in text(answer)


@pytest.mark.parametrize(
    ("provider", "model", "url_box"),
    [("gemini", "gemini", False), ("custom", "", True)],
)
def test_choosing_a_provider_shows_its_model_key_and_address(
    tmp_path, provider, model, url_box
):
    client, _, _ = web(tmp_path)
    details = client.get("/setup/ai/provider/", {"ai_provider": provider})
    assert 'name="ai_model"' in html(details)
    if model:
        assert model in html(details)
    assert ('id="ai-url"' in html(details)) is url_box  # the address box
    assert "key" in text(details).lower()


def test_the_free_router_carries_a_warning(tmp_path):
    client, _, _ = web(tmp_path)
    details = client.get(
        "/setup/ai/provider/",
        {"ai_provider": "openrouter", "ai_model": "openrouter/free"},
    )
    assert "Note" in text(details)


def test_a_providers_models_can_be_picked_from_a_list(tmp_path):
    models = [
        ModelInfo("google/gemma:free", "Google: Gemma", 262_144, 0.0, 0.0),
        ModelInfo("anthropic/opus", "Anthropic: Opus", 1_000_000, 4.0, 20.0),
    ]
    client, _, _ = web(tmp_path, models=lambda connection: models)
    listed = client.get("/setup/ai/models/", {"ai_provider": "openrouter"})
    shown = text(listed)
    assert "google/gemma:free" in shown and "free" in shown
    assert "$4.00 in / $20.00 out per M" in shown
    assert 'data-model="anthropic/opus"' in html(listed)


def test_a_model_list_that_cannot_be_had_says_why(tmp_path):
    def down(connection):
        raise AiError("The provider is down.")

    client, _, _ = web(tmp_path, models=down)
    listed = client.get("/setup/ai/models/", {"ai_provider": "openrouter"})
    assert "The provider is down." in text(listed)


def test_the_test_chat_shows_answers_and_failures_and_can_be_cleared(tmp_path):
    def chat(connection, messages):
        if messages[-1]["content"] == "fail":
            raise AiError("No credit left.")
        return Reply("Paris", connection.model, 12, 3, 1.25)

    client, _, _ = web(tmp_path, chat=chat)
    form = {"ai_provider": "local", "ai_model": "qwen3:8b", "ai_url": ""}
    log = client.post("/setup/ai/chat/", {**form, "message": "Capital of France?"})
    shown = text(log)
    assert "Capital of France?" in shown and "Paris" in shown
    assert "qwen3:8b" in shown
    log = client.post("/setup/ai/chat/", {**form, "message": "fail"})
    assert "No credit left." in text(log)
    cleared = client.post("/setup/ai/chat/clear/")
    assert "Paris" not in text(cleared)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
