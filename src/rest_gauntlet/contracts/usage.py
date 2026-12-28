from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import Field, JsonValue, model_validator

from ._base import Contract

type Tokens = Annotated[int, Field(ge=0)] | None


class UsageRecord(Contract):
    """One model request, including failed ones. Unknown values stay None, never zero.

    The five input counts do not overlap: a provider that reports cached tokens inside its
    input total must be mapped before this record is built. `reasoning_tokens` is a subset
    of `output_tokens`, so never add the two.
    """

    route: str
    model_id: str
    upstream: str | None = None
    request_id: str | None = None
    started_at: datetime
    finished_at: datetime
    error: str | None = None
    uncached_input_tokens: Tokens = None
    cache_read_tokens: Tokens = None
    cache_write_5m_tokens: Tokens = None
    cache_write_30m_tokens: Tokens = None
    cache_write_1h_tokens: Tokens = None
    output_tokens: Tokens = None
    reasoning_tokens: Tokens = None
    provider_cost: Decimal | None = Field(default=None, ge=0)
    provider_cost_currency: str | None = None
    native: dict[str, JsonValue] = Field(
        default_factory=dict, description="Redacted usage fields exactly as the provider sent them"
    )

    @model_validator(mode="after")
    def _consistent(self) -> UsageRecord:
        if (
            self.reasoning_tokens is not None
            and self.output_tokens is not None
            and self.reasoning_tokens > self.output_tokens
        ):
            raise ValueError("reasoning_tokens is a subset of output_tokens")
        if (self.provider_cost is None) != (self.provider_cost_currency is None):
            raise ValueError("provider_cost needs a currency")
        return self
