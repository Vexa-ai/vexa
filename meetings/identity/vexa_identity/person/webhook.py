"""A person's webhook: where their meeting events are posted, the secret they are signed with, and which
events they asked for.
"""
from typing import Dict, Optional

from pydantic import BaseModel

from vexa_identity.people.masking import mask_secret


class WebhookUpdate(BaseModel):
    webhook_url: str
    webhook_secret: Optional[str] = None
    webhook_events: Optional[Dict[str, bool]] = None


# --- user tier: webhook self-serve (writes to user.data JSONB) ---
def webhook_view(data: dict) -> dict:
    """The webhook config as both the read and the write answer it: the URL, the events, and
    whether a secret is set (masked to its last 4 chars). Nothing else in ``users.data`` — a key
    scoped to bots or transcripts reads its own webhook here, never the account's stored model
    key, transcription token or calendar feed URLs."""
    secret = data.get("webhook_secret")
    return {
        "webhook_url": data.get("webhook_url"),
        "webhook_secret_set": bool(secret),
        "webhook_secret": mask_secret(secret),
        "webhook_events": data.get("webhook_events"),
    }
