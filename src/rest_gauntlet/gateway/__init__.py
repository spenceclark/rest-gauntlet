"""The gateway every strategy uses to reach InvenTree."""

from .http import HttpGateway, http_gateway_factory
from .scope import ALLOWED_PREFIXES, Scope

__all__ = ["ALLOWED_PREFIXES", "HttpGateway", "Scope", "http_gateway_factory"]
