"""Where a person's bots send each participant's live sound (participant-audio.v1), and the secret both ends
prove they hold.
"""
import secrets
from typing import Optional
from urllib.parse import urlsplit

from pydantic import BaseModel

from vexa_identity.people.masking import mask_secret
from vexa_shared.outbound_url import SSRFError, validate_url

KEY = "participant_audio"
URL_MAX_CHARS = 2048


class ParticipantAudioUpdate(BaseModel):
    url: str


class AddressRefused(ValueError):
    """An address the sound is never sent to. The message is safe to show the person who gave it."""


def checked_address(raw: str) -> str:
    """The address as it is saved, or ``AddressRefused``. The host name is resolved and checked again by the
    bot at every connection; here only what is wrong as written is refused, so the person sees it now."""
    url = raw.strip()
    try:
        parts = urlsplit(url)
        host, _port = parts.hostname, parts.port
    except ValueError:
        raise AddressRefused("url is not a valid address") from None
    if len(url) > URL_MAX_CHARS or any(c.isspace() or not c.isprintable() for c in url):
        raise AddressRefused("url is not a valid address")
    if parts.scheme.lower() != "wss" or not host:
        raise AddressRefused("url must start with wss://")
    if "@" in parts.netloc or "?" in url or "#" in url:
        raise AddressRefused("url must carry no user name, password, query or fragment: "
                             "the receiver proves itself with the secret, never with a key in its address")
    try:
        validate_url("https" + url[len("wss"):], what="url", resolve=False)
    except SSRFError as refused:
        raise AddressRefused(str(refused)) from None
    return "wss" + url[len("wss"):]


def new_setting(url: str) -> dict:
    """A saved address with a secret of its own: a receiver that held the last one proves nothing with it."""
    return {"url": url, "secret": secrets.token_urlsafe(32)}


def view(data: dict) -> dict:
    """What a read shows: the address, and the secret masked to its last 4 characters."""
    saved = _saved(data)
    return {"url": saved.get("url"), "secret_set": bool(saved.get("secret")),
            "secret": mask_secret(saved.get("secret"))}


def for_bot_context(data: dict) -> Optional[dict]:
    """The address and the secret for a bot's start; None when no address is saved."""
    saved = _saved(data)
    return {"url": saved["url"], "secret": saved["secret"]} if saved.get("url") and saved.get("secret") else None


def _saved(data: dict) -> dict:
    saved = data.get(KEY)
    return saved if isinstance(saved, dict) else {}
