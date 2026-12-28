from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """Base for every shared record: immutable, and unknown fields are errors."""

    model_config = ConfigDict(frozen=True, extra="forbid")
