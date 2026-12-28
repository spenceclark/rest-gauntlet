"""A scripted model: it replays fixed turns and makes no network calls."""

from collections.abc import Sequence

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from rest_gauntlet.contracts import Family, ModelConfig, Route

STUB_MODEL = ModelConfig(key="stub", family=Family.GPT, route=Route.OPENAI, model_id="stub")


def scripted_model(turns: Sequence[str | ToolCallPart]) -> FunctionModel:
    """Each turn is final text or one tool call. The last turn repeats if asked again."""

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        done = sum(isinstance(m, ModelResponse) for m in messages)
        turn = turns[min(done, len(turns) - 1)]
        return ModelResponse(parts=[TextPart(turn) if isinstance(turn, str) else turn])

    return FunctionModel(reply)
