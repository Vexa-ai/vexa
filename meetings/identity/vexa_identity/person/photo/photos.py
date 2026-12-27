"""Which photo a person has: their own upload, else their sign-in provider's, else their Gravatar.

    upload     the person chose it themselves
    provider   the picture their sign-in provider holds for them, fetched at sign-in and re-checked
    gravatar   their Gravatar, only when one exists, checked at sign-in and cached
    (none)     the client draws a deterministic monogram and colour

The first one present wins; removing the upload falls back to the next. No caller hands identity
another person's picture: the sign-in route takes a URL or a token, never bytes, and identity fetches
the picture itself, through the outbound URL guard. The only bytes that come from outside are the
person's own upload, with the person's own credential. Every fetch is made for an account, at that
account's own sign-in, to the provider it signed in with or to Gravatar for its own address.

The bytes live in the object store (`storage`); the `person_photos` row keeps the key, the SHA-256
and the type.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Awaitable, Callable, Dict, Optional, Protocol, Tuple

from vexa_identity.person.photo.cleaning import CONTENT_TYPES, MAX_BYTES, Refused, clean

#: Precedence, first wins.
SOURCES: Tuple[str, ...] = ("upload", "provider", "gravatar")
#: The sign-in providers whose photo identity takes.
PROVIDERS = frozenset({"google", "microsoft", "oidc"})
#: A provider photo is fetched again at sign-in when its address changed, or after this long.
PROVIDER_RECHECK_S = 7 * 86400
#: A Gravatar answer, a miss included, is reused for this long before sign-in asks again.
GRAVATAR_RECHECK_S = 7 * 86400
#: Microsoft Graph: who the token is, and their photo. Fixed hosts, never a caller's URL.
GRAPH_ME = "https://graph.microsoft.com/v1.0/me?$select=id"
GRAPH_PHOTO = "https://graph.microsoft.com/v1.0/me/photos/240x240/$value"
#: Google's pictures are served from here; a "google" URL anywhere else is not Google's picture.
GOOGLE_PICTURE_HOST = ".googleusercontent.com"


#: ``fetch(url, headers)`` → the body, or None.
Fetch = Callable[..., Awaitable[Optional[bytes]]]


class Store(Protocol):
    """Where photos live. ``rows`` answers ``{source: meta}``; meta is ``content_type``, ``sha256``
    (both empty for a remembered miss), ``origin``, ``provider``, ``checked_at``, ``updated_at`` —
    never the bytes. ``put`` stores meta and, when given, the cleaned bytes; ``read`` gets them."""

    async def rows(self, user_id: int) -> Dict[str, dict]: ...
    async def put(self, user_id: int, source: str, meta: dict, body: Optional[bytes]) -> None: ...
    async def drop(self, user_id: int, source: str) -> None: ...
    async def read(self, user_id: int, source: str, meta: dict) -> Optional[bytes]: ...


def _meta(body: bytes, ctype: str, *, origin: str = "", provider: str = "", now: float) -> dict:
    return {"content_type": ctype, "sha256": hashlib.sha256(body).hexdigest(),
            "origin": origin, "provider": provider, "checked_at": now, "updated_at": now}


def _digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def has_image(meta: Optional[dict]) -> bool:
    return bool(meta) and meta.get("content_type") in CONTENT_TYPES and bool(meta.get("sha256"))


# ── which one is shown ───────────────────────────────────────────────────────────────────────────
def pick(rows: Dict[str, dict]) -> Optional[Tuple[str, dict]]:
    """The photo shown for a person: the first source in ``SOURCES`` holding an image."""
    for source in SOURCES:
        if has_image((rows or {}).get(source)):
            return source, rows[source]
    return None


def describe(rows: Dict[str, dict]) -> dict:
    """What the person is told about their own photo — never the bytes."""
    got = pick(rows)
    if not got:
        return {"photo": None, "sources": []}
    source, row = got
    out = {"source": source, "version": str(row.get("sha256") or "")[:12],
           "updated_at": row.get("updated_at")}
    if source == "provider" and row.get("provider"):
        out["provider"] = row["provider"]
    return {"photo": out, "sources": [s for s in SOURCES if has_image(rows.get(s))]}


# ── the person's own upload ──────────────────────────────────────────────────────────────────────
async def upload(store: Store, user_id: int, body: bytes, *, now: Optional[float] = None) -> dict:
    data, ctype = clean(body)
    await store.put(user_id, "upload", _meta(data, ctype, now=now or time.time()), data)
    return describe(await store.rows(user_id))


async def remove_upload(store: Store, user_id: int) -> dict:
    await store.drop(user_id, "upload")
    return describe(await store.rows(user_id))


# ── at sign-in ───────────────────────────────────────────────────────────────────────────────────
def gravatar_url(email: str) -> str:
    """Gravatar for one address: SHA-256 of the trimmed, lower-cased address; ``d=404`` so a person
    with no Gravatar is a 404, never a generated cartoon."""
    digest = hashlib.sha256((email or "").strip().lower().encode("utf-8")).hexdigest()
    return f"https://gravatar.com/avatar/{digest}?d=404&s=256"


def _picture_url_ok(provider: str, url: str) -> bool:
    if not url.startswith("https://") or len(url) > 2048:
        return False
    if provider == "google":
        from urllib.parse import urlsplit  # noqa: PLC0415
        host = (urlsplit(url).hostname or "").lower()
        return host.endswith(GOOGLE_PICTURE_HOST)
    return True


def _bound_oid(bound_subjects: Optional[dict]) -> str:
    """The Microsoft object id this account is bound to (``microsoft:<tid>:<oid>``), or ""."""
    subject = str((bound_subjects or {}).get("microsoft") or "")
    parts = subject.split(":")
    return parts[2].lower() if len(parts) == 3 and parts[0] == "microsoft" else ""


async def _microsoft_photo(token: str, bound_subjects: Optional[dict], fetch: Fetch) -> Optional[bytes]:
    """Microsoft's photo for THIS account: Graph is asked who the token is, and only when that is
    the Microsoft identity bound to the account is the photo fetched with it. The token is used for
    these two requests and never stored or logged."""
    oid = _bound_oid(bound_subjects)
    if not token or not oid:
        return None
    auth = {"Authorization": f"Bearer {token}"}
    me = await fetch(GRAPH_ME, auth)
    try:
        who = str(json.loads(me or b"{}").get("id") or "").lower()
    except (ValueError, AttributeError):
        return None
    if who != oid:
        return None
    return await fetch(GRAPH_PHOTO, auth)


async def at_signin(store: Store, user_id: int, *, email: str, provider: str = "", url: str = "",
                    access_token: str = "", bound_subjects: Optional[dict] = None, fetch: Fetch,
                    gravatar: bool = True, now: Optional[float] = None) -> dict:
    """What one sign-in teaches identity about this person's photo. Returns ``{"provider": …,
    "gravatar": …}`` naming what happened to each (``stored``, ``same``, ``removed``, ``kept``,
    ``refused``, ``none``, ``skipped``, ``miss``).

    * ``google`` / ``oidc`` with ``url`` (the provider's https picture; Google's must be on
      googleusercontent.com): identity fetches it through the outbound guard.
    * ``microsoft`` with ``access_token`` (the sign-in's own): identity asks Graph who the token is
      and fetches the photo only when that is the Microsoft identity bound to this account.
    * Re-fetched only when its source changed or ``PROVIDER_RECHECK_S`` passed. A sign-in through
      the provider that wrote the stored photo, now carrying none, removes it.
    * Gravatar is asked only when neither an upload nor a provider photo exists, only for this
      account's own address, and at most once per ``GRAVATAR_RECHECK_S`` (a miss is remembered)."""
    now = now if now is not None else time.time()
    rows = await store.rows(user_id)
    out = {"provider": "none", "gravatar": "skipped"}
    if provider and provider in PROVIDERS:
        held = rows.get("provider")
        if provider == "microsoft":
            origin = _digest("graph:" + _bound_oid(bound_subjects)) if access_token else ""
        else:
            origin = _digest(url) if url else ""
        if not origin:
            if held and held.get("provider") == provider:
                await store.drop(user_id, "provider")
                rows.pop("provider", None)
                out["provider"] = "removed"
            elif held:
                out["provider"] = "kept"
        elif held and held.get("origin") == origin and held.get("provider") == provider \
                and now - float(held.get("checked_at") or 0) < PROVIDER_RECHECK_S:
            out["provider"] = "same"
        else:
            body: Optional[bytes] = None
            if provider == "microsoft":
                body = await _microsoft_photo(access_token, bound_subjects, fetch)
            elif _picture_url_ok(provider, url):
                body = await fetch(url, None)
            try:
                if not body:
                    raise Refused("no picture")
                data, ctype = clean(body)
                meta = _meta(data, ctype, origin=origin, provider=provider, now=now)
                await store.put(user_id, "provider", meta, data)
                rows["provider"] = meta
                out["provider"] = "stored"
            except Refused:
                out["provider"] = "refused"
    if not gravatar or not email or "@" not in email:
        return out
    if has_image(rows.get("upload")) or has_image(rows.get("provider")):
        return out
    held = rows.get("gravatar")
    if held and now - float(held.get("checked_at") or 0) < GRAVATAR_RECHECK_S:
        out["gravatar"] = "same" if has_image(held) else "miss"
        return out
    origin = _digest(email.strip().lower())
    body = await fetch(gravatar_url(email), None)
    try:
        if not body:
            raise Refused("no gravatar")
        data, ctype = clean(body)
        await store.put(user_id, "gravatar", _meta(data, ctype, origin=origin, now=now), data)
        out["gravatar"] = "stored"
    except Refused:
        miss = {"content_type": "", "sha256": "", "origin": origin, "provider": "",
                "checked_at": now, "updated_at": now}
        await store.put(user_id, "gravatar", miss, None)
        out["gravatar"] = "miss"
    return out


# ── the one outbound fetch ───────────────────────────────────────────────────────────────────────
async def fetch_image(url: str, headers: Optional[dict] = None, *, transport: Any = None,
                      timeout: float = 5.0) -> Optional[bytes]:
    """GET one URL through the outbound-URL guard (every hop checked and pinned,
    redirects included). ``None`` on a non-200, an error, or a body over ``MAX_BYTES``. ``headers``
    carries a bearer for Graph only; it is never logged."""
    import httpx

    from vexa_shared.outbound_url import SSRFError, build_pinned_transport, validate_url_async

    try:
        url = (await validate_url_async(url, what="photo URL")).url
    except SSRFError:
        return None
    try:
        async with httpx.AsyncClient(transport=transport or build_pinned_transport(), timeout=timeout,
                                     follow_redirects=True, max_redirects=3) as client:
            async with client.stream("GET", url, headers={"Accept": "image/png,image/jpeg,image/webp,application/json",
                                                          **(headers or {})}) as r:
                if r.status_code != 200:
                    return None
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES:
                        return None
                return bytes(buf)
    except (httpx.HTTPError, SSRFError, OSError, ValueError):
        return None
