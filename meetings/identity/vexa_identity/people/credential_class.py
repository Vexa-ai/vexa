"""Which kind of credential a stored row is: a key anyone may ask for, or the session of a signed-in browser."""
from __future__ import annotations

from vexa_identity.schema.models import APIToken

KIND_KEY = "key"
KIND_SESSION = "session"


def credential_class_of(api_token: APIToken) -> str:
    """`session` for a row the session door minted; `key` for every other API key (legacy too)."""
    return KIND_SESSION if getattr(api_token, "kind", None) == KIND_SESSION else KIND_KEY
