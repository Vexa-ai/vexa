"""Identity: who a caller is and what they may do.

The entry points are `python -m vexa_identity` and `python -m vexa_identity.migrate`.
"""
from vexa_identity import app, schema, token_scope

__all__ = [
    "schema",
    "app",
    "token_scope",
]
