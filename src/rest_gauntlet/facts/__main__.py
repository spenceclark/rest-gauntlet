"""Lock the register again after an edit: uv run python -m rest_gauntlet.facts"""

import yaml

from .register import LOCK_PATH, REGISTER_PATH, Register, digest

raw = REGISTER_PATH.read_bytes()
register = Register.model_validate(yaml.safe_load(raw))
LOCK_PATH.write_bytes(f"{digest(raw)}\n".encode())
print(f"locked {len(register.facts)} facts: {digest(raw)}")
