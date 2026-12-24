"""An account as a route may show it: every stored credential left out or masked."""
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, field_serializer

from vexa_identity.people.masking import mask_secret, masked_feed


class UserResponse(BaseModel):
    id: int
    email: str
    name: Optional[str] = None
    max_concurrent_bots: int
    data: Dict[str, Any] = Field(default_factory=dict)

    @field_serializer("data")
    def omit_stored_secrets(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """The account's data with no stored credential in it — this is every `/admin/users*` read.
        The webhook secret is left out; the model key, the transcription token and the secret of
        ``participant_audio`` (a later release may have stored one) become ``<field>_set`` plus the masked tail
        ``/user/webhook`` shows; a calendar feed URL becomes
        ``ics_url_set`` plus its masked form. The internal-tier routes are where services read them."""
        out = {key: value for key, value in data.items() if key != "webhook_secret"}
        for key, field in (("model_prefs", "api_key"), ("transcription_prefs", "token"),
                           ("participant_audio", "secret")):
            prefs = out.get(key)
            if isinstance(prefs, dict) and field in prefs:
                prefs = dict(prefs)
                secret = prefs.pop(field)
                prefs[f"{field}_set"] = bool(secret)
                prefs[field] = mask_secret(secret if isinstance(secret, str) else None)
                out[key] = prefs
        if isinstance(out.get("calendar_connections"), list):
            out["calendar_connections"] = [masked_feed(c) if isinstance(c, dict) else c
                                           for c in out["calendar_connections"]]
        if "calendar_ics_url" in out:
            out.update(masked_feed({"ics_url": out.pop("calendar_ics_url")}, prefix="calendar_"))
        return out

    model_config = {"from_attributes": True}
