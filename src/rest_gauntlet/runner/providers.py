"""The three provider routes, with pinned upstreams, no fallbacks and prompt caching on."""

import os
from collections.abc import AsyncIterator, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, Protocol, cast

import httpx2
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.profiles import merge_profile
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterModelProfile, OpenRouterProvider
from pydantic_ai.settings import ModelSettings

from rest_gauntlet.contracts import Family, ModelConfig, Route

from .recorder import RecordingTransport, RunRecorder

# Fixed here because the SDKs otherwise read an address from the environment, and the Claude
# desktop app sets one for Anthropic.
BASE_URLS = {
    Route.OPENAI: "https://api.openai.com/v1",
    Route.ANTHROPIC: "https://api.anthropic.com",
    Route.OPENROUTER: "https://openrouter.ai/api/v1",
}

# Only a backstop. The run's own time limit ends a slow request first.
REQUEST_SECONDS = 600.0

# The Anthropic client streams longer replies, and a stream has no single usage object to record.
MAX_TOKENS_LIMIT = 20_000
# OpenAI's does not, and OpenAI advises 25,000 for a model that reasons at length.
OPENAI_MAX_TOKENS_LIMIT = 25_000

# Each run ends its own prompt cache on the stable instructions, for the next run, and on the
# latest message, for the next turn. OpenAI marks the latest message by default.
_DEFAULTS: dict[Route, dict[str, Any]] = {
    Route.OPENAI: {
        "openai_cache_instructions": True,
        "openai_store": False,
        "openai_truncation": "disabled",
    },
    Route.ANTHROPIC: {"anthropic_cache_instructions": "5m", "anthropic_cache": "5m"},
    Route.OPENROUTER: {},
}
_QWEN_DEFAULTS = {"openrouter_cache_instructions": True, "openrouter_cache_messages": True}

# Each of these could switch model or upstream, retry unseen, drop context, share state between
# runs or, for prompt_cache_options, buy a cache lifetime the usage record cannot hold.
_FORBIDDEN = {
    "anthropic_container",
    "anthropic_previous_message_id",
    "extra_body",
    "extra_headers",
    "max_retries",
    "openai_conversation_id",
    "openai_previous_response_id",
    "openai_prompt_cache_options",
    "openai_transport",
    "openrouter_models",
    "openrouter_preset",
    "openrouter_provider",
    "openrouter_transforms",
}


class ModelFactory(Protocol):
    """Opens a model for one run, reporting to that run's recorder."""

    def __call__(
        self, config: ModelConfig, recorder: RunRecorder
    ) -> AbstractAsyncContextManager[Model]: ...

    def check(self, config: ModelConfig) -> None:
        """Raises if this model could not run, without sending anything."""
        ...


def check_config(config: ModelConfig) -> int:
    """Raises ValueError for settings the benchmark cannot allow. Returns max_tokens."""
    if bad := sorted(_FORBIDDEN & set(config.settings)):
        raise ValueError(f"{config.key}: settings not allowed: {', '.join(bad)}")
    max_tokens = config.settings.get("max_tokens")
    most = OPENAI_MAX_TOKENS_LIMIT if config.route is Route.OPENAI else MAX_TOKENS_LIMIT
    if not isinstance(max_tokens, int) or not 0 < max_tokens <= most:
        raise ValueError(f"{config.key}: set max_tokens between 1 and {most}")
    return max_tokens


def request_settings(config: ModelConfig) -> ModelSettings:
    settings = dict(_DEFAULTS[config.route])
    if config.family is Family.QWEN:
        settings |= _QWEN_DEFAULTS
    settings |= config.settings
    if config.route is Route.OPENROUTER:
        settings["openrouter_provider"] = {
            "only": [config.upstream],
            "allow_fallbacks": False,
            "require_parameters": True,
        }
        # Otherwise OpenRouter may shorten a prompt that does not fit.
        settings["extra_body"] = {"plugins": [{"id": "context-compression", "enabled": False}]}
    return cast(ModelSettings, settings)


class ProviderModels:
    """The real ModelFactory. Use as a context manager to close its connections."""

    def __init__(
        self,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        environ: Mapping[str, str] = os.environ,
    ) -> None:
        self._transport = transport or httpx2.AsyncHTTPTransport()
        self._environ = environ

    async def __aenter__(self) -> ProviderModels:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._transport.aclose()

    def check(self, config: ModelConfig) -> None:
        check_config(config)
        self._key(config)

    def _key(self, config: ModelConfig) -> str:
        for name in ("ANTHROPIC_CUSTOM_HEADERS", "OPENAI_CUSTOM_HEADERS"):
            if self._environ.get(name):
                raise ValueError(f"{name} is set and would change requests. Unset it first")
        key = self._environ.get(config.route.api_key_env, "").strip()
        if not key:
            raise ValueError(f"{config.route.api_key_env} is not set in this environment")
        return key

    @asynccontextmanager
    async def __call__(self, config: ModelConfig, recorder: RunRecorder) -> AsyncIterator[Model]:
        max_tokens = check_config(config)
        key = self._key(config)
        transport = RecordingTransport(self._transport, recorder, max_tokens)
        async with httpx2.AsyncClient(transport=transport, timeout=REQUEST_SECONDS) as client:
            yield _model(config, key, client)


def _model(config: ModelConfig, key: str, client: httpx2.AsyncClient) -> Model:
    settings = request_settings(config)
    base_url = BASE_URLS[config.route]
    if config.route is Route.ANTHROPIC:
        anthropic = AsyncAnthropic(
            api_key=key,
            base_url=base_url,
            http_client=client,
            max_retries=0,
            timeout=REQUEST_SECONDS,
        )
        return AnthropicModel(
            config.model_id,
            provider=AnthropicProvider(anthropic_client=anthropic),
            settings=settings,
        )
    openai = AsyncOpenAI(
        api_key=key, base_url=base_url, http_client=client, max_retries=0, timeout=REQUEST_SECONDS
    )
    if config.route is Route.OPENAI:
        return OpenAIResponsesModel(
            config.model_id, provider=OpenAIProvider(openai_client=openai), settings=settings
        )
    profile = OpenRouterProvider.model_profile(config.model_id)
    if config.family is Family.QWEN:
        # Pydantic AI drops cache markers for Qwen, but Alibaba only caches where one is set.
        profile = merge_profile(
            profile,
            OpenRouterModelProfile(
                openrouter_supports_cache_control=True, openrouter_max_cache_points=4
            ),
        )
    return OpenRouterModel(
        config.model_id,
        provider=OpenRouterProvider(openai_client=openai),
        profile=profile,
        settings=settings,
    )
