"""Bot accounts: the saved signed-in browser profiles a meeting bot starts from, behind a door and a key of their own."""
from . import accounts, defaults
from .door import PATHS, ROLE, Door

__all__ = ["PATHS", "ROLE", "Door", "accounts", "defaults"]
