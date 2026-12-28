"""REST Gauntlet: six ways to give an agent an existing REST API."""

import os

# Keep Pydantic AI from printing a banner or checking the network for updates during runs.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
