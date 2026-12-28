"""Shared contracts, frozen at gate G1. See docs/contracts.md before changing one."""

from .answer import (
    Answered,
    AnswerKind,
    AnswerSpec,
    ClarificationReason,
    FieldSpec,
    FinalAnswer,
    FormatError,
    ListSpec,
    NeedsClarification,
    ScalarSpec,
    Unavailable,
    UnavailableReason,
    describe_answer_format,
    parse_answer,
)
from .case import Case, CaseKey, Category, ReferenceRequest
from .gateway import (
    ApiGateway,
    GatewayEvent,
    GatewayFactory,
    GatewayOutcome,
    GatewayResponse,
    Query,
    RequestDenied,
    TargetRequestFailed,
)
from .ids import RunKey, Split, StrategyId
from .limits import BudgetExceeded, LimitName, Limits
from .model import Family, ModelConfig, Route
from .run import RunLoop, RunOutcome, RunRecord, ToolCallRecord
from .scope import ALLOWED_PATHS, STATUS_CLASSES, in_scope
from .spec import Operation, ReducedSpec
from .strategy import Strategy, StrategyBundle, StrategyContext
from .usage import UsageRecord

__all__ = [
    "ALLOWED_PATHS",
    "STATUS_CLASSES",
    "AnswerKind",
    "AnswerSpec",
    "Answered",
    "ApiGateway",
    "BudgetExceeded",
    "Case",
    "CaseKey",
    "Category",
    "ClarificationReason",
    "Family",
    "FieldSpec",
    "FinalAnswer",
    "FormatError",
    "GatewayEvent",
    "GatewayFactory",
    "GatewayOutcome",
    "GatewayResponse",
    "LimitName",
    "Limits",
    "ListSpec",
    "ModelConfig",
    "NeedsClarification",
    "Operation",
    "Query",
    "ReducedSpec",
    "ReferenceRequest",
    "RequestDenied",
    "Route",
    "RunKey",
    "RunLoop",
    "RunOutcome",
    "RunRecord",
    "ScalarSpec",
    "Split",
    "Strategy",
    "StrategyBundle",
    "StrategyContext",
    "StrategyId",
    "TargetRequestFailed",
    "ToolCallRecord",
    "Unavailable",
    "UnavailableReason",
    "UsageRecord",
    "describe_answer_format",
    "in_scope",
    "parse_answer",
]
