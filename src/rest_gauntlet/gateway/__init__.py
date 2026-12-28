"""The gateway every strategy uses to reach InvenTree."""

from .http import HttpGateway, http_gateway_factory
from .scope import Scope

__all__ = ["HttpGateway", "Scope", "http_gateway_factory"]
