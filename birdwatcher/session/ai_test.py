"""
Contract tests for birdwatcher.session.ai.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.core.ai import PROVIDERS, AiError, ModelInfo, Reply, connect
from birdwatcher.session.ai import AI, FAILED, YOU, TestChat, describe, key_status

SECRET = "sk-or-v1-secret-test-key"


@pytest.mark.parametrize(
    ("provider", "saved", "environ", "says", "is_saved"),
    [
        (
            "openrouter",
            SECRET,
            {"OPENROUTER_API_KEY": "env"},
            "saved in Birdwatcher",
            True,
        ),
        (
            "openrouter",
            None,
            {"OPENROUTER_API_KEY": SECRET},
            "OPENROUTER_API_KEY",
            False,
        ),
        ("gemini", None, {}, "GEMINI_API_KEY", False),
        ("local", None, {}, "No key needed.", False),
        ("custom", None, {}, "No key needed (save one", False),
    ],
    ids=["saved-wins", "environment", "none-yet", "local", "custom"],
)
def test_the_key_status_says_which_key_is_used(
    provider, saved, environ, says, is_saved
):
    status = key_status(PROVIDERS[provider], saved, environ)
    assert says in status.text
    assert status.saved is is_saved
    assert SECRET not in status.text  # never the key itself


def test_the_key_status_names_the_env_file_a_key_comes_from(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"OPENROUTER_API_KEY={SECRET}\n", encoding="utf-8")
    status = key_status(PROVIDERS["openrouter"], None, {}, env_file)
    assert str(env_file) in status.text
    assert SECRET not in status.text
    assert not status.saved


@pytest.mark.parametrize(
    ("model", "described"),
    [
        (
            ModelInfo("r", "Free Models Router", 200_000, 0.0, 0.0),
            "Free Models Router · free · 200K tokens",
        ),
        (
            ModelInfo("o", "Opus", 1_000_000, 4.0, 20.0),
            "Opus · $4.00 in / $20.00 out per M · 1M tokens",
        ),
        (ModelInfo("x", None, None, None, None), ""),
    ],
)
def test_a_model_is_described_by_name_price_and_context(model, described):
    assert describe(model) == described


class FakeChat:
    """Answers with each outcome in turn (an exception is raised) and keeps a
    copy of each conversation sent."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.sent = []

    def __call__(self, connection, messages):
        self.sent.append([dict(message) for message in messages])
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def connection():
    return connect("local", "test/model", None)  # a provider that needs no key


def test_the_test_chat_sends_the_conversation_so_far():
    chat = FakeChat(
        Reply("Paris", "test/model", 12, 3, 1.25), Reply("Yes", "m", 20, 1, 0.5)
    )
    test = TestChat(chat)
    answer = test.send(connection(), "Capital of France?")
    assert (answer.role, answer.text) == (AI, "Paris")
    assert "test/model" in answer.details and "12 in" in answer.details
    test.send(connection(), "Sure?")
    assert [m["content"] for m in chat.sent[1]] == [
        "Capital of France?",
        "Paris",
        "Sure?",
    ]
    assert [line.role for line in test.lines] == [YOU, AI, YOU, AI]


def test_a_failed_message_is_reported_and_left_out_of_the_conversation():
    chat = FakeChat(AiError("No credit."), Reply("Hi", "m", 1, 1, 0.1))
    test = TestChat(chat)
    failed = test.send(connection(), "First")
    assert (failed.role, failed.text) == (FAILED, "No credit.")
    test.send(connection(), "Second")
    assert [m["content"] for m in chat.sent[1]] == ["Second"]


def test_clearing_starts_a_new_conversation():
    chat = FakeChat(Reply("A", "m", 1, 1, 0.1), Reply("B", "m", 1, 1, 0.1))
    test = TestChat(chat)
    test.send(connection(), "One")
    test.clear()
    assert test.lines == []
    test.send(connection(), "Two")
    assert [m["content"] for m in chat.sent[1]] == ["Two"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
