"""
The AI model settings as the setup page shows them: which API key is in use,
how a model is described, and a test chat to try a provider and model.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import logging
import threading
from dataclasses import dataclass

from birdwatcher.core.ai import LOCAL, SAVED_SOURCE, AiError, find_key

_log = logging.getLogger(__name__)  # never given a key's value

MILLION, THOUSAND = 1_000_000, 1_000
YOU, AI, FAILED = "you", "ai", "error"  # ChatLine roles


@dataclass(frozen=True)
class KeyStatus:
    """
    Which API key a provider would use.

    Attributes:
        text (str): Says so for people; never contains a key.
        saved (bool): Whether a key is saved in Birdwatcher for the provider
            (so it can be forgotten).
    """

    text: str
    saved: bool


def key_status(provider, saved, environ, env_file=None):
    """
    Which API key a provider would use: one saved in Birdwatcher, else the
    provider's environment variable, else that variable in the .env file
    (core.ai.find_key). Never shows the key.

    Args:
        provider (Provider): The provider (core.ai.PROVIDERS).
        saved (str | None): The key saved for it, if any.
        environ (Mapping[str, str]): The environment variables.
        env_file (Path | None): The .env file looked in.

    Returns:
        KeyStatus: The key in use, or that none is set or needed.
    """
    is_saved = bool(saved and saved.strip())
    key = find_key(provider, saved, environ, env_file)
    if key is not None and key.source == SAVED_SOURCE:
        text = "Using the key saved in Birdwatcher (in the system keyring)."
    elif key is not None and key.source == provider.key_variable:
        text = f"Using the {key.source} environment variable."
    elif key is not None:
        text = f"Using {key.source}."
    elif provider.needs_key:
        text = (
            f"No key yet: set the {provider.key_variable} environment variable "
            "(or put it in a .env file where Birdwatcher starts), or save one here."
        )
    elif provider.id == LOCAL:
        text = "No key needed."
    else:
        text = "No key needed (save one if the address asks for it)."
    return KeyStatus(text, is_saved)


def describe(model):
    """
    A model's name, price and context length in a few words.

    Args:
        model (ModelInfo): The model.

    Returns:
        str: For example "Free Models Router · free · 200K tokens", leaving
            out what the provider does not list ("" when it lists nothing).
    """
    parts = [model.name] if model.name else []
    if model.input_price is not None and model.output_price is not None:
        if model.input_price == 0 and model.output_price == 0:
            parts.append("free")
        else:
            parts.append(
                f"${model.input_price:.2f} in / ${model.output_price:.2f} out per M"
            )
    if model.context_length:
        parts.append(f"{_tokens(model.context_length)} tokens")
    return " · ".join(parts)


def _tokens(count):
    if count >= MILLION:
        return f"{count / MILLION:.3g}M"
    if count >= THOUSAND:
        return f"{count // THOUSAND}K"
    return str(count)


@dataclass(frozen=True)
class ChatLine:
    """
    One line of the test chat.

    Attributes:
        role (str): YOU, AI or FAILED.
        text (str): The message, the answer, or why it failed.
        details (str): For an answer, the model that answered, its token
            counts and its time; else "".
    """

    role: str
    text: str
    details: str = ""


class TestChat:
    """
    A conversation for trying a provider and model: each message goes with
    the conversation so far; a message that fails is left out of it.

    Args:
        send_chat (Callable[[Connection, list[dict]], Reply]): Sends a
            conversation (core.ai.chat); raises AiError.
    """

    __test__ = False  # a class named Test* that pytest must not collect

    def __init__(self, send_chat):
        self._send_chat = send_chat
        self._lock = threading.Lock()
        self._history = []
        self.lines = []

    def send(self, connection, message):
        """
        Send a message, with the conversation so far, and wait for the answer.

        Args:
            connection (Connection): The model to ask.
            message (str): The message.

        Returns:
            ChatLine: The answer (AI) or why it failed (FAILED); both lines
                are kept in `lines` after the message (YOU).
        """
        with self._lock:
            history = list(self._history)
            self.lines.append(ChatLine(YOU, message))
        conversation = [*history, {"role": "user", "content": message}]
        try:
            reply = self._send_chat(connection, conversation)
        except AiError as error:
            _log.info("test chat with %s failed: %s", connection.model, error)
            line = ChatLine(FAILED, str(error))
        else:
            details = [reply.model]
            if reply.input_tokens is not None:
                details.append(f"{reply.input_tokens} in")
            if reply.output_tokens is not None:
                details.append(f"{reply.output_tokens} out")
            details.append(f"{reply.seconds:.1f} s")
            line = ChatLine(AI, reply.text, " · ".join(details))
            with self._lock:
                answer = {"role": "assistant", "content": reply.text}
                self._history = [*conversation, answer]
        with self._lock:
            self.lines.append(line)
        return line

    def clear(self):
        """Start a new conversation."""
        with self._lock:
            self._history = []
            self.lines = []
