"""The public keys a consumer trusts, read from one of its settings."""
from __future__ import annotations

import json
import logging
from typing import Optional

log = logging.getLogger("vexa_meeting_api.bots.hot.signed")


def trusted_keys(raw: Optional[str], *, name: str) -> dict:
    """A JSON list of {"id", "ed25519_public_pem"} as {id: public key}. ``name`` is the setting it came from. A
    list that cannot be read is logged and trusts nothing."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    out: dict = {}
    try:
        for k in json.loads(raw) if raw and raw.strip() else []:
            key = load_pem_public_key(k["ed25519_public_pem"].encode())
            if not isinstance(key, Ed25519PublicKey):
                raise ValueError(f"{k['id']}: not an Ed25519 key")
            out[k["id"]] = key
    except Exception as e:  # noqa: BLE001 — a bad key list trusts nothing
        log.error("signed_hot: %s is not a key list (%s: %s); no document is accepted", name, type(e).__name__, e)
        return {}
    return out
