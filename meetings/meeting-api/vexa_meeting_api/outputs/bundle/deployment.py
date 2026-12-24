"""Which deployment a bundle came from, without saying where that is."""
from __future__ import annotations

import hmac
from hashlib import sha256
from typing import Optional

DEPLOYMENT_ID_LABEL = b"vexa/meeting-bundle.v1/deployment-id"


def deployment_id(secret: Optional[str]) -> str:
    """This deployment's opaque, stable bundle identity: an HMAC of a fixed label under the
    deployment's own secret, so it is stable across restarts, differs between deployments, and
    cannot be turned back into the secret or into an address."""
    key = (secret or "").encode("utf-8")
    return hmac.new(key, DEPLOYMENT_ID_LABEL, sha256).hexdigest()[:32]
