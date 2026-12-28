"""The gateway every strategy uses to reach InvenTree."""

from .http import HttpGateway, http_gateway_factory
from .scope import Scope
from .shorten import NOTICE, shorten

__all__ = ["NOTICE", "HttpGateway", "Scope", "http_gateway_factory", "shorten"]
