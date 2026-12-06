"""
The setup page's AI MODEL tab: the provider and its details (the address for
a custom provider, which API key is used, the model, and a warning about the
model when it needs one), saving and forgetting a key, picking a model from
the provider's list, and a test chat. Nothing here is saved with the settings
until the setup page is; keys are saved at once, in the system keyring, and
never shown.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

from django.shortcuts import render
from django.views.decorators.http import require_POST

from birdwatcher.core.ai import CUSTOM, DEFAULT_PROVIDER, PROVIDERS, model_warning
from birdwatcher.session.ai import describe
from birdwatcher.ui.web.site import app_state


def _provider(request_values):
    provider_id = request_values.get("ai_provider", DEFAULT_PROVIDER)
    return PROVIDERS.get(provider_id) or PROVIDERS[DEFAULT_PROVIDER]


def provider_context(state, provider, model=None, url=None, key_problem=None):
    """
    What the AI MODEL tab shows for a provider.

    Args:
        state (AppState): The application state.
        provider (Provider): The provider chosen.
        model (str | None): The model typed; None means the one saved with
            this provider, or else its default model.
        url (str | None): The address typed; None means the saved one.
        key_problem (str | None): Why a key could not be saved, if it could not.

    Returns:
        dict: The template context.
    """
    config = state.config
    if model is None:
        same = config is not None and config.ai_provider == provider.id
        model = config.ai_model if same else provider.default_model
    if url is None:
        url = config.ai_url if config else ""
    return {
        "provider": provider,
        "model": model,
        "url": url,
        "custom": provider.id == CUSTOM,
        "key": state.key_status(provider.id),
        "key_problem": key_problem,
        "warning": model_warning(provider.id, model),
    }


def provider_details(request):
    """The tab's provider-dependent part, for the provider (and model) chosen."""
    values = request.GET
    model = values.get("ai_model")
    context = provider_context(app_state(), _provider(values), model=model or None)
    return render(request, "web/_ai_details.html", context)


@require_POST
def save_key(request):
    """Save the API key typed (key=) for the provider (ai_provider=)."""
    state = app_state()
    provider = _provider(request.POST)
    problem = state.save_key(provider.id, request.POST.get("key", ""))
    context = provider_context(state, provider, key_problem=problem)
    return render(request, "web/_ai_key.html", context)


@require_POST
def forget_key(request):
    """Forget the API key saved for the provider (ai_provider=)."""
    state = app_state()
    provider = _provider(request.POST)
    state.forget_key(provider.id)
    return render(request, "web/_ai_key.html", provider_context(state, provider))


def models(request):
    """The provider's models (ai_provider=, ai_url=), to pick one from."""
    state = app_state()
    provider = _provider(request.GET)
    found, problem = state.list_models(provider.id, request.GET.get("ai_url", ""))
    listed = [{"id": model.id, "about": describe(model)} for model in found]
    context = {"provider": provider, "models": listed, "problem": problem}
    return render(request, "web/_ai_models.html", context)


@require_POST
def chat(request):
    """Send a message (message=) to the provider and model on the page."""
    state = app_state()
    values = request.POST
    message = values.get("message", "").strip()
    if message:
        state.test_chat(
            _provider(values).id,
            values.get("ai_model", ""),
            values.get("ai_url", ""),
            message,
        )
    return render(request, "web/_ai_chat.html", {"lines": list(state.chat.lines)})


@require_POST
def clear_chat(request):
    """Start the test chat over."""
    state = app_state()
    state.chat.clear()
    return render(request, "web/_ai_chat.html", {"lines": []})
