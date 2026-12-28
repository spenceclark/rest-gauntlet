"""Stand-ins that let each track work without InvenTree or paid model calls.

Nothing here is used in the pilot or the scored benchmark.
"""

from .api import stub_api_transport, stub_spec
from .gateway import StubGateway, stub_gateway_factory
from .loop import StubRunLoop
from .model import STUB_MODEL, scripted_model
from .strategy import StubStrategy

__all__ = [
    "STUB_MODEL",
    "StubGateway",
    "StubRunLoop",
    "StubStrategy",
    "scripted_model",
    "stub_api_transport",
    "stub_gateway_factory",
    "stub_spec",
]
