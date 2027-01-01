"""After an edit, lock the register and write C's and D's files again:

uv run python -m rest_gauntlet.legacy.facts
"""

from rest_gauntlet.facts.register import digest

from . import LOCK_PATH, REGISTER_PATH, outputs, parse

raw = REGISTER_PATH.read_bytes()
register = parse(raw)
files = outputs(register)  # before the lock, so that a mistake leaves everything as it was
for path, data in files.items():
    path.write_bytes(data)
    print(f"{path.name}: {len(data):,} bytes")
LOCK_PATH.write_bytes(f"{digest(raw)}\n".encode())
print(f"locked {len(register.facts)} facts: {digest(raw)}")
