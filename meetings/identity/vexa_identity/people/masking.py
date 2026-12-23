"""How a stored credential is shown: never its value, only that it is set and a masked tail."""
from typing import Optional
from urllib.parse import urlparse


def mask_secret(secret: Optional[str]) -> Optional[str]:
    """The webhook-secret masking rule: never echo a stored secret in the clear — last 4 chars
    behind asterisks, enough to recognize WHICH secret is set."""
    if not secret:
        return None
    return "********" + (secret[-4:] if len(secret) > 8 else "")


def masked_feed(connection: dict, *, prefix: str = "") -> dict:
    """A calendar connection with its feed URL (a credential) replaced by whether one is set and the
    masked form the calendar routes show (host and the last four characters)."""
    out = {k: v for k, v in connection.items() if k != "ics_url"}
    url = connection.get("ics_url") if isinstance(connection.get("ics_url"), str) else ""
    out[f"{prefix}ics_url_set"] = bool(url)
    out[f"{prefix}ics_url_masked"] = f"{urlparse(url).hostname or ''}/…{url[-4:]}" if url else None
    return out
