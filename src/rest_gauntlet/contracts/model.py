from enum import StrEnum

from pydantic import Field, JsonValue, model_validator

from ._base import Contract


class Family(StrEnum):
    GPT = "gpt"
    CLAUDE = "claude"
    DEEPSEEK = "deepseek"
    QWEN = "qwen"
    MISTRAL = "mistral"


class Route(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OPENROUTER = "openrouter"

    @property
    def api_key_env(self) -> str:
        """Keys are read from the operating system environment, never from a file."""
        return f"{self.name}_API_KEY"


class ModelConfig(Contract):
    """One exact model. Entries are chosen at gate G2."""

    key: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]*$")
    family: Family
    route: Route
    model_id: str = Field(min_length=1)
    upstream: str | None = Field(default=None, description="Pinned OpenRouter provider")
    settings: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _pinned_upstream(self) -> ModelConfig:
        if (self.route is Route.OPENROUTER) != (self.upstream is not None):
            raise ValueError("set upstream for OpenRouter models, and only for them")
        return self
