"""The admin-api FastAPI surface — v0.12 carve of `services/admin-api/app/main.py`.

Derived (re-read, reimplemented clean) — the load-bearing identity surface that O-STACK-3
exercises:

  3 auth tiers (parent §):
    - admin   : `X-Admin-API-Key` == ADMIN_API_TOKEN (hmac.compare_digest)  → user/token CRUD
    - user    : `X-API-Key` resolves to an APIToken with a valid scope       → /user/* self-serve
    - internal: `X-Internal-Secret` == INTERNAL_API_SECRET, FAIL-CLOSED      → /internal/validate

  /internal/validate (the gateway's authz oracle) lives in `validate.py`, the platform-settings door
  in `platform_settings.py`, and the internal tier's checks in `internal_tier.py`; this module
  assembles them with the routes below.

  Token mint: scoped {bot,tx,browser}. Scopes via JSON body `{"scopes":["bot","tx"]}` or
  query `?scopes=bot,tx` / `?scope=bot` (body wins when present). Optional `name` /
  `expires_in` in body or query; an invalid scope → 422. A JSON body with unknown fields
  is refused (422) — never silently dropped (#922).
"""
import hmac
import logging
import os
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response, Security, status
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator
from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..schema.models import (APIToken, Meeting, MeetingSession, PersonPhoto, PlatformSetting,
                             Transcription, User)
from ..token_hash import token_hash
from ..token_scope import VALID_SCOPES, generate_prefixed_token
from .. import obs
from .db import get_db
from . import events as events_mod
from . import person_settings as person_settings_mod
from . import bot_limits
from . import notification_policy as notification_policy_mod
from . import person_doors as person_doors_mod
from . import workspace_registry as workspace_registry_mod
from . import person_photo_doors as person_photo_doors_mod
from . import photo_storage as photo_storage_mod
from . import profile_doors as profile_doors_mod
from . import account_erase as account_erase_mod
from . import orgs as orgs_mod
from . import claim_code
from . import admin_account
from . import bot_admission as bot_admission_mod
from . import signin_allow
from . import signin_wire
from . import platform_settings as platform_settings_mod
from . import provider_subjects as provider_subjects_mod
from . import signin_links as signin_links_mod
from . import connect as connect_mod
from . import validate as validate_mod
from . import transcription_language as transcription_language_mod
from .platform_settings import (MODELS_FIELDS, TRANSCRIPTION_FIELDS, apply_config_update,
                                read_platform_setting, validate_config_fields)
from .internal_tier import check_internal, check_internal_no_dev_bypass

claim_log = logging.getLogger("admin_api.claim")
logger = logging.getLogger("admin_api")

ADMIN_KEY_HEADER = APIKeyHeader(name="X-Admin-API-Key", auto_error=False)
USER_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


def _admin_token() -> Optional[str]:
    return os.getenv("ADMIN_API_TOKEN")


def normalise_email(email: str) -> str:
    """The address as this service STORES it, for a row it is creating now.

    An address is one account whatever case it was typed in, and every lookup here already
    folds case. Folding on the READ side alone leaves two holes the folding cannot close:

      * two concurrent `POST /admin/users` with `Anna@x` and `anna@x` both miss the lookup and both
        insert — the read fold has no way to serialise them. Stored folded, the SECOND one collides
        with the `users.email` UNIQUE index that already exists, and `create_user` re-resolves it to
        the first row. The race closes on a constraint rather than on timing.
      * `lower(email)` cannot be unique while the stored values disagree in case, so the functional
        index that would enforce one-address-one-account for good stays non-unique until an operator
        reconciles the rows an instance already holds (schema/MIGRATION-0007-users-email-lower.md).

    NEW ROWS ONLY. Nothing here rewrites an address already stored: an existing row's case is the
    case its person typed, mail already goes there, and a migration that rewrote every address to
    chase an index would be changing data to suit a query plan."""
    return (email or "").strip().lower()


async def verify_admin_token(admin_api_key: str = Security(ADMIN_KEY_HEADER)):
    token = _admin_token()
    if not token:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail="Admin authentication is not configured on the server.")
    if not admin_api_key or not hmac.compare_digest(admin_api_key, token):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid or missing admin token.")


async def get_current_user(api_key: str = Security(USER_KEY_HEADER),
                           db: AsyncSession = Depends(get_db)) -> User:
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Missing API Key")
    found = await validate_mod.find_key(db, select(APIToken), api_key)
    if not found:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid API Key")
    row = found[0]
    token_scopes = set(row.scopes) if row.scopes else set()
    if not token_scopes & VALID_SCOPES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Token scope not authorized for this endpoint")
    user = (await db.execute(select(User).where(User.id == row.user_id))).scalars().first()
    if not user:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid API Key")
    return user


async def get_current_user_for_update(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    return (
        await db.execute(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


#: The most people one `/internal/presence` read answers — a desktop's members, bounded.
PRESENCE_IDS_MAX = 200


#: What a worker with nobody in the loop is told when it tries to change one of its person's settings.
UNWATCHED_SETTING_REFUSAL = ("a setting changes only while the person is in the chat — ask them, "
                             "and change it on their next turn")


#: The one body every service answers a turn other people read with (gateway-identity.v1).
SHARED_REFUSAL = {
    "status": "refused",
    "reason": "shared_conversation",
    "instruction": "Other people read this conversation, so its answer may use only what every one "
                   "of them can read. Say you cannot use it here, and offer to answer in the "
                   "person's private chat; do not retry it another way.",
}


async def get_current_person(request: Request,
                             api_key: str = Security(USER_KEY_HEADER),
                             db: AsyncSession = Depends(get_db)) -> User:
    """The person behind the settings door: their own API key, OR a worker's delegation token acting
    for them (Vexa-ai/vexa#1783).

    The chat's agent reaches `settings` and `workspace_regime` through the one MCP, which carries the
    worker's `vxd_…` token back through the gateway. A token-table lookup alone answered every such
    call `403 Invalid API Key`. The token is verified exactly as `/internal/validate` verifies it
    (signature, expiry, live record, account still exists). Reads are open to any worker for its
    person; a CHANGE needs the person in the loop (regime `human`).

    Only the settings and workspace-regime routes use this; the rest of `/user/*` keeps
    `get_current_user`."""
    if api_key and validate_mod.delegation_mod.is_delegation_token(api_key):
        ident = await validate_mod._validate_delegation(api_key, db)
        dlg = ident.get("delegation") or {}
        if dlg.get("shared") is True or dlg.get("principal_kind") == "workspace":
            # A turn other people read (a room's or a shared chat's, or a WORKSPACE
            # principal) reaches none of a person's settings, regime or profile — the gateway
            # refuses it first (routes.v1 `shared: refuse`); this is the same answer here.
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=SHARED_REFUSAL)
        regime = (ident.get("delegation") or {}).get("regime")
        if request.method not in ("GET", "HEAD") and regime != "human":
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=UNWATCHED_SETTING_REFUSAL)
        user = (await db.execute(select(User).where(User.id == int(ident["user_id"])))).scalars().first()
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid delegation: no such user")
        return user
    return await get_current_user(api_key, db)


async def get_current_person_for_update(
    user: User = Depends(get_current_person),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await get_current_user_for_update(user, db)


# --- request/response models ---
class EmailVerifiedRequest(BaseModel):
    """The terminal's word that the account's address was proven at sign-in."""
    via: str = Field(..., max_length=48, description="magic_link, or oidc:<provider>")

class UserCreate(BaseModel):
    email: str
    name: Optional[str] = None
    max_concurrent_bots: int = 3


class PlatformBillingDataPatch(BaseModel):
    updated_by_webhook: Optional[int] = Field(default=None, ge=0)
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    stripe_tx_subscription_id: Optional[str] = None
    stripe_payment_method_id: Optional[str] = None
    subscription_status: Optional[str] = None
    subscription_tier: Optional[str] = None
    subscription_cancel_at_period_end: Optional[bool] = None
    subscription_cancellation_date: Optional[int] = None
    subscription_current_period_start: Optional[int] = None
    subscription_current_period_end: Optional[int] = None
    tx_subscription_status: Optional[str] = None
    tx_subscription_tier: Optional[str] = None
    tx_subscription_cancel_at_period_end: Optional[bool] = None
    tx_subscription_cancellation_date: Optional[int] = None
    tx_subscription_current_period_start: Optional[int] = None
    tx_subscription_current_period_end: Optional[int] = None
    transcription_enabled: Optional[bool] = None
    billing_contract_version: Optional[int] = Field(default=None, ge=1)
    billing_catalog_version: Optional[str] = None
    pending_commitment_tier: Optional[str] = None
    pending_commitment_effective_at: Optional[str] = None

    model_config = {"extra": "forbid"}


class UserDataPatch(PlatformBillingDataPatch):
    """Everything an admin caller may write into an account's ``data``: the billing fields, the sign-up
    answer and the dashboard's record of its test webhooks."""

    # What the person answered at sign-up: one fixed word, never free text.
    signup_want: Optional[Literal["product", "private", "answers", "notes", "agent", "trying", "other"]] = None
    # The last test webhooks the person sent from the dashboard, newest first; it lists them itself.
    webhook_deliveries: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=100)


class UserAdminPatch(BaseModel):
    max_concurrent_bots: Optional[int] = Field(default=None, ge=0)
    data: Optional[UserDataPatch] = None

    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def require_change(self):
        has_data = self.data is not None and bool(self.data.model_fields_set)
        if self.max_concurrent_bots is None and not has_data:
            raise ValueError("at least one user field must be supplied")
        return self


class UserResponse(BaseModel):
    id: int
    email: str
    name: Optional[str] = None
    max_concurrent_bots: int
    data: Dict[str, Any] = Field(default_factory=dict)

    @field_serializer("data")
    def omit_stored_secrets(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """The account's data with no stored credential in it — this is every `/admin/users*` read.
        The webhook secret is left out; the model key and the transcription token become
        ``<field>_set`` plus the masked tail ``/user/webhook`` shows; a calendar feed URL becomes
        ``ics_url_set`` plus its masked form. The internal-tier routes are where services read them."""
        out = {key: value for key, value in data.items() if key != "webhook_secret"}
        for key, field in (("model_prefs", "api_key"), ("transcription_prefs", "token")):
            prefs = out.get(key)
            if isinstance(prefs, dict) and field in prefs:
                prefs = dict(prefs)
                secret = prefs.pop(field)
                prefs[f"{field}_set"] = bool(secret)
                prefs[field] = _mask_secret(secret if isinstance(secret, str) else None)
                out[key] = prefs
        if isinstance(out.get("calendar_connections"), list):
            out["calendar_connections"] = [_masked_feed(c) if isinstance(c, dict) else c
                                           for c in out["calendar_connections"]]
        if "calendar_ics_url" in out:
            out.update(_masked_feed({"ics_url": out.pop("calendar_ics_url")}, prefix="calendar_"))
        return out

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    id: int
    token: str
    user_id: int
    scopes: List[str]

    model_config = {"from_attributes": True}


class TokenCreate(BaseModel):
    """Mint request body — scopes/name/expires_in may also arrive as query params (compat).

    ``extra='forbid'`` so a caller who sends an unsupported field gets a loud 422 instead of
    a silent drop that mints the wrong token (#922).
    """
    scopes: Optional[List[str]] = None
    name: Optional[str] = None
    expires_in: Optional[int] = Field(default=None, gt=0)

    model_config = {"extra": "forbid"}


class TokenInfo(BaseModel):
    """A token as listed — metadata only, NEVER the secret value (mint is the only place it crosses)."""
    id: int
    user_id: int
    scopes: List[str]
    name: Optional[str] = None
    created_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    # The credential of a signed-in browser, not a key the person made (sessions.is_sign_in).
    sign_in: bool = False

    model_config = {"from_attributes": True}


class WebhookUpdate(BaseModel):
    webhook_url: str
    webhook_secret: Optional[str] = None
    webhook_events: Optional[Dict[str, bool]] = None


class CalendarUpdate(BaseModel):
    """The user's calendar-sync self-serve config: a secret ICS feed URL (``null`` disconnects)
    + the GLOBAL auto-join defaults used by imported meetings."""
    ics_url: Optional[str] = None
    auto_join: Optional[bool] = None
    bot_name: Optional[str] = None
    # Domains / addresses auto-join must never join (organiser, invitee or meeting-link host).
    # ``[]`` clears; absent leaves it as it is.
    auto_join_block: Optional[List[str]] = None


class CalendarCreate(BaseModel):
    name: str
    ics_url: str
    auto_join: bool = True
    bot_name: Optional[str] = None

    model_config = {"extra": "forbid"}


class CalendarPatch(BaseModel):
    name: Optional[str] = None
    ics_url: Optional[str] = None
    auto_join: Optional[bool] = None
    bot_name: Optional[str] = None
    enabled: Optional[bool] = None

    model_config = {"extra": "forbid"}


# ── the sign-in admission wire, sealed as meetings/shared/contracts/signin.v1 ─────────────────────────
# The reason vocabularies are GENERATED from that schema (`signin_wire.py`, the terminal's
# `signinWire.ts`), so a reason this service returns is one the terminal knows, and one the schema
# does not know fails the response here instead of reading as a refusal there.

class SigninAdmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=signin_wire.EMAIL_MAX_LENGTH)
    claim_code: Optional[str] = Field(default=None, max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)
    via_invite: bool = False


class SigninAdmissionResponse(BaseModel):
    admitted: bool
    why: signin_wire.SigninReason

    @model_validator(mode="after")
    def _reason_matches_verdict(self):
        if self.admitted != (self.why in signin_wire.ADMITTED_REASONS):
            raise ValueError(f"admitted={self.admitted} cannot carry why={self.why!r}")
        return self


class NewAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=signin_allow.MAX_ENTRY_LEN)


class NewAccountAnswer(BaseModel):
    admitted: bool
    #: Is a sign-in list set at all? Without one a door that has a rule of its own goes by that.
    list_set: bool


class AdminClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int | str
    claim_code: Optional[str] = Field(default=None, max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)


class AdminClaimResponse(BaseModel):
    claimed: bool
    admin_exists: bool
    why: signin_wire.ClaimReason


class ProviderSubjectBindRequest(BaseModel):
    """signin.v1 ``ProviderSubjectBindRequest``."""
    model_config = {"extra": "forbid"}

    subject: str = Field(pattern=provider_subjects_mod.SUBJECT_RE.pattern)


class ClaimCodeCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_code: str = Field(max_length=signin_wire.CLAIM_CODE_MAX_LENGTH)


class ClaimCodeCheckResponse(BaseModel):
    valid: bool


class InstanceState(BaseModel):
    admin_exists: bool


class ModelPrefsUpdate(BaseModel):
    """Partial update — only fields the caller SENDS change; an empty string clears a field."""
    mode: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    # extra_body was already in `MODELS_FIELDS` — so the platform setting carried it and the
    # effective-config resolution returned it — but it was NOT in this model, so no per-USER
    # write could ever set it. A field that resolves and cannot be written is a field only the
    # deployment has, silently. It is load-bearing for exactly the case per-user config exists
    # for: a self-hosted vLLM/Qwen endpoint returns no valid JSON at all without
    # {"chat_template_kwargs": {"enable_thinking": false}}.
    extra_body: Optional[str] = None
    effort: Optional[str] = None  # claude-code reasoning-effort pin (low|medium|high|xhigh); empty = unset
    runner: Optional[str] = None  # the harness that runs workspace turns; empty = the deployment's
    # the model-catalog id new and unpicked chats run on; empty = the organisation's
    # default, else the catalog's
    default_model: Optional[str] = None


class TranscriptionPrefsUpdate(BaseModel):
    url: Optional[str] = None
    token: Optional[str] = None
    # the model id the endpoint serves, sent with every request; empty = the client's default
    model: Optional[str] = None
    # The person's default transcription language (transcription-language.v1 UserPreferenceUpdate):
    # a code, or "" to clear; a list of codes, or [] to clear. Typed loosely on purpose — the
    # contract's rulebook (`transcription_language.apply`) refuses with a message naming the fix.
    language: Optional[Any] = None
    allowed_languages: Optional[Any] = None


def _masked_feed(connection: dict, *, prefix: str = "") -> dict:
    """A calendar connection with its feed URL (a credential) replaced by whether one is set and the
    masked form the calendar routes show (host and the last four characters)."""
    out = {k: v for k, v in connection.items() if k != "ics_url"}
    url = connection.get("ics_url") if isinstance(connection.get("ics_url"), str) else ""
    out[f"{prefix}ics_url_set"] = bool(url)
    out[f"{prefix}ics_url_masked"] = f"{urlparse(url).hostname or ''}/…{url[-4:]}" if url else None
    return out


def _mask_secret(secret: Optional[str]) -> Optional[str]:
    """The webhook-secret masking rule: never echo a stored secret in the clear — last 4 chars
    behind asterisks, enough to recognize WHICH secret is set."""
    if not secret:
        return None
    return "********" + (secret[-4:] if len(secret) > 8 else "")


def _resolve_effective(user_cfg: dict, platform_cfg: dict, fields: tuple) -> dict:
    """FIELD-BY-FIELD user > platform. Only set fields appear — env fallback stays downstream."""
    out: dict = {}
    for field in fields:
        value = user_cfg.get(field) or platform_cfg.get(field)
        if value:
            out[field] = value
    return out


#: The models fields that belong to an endpoint: its credential and its server-specific request
#: fields. They follow the endpoint's owner, never the field-by-field merge.
_ENDPOINT_BOUND_MODEL_FIELDS = ("api_key", "extra_body")


def _effective_models(user_cfg: dict, platform_cfg: dict) -> dict:
    """The person's effective Settings → Models: user over platform, field by field — except that a
    person who names their OWN endpoint (``base_url``) brings that endpoint's credential and request
    fields too. Those are never filled from the platform record, which holds the operator's for the
    operator's endpoint; the same rule bot-context applies to a person's transcription URL."""
    out = _resolve_effective(user_cfg, platform_cfg, MODELS_FIELDS)
    if str(user_cfg.get("base_url") or "").strip():
        for field in _ENDPOINT_BOUND_MODEL_FIELDS:
            if user_cfg.get(field):
                out[field] = user_cfg[field]
            else:
                out.pop(field, None)
    return out


_FLAG_FALSE = ("false", "0", "no", "off")
_FLAG_TRUE = ("true", "1", "yes", "on")


def _as_flag(value) -> Optional[bool]:
    """TRI-STATE read of a stored boolean-ish setting: ``True``/``False`` when the field carries a
    recognized value, ``None`` when it is absent, empty, or unrecognized.

    Tri-state is load-bearing here, unlike ``_resolve_effective``'s truthiness fold: a stored
    ``"false"`` is exactly what a kill switch is FOR, and ``if value:`` would discard it and fall
    through to the next tier. An unrecognized value resolves to ``None`` (fall through) rather than
    to a guess — same discipline as meeting-api's ``env_flag``: a typo is not an explicit opt-out.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _FLAG_TRUE:
            return True
        if v in _FLAG_FALSE:
            return False
    return None


#: The deployment's default for the captured-signal tape, the last tier below. meeting-api reads
#: the same key for the case where it gets no answer from here. The Helm chart sets it to false.
CAPTURE_SIGNAL_DEFAULT_ENV = "VEXA_CAPTURE_SIGNAL_DEFAULT"


def capture_signal_default(raw: Optional[str] = None) -> bool:
    """``VEXA_CAPTURE_SIGNAL_DEFAULT`` as a boolean: unset or empty is ``True`` (compose and Lite,
    unchanged); a recognized value is honoured; anything else raises ``ValueError``, which the boot
    turns into a refusal (``__main__``). ``raw`` is the test seam."""
    value = os.getenv(CAPTURE_SIGNAL_DEFAULT_ENV) if raw is None else raw
    if value is None or not value.strip():
        return True
    flag = _as_flag(value)
    if flag is None:
        raise ValueError(f"{CAPTURE_SIGNAL_DEFAULT_ENV}={value!r} is not a recognized boolean "
                         f"({'/'.join(_FLAG_TRUE)} / {'/'.join(_FLAG_FALSE)})")
    return flag


def _resolve_capture_signal(user_data: dict, platform_diagnostics: dict,
                            deployment_default: Optional[bool] = None) -> bool:
    """Whether this user's bots tee the captured-signal tape: user > platform_settings > the
    deployment default (``VEXA_CAPTURE_SIGNAL_DEFAULT``; unset = ON).

    ON where nothing is configured is the product decision for compose and Lite: prod meetings are
    the fixture source. The Helm chart ships the deployment default OFF, so an enterprise install
    tapes nothing unless an operator turns it on. The flags exist to change collection fleet-wide
    with no redeploy (``PUT /internal/settings/diagnostics {"capture_signal": "false"}``), and
    per-user (``users.data["diagnostics"]["capture_signal"]``) for one account.
    ``deployment_default`` is the test seam; ``None`` reads the environment.
    """
    for source in (user_data.get("diagnostics") or {}, platform_diagnostics or {}):
        flag = _as_flag(source.get("capture_signal") if isinstance(source, dict) else None)
        if flag is not None:
            return flag
    return capture_signal_default() if deployment_default is None else deployment_default


# ── the admin claim, at module level so the boot hook can issue a code before any request ─────────
#: The app-wide advisory-lock key every admin-claim write serializes under.
ADMIN_CLAIM_LOCK = 0x5EC4_AD31


async def admin_claimed(db: AsyncSession) -> bool:
    """Has the admin ROLE been claimed on a user row? (VEXA_ADMIN_EMAILS is the other half of "is
    there an admin"; the instance state joins them.)"""
    row = (await db.execute(
        select(User.id).where(User.data["is_admin"].astext == "true").limit(1)
    )).first()
    return row is not None


async def _claim_record(db: AsyncSession) -> dict:
    row = await db.get(PlatformSetting, claim_code.ROW_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _write_claim_record(db: AsyncSession, value: dict) -> None:
    """Stage the claim row (the caller commits). Clearing writes `{}` — a consumed code."""
    row = await db.get(PlatformSetting, claim_code.ROW_KEY)
    if row is None:
        row = PlatformSetting(key=claim_code.ROW_KEY, value=value)
    else:
        row.value = value
    db.add(row)


async def issue_admin_claim_code(db: AsyncSession, *, host: str, now: datetime,
                                 force: bool = False) -> "tuple[Optional[str], str]":
    """Issue the one-time admin claim code for an unclaimed instance — (code, note), code None when
    none was issued and the note says why. Under the claim lock, so a boot never races a claim.

    No code while VEXA_ADMIN_EMAILS names the admins or a user holds the role (any stale code is
    retired). A code another replica issued moments ago is kept unless `force` (an explicit release
    of the role asks for a new one)."""
    from sqlalchemy import text as sa_text
    await db.execute(sa_text("SELECT pg_advisory_xact_lock(:key)"), {"key": ADMIN_CLAIM_LOCK})
    admins, _ = signin_allow.admin_emails()
    rec = await _claim_record(db)
    if admins or await admin_claimed(db):
        if claim_code.is_live(rec):
            await _write_claim_record(db, {})
        await db.commit()
        return None, ("VEXA_ADMIN_EMAILS names the administrators" if admins
                      else "an administrator has claimed this instance")
    holder = None if force else claim_code.held_elsewhere(rec, host=host, now=now)
    if holder:
        await db.commit()
        return None, f"replica {holder} issued the claim code moments ago — it is in that replica's log"
    code = claim_code.generate()
    await _write_claim_record(db, claim_code.record(code, host=host, now=now))
    await db.commit()
    return code, "issued"


def mint_key(db: AsyncSession, *, user_id: int, scopes: List[str], name: Optional[str],
             expires_at: Optional[datetime], created_at: Optional[datetime] = None) -> APIToken:
    """THE ONE PLACE A KEY IS MINTED — `POST /admin/users/{id}/tokens` and `POST /connect`
    (app/connect.py) both call it. One `api_tokens` row, its value prefixed by its first scope, added
    to the caller's transaction (the caller commits). Always a KEY: nothing here reaches
    `kind`; a session is minted only by `POST /internal/sessions` (app/sessions.py). The value is
    answered from this object, never re-read: the row may not keep it (MIGRATION-0013)."""
    value = generate_prefixed_token(scopes[0])
    tok = APIToken(token=value, token_hash=token_hash(value), user_id=user_id, scopes=list(scopes),
                   name=name, created_at=created_at or datetime.utcnow(), expires_at=expires_at,
                   kind="key")
    db.add(tok)
    return tok


def create_app() -> FastAPI:
    app = FastAPI(title="Vexa Admin API")
    # logevent.v1 trace (#1783): read/mint X-Trace-Id, bind it, echo it, log received/completed.
    # The only middleware on this app, so it is outermost and wraps every route.
    app.add_middleware(obs.TraceMiddleware)

    # --- liveness probe (gate:health): process-up, no DB dependency. Readiness (DB reachable)
    # is a separate concern — keeping /health a pure liveness check makes it green without a
    # live Postgres, matching the long-running-service health contract {status:"ok", service}.
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "admin-api"}

    # --- admin tier: user + token CRUD ---
    @app.post("/admin/users", response_model=UserResponse,
              dependencies=[Depends(verify_admin_token)])
    async def create_user(user_in: UserCreate, response: Response,
                          db: AsyncSession = Depends(get_db)):
        # CASE-FOLDED, like the sign-in lookup two hundred lines down. An exact match
        # here means `Anna.Smith@acme.com` does not find the account `anna.smith@acme.com`, so
        # this route CREATES A SECOND ONE — a ghost with an empty desk that then receives the
        # meeting report while the real account gets nothing. Email is case-insensitive in its
        # domain and, in every provider we meet, in its local part too; one half of this service
        # already knew that.
        #
        # ORDER BY id — OLDEST WINS, on both halves of this question. An instance that already
        # holds case-variant duplicates (which is precisely the estate this fold exists for) has
        # more than one row matching, and `.first()` without an ORDER BY returns whichever row the
        # PLAN happened to reach first. That is not a stable answer: it can differ between this
        # route and `GET /admin/users/email/{email}`, and it can differ between two calls to the
        # same route after a vacuum. "Which of these accounts is the person" then has two answers,
        # and the desk, the meetings and the mail follow different ones. The oldest row is the one
        # that has the history.
        existing = (await db.execute(
            select(User).where(func.lower(User.email) == user_in.email.lower())
            .order_by(User.id)
        )).scalars().first()
        if existing:
            response.status_code = status.HTTP_200_OK
            return UserResponse.model_validate(existing)
        # ── the one point a person enters ────────────────────────────────────────────────────
        # FIVE independent paths onboard somebody — the control MCP's sign-in verbs, its OAuth door,
        # its shared account_for helper, the terminal's own auth, and the flows mail door when an
        # invite arrives from a stranger. They look like five places to publish `onboarding.completed`
        # and they are not: all five create the account HERE. The single point they already share is
        # where the fact belongs, which is why nothing else had to be refactored to make it true.
        #
        # The STAMP is written in the same transaction as the account, so the record that this person
        # was onboarded survives a publish that never lands — a later sweep can replay from it. That
        # ordering is the whole exactly-once guarantee: it holds against a replay, a restore, and a
        # second producer somebody adds later without reading this comment.
        #
        # STORED FOLDED — see `normalise_email`. New rows only; nothing rewrites an address already
        # in the table. The read fold above cannot serialise two concurrent creates in different
        # cases (both miss, both insert); folded on write, the second one hits the `users.email`
        # UNIQUE index that has always been there, and the handler below re-resolves it to the row
        # the first one made. The race closes on a constraint instead of on timing.
        u = User(email=normalise_email(user_in.email), name=user_in.name,
                 max_concurrent_bots=user_in.max_concurrent_bots)
        u.data = {**(u.data or {}), "onboarding_completed_at": time.time()}
        # THE ADMIN ACCOUNT IS BORN HERE OR NOWHERE (app/admin_account.py). A NEW row for an address
        # VEXA_ADMIN_ACCOUNT names is created as the deployment's dedicated admin account, in this
        # transaction. The existing-row branch above never reaches this line, so an everyday account
        # is never promoted into one — naming its address changes nothing about it.
        u.data = admin_account.stamp_for_new_row(u.email, u.data)
        if admin_account.is_stamped(u.data):
            u.max_concurrent_bots = admin_account.MAX_CONCURRENT_BOTS
        db.add(u)
        try:
            await db.commit()
        except IntegrityError:
            # The other half of the race committed first. This is a 200 on THEIR row, exactly as if
            # our lookup had seen it — never a 500, and never a second account.
            await db.rollback()
            winner = (await db.execute(
                select(User).where(func.lower(User.email) == user_in.email.lower())
                .order_by(User.id)
            )).scalars().first()
            if winner is None:
                raise
            response.status_code = status.HTTP_200_OK
            return UserResponse.model_validate(winner)
        await db.refresh(u)
        # FIRE-AND-FORGET. Identity tells flows; it does not ask it. A deployment with no flows
        # domain still onboards people, and so does one where flows is down — the publisher swallows
        # everything and the person is already committed above.
        # Guarded HERE as well as inside the publisher, and neither one alone is load-bearing: the
        # publisher swallows transport failures, this swallows a publisher that changes shape. The
        # thing being protected is a person's sign-in, and it must not depend on anyone remembering.
        #
        # `org` IS EMPTY, AND IT IS PRESENT. Identity holds no organisation for a person — there is
        # no org column, no org field on the create body, and no org anywhere in this service — so
        # the honest value is the empty one. It is emitted rather than omitted because a consumer
        # that finds the key missing cannot tell "identity has no org for them" from "identity did
        # not look", and would go and infer one from the email domain: a second place the answer
        # lives, which is what stating every ref exists to prevent. The earlier shape here read
        # `u.data.get("org")` on the dict assigned two lines above, so it was never anything but
        # None while LOOKING like a lookup — the worst version of this, because it reads as though
        # somebody checked.
        try:
            await events_mod.publish(
                events_mod.EVENT_ONBOARDING_COMPLETED,
                events_mod.onboarding_source_id(u.id),
                events_mod.onboarding_refs(u.id, events_mod.NO_ORG, events_mod.DEFAULT_SEAT))
        except Exception:  # noqa: BLE001 — a publish edge is not a dependency
            pass
        response.status_code = status.HTTP_201_CREATED
        return UserResponse.model_validate(u)

    # --- GET /admin/users/email/{email} → resolve an existing user by email (api.v1). The dashboard
    # login (send-magic-link → findUserByEmail) calls this to find an existing account before minting a
    # session token, so a returning user resolves to their own identity (and meetings) rather than a new
    # one. Mirrors create_user's lookup.
    @app.get("/admin/users/email/{email}", response_model=UserResponse,
             dependencies=[Depends(verify_admin_token)])
    async def get_user_by_email(email: str, db: AsyncSession = Depends(get_db)):
        # Case-folded — see `create_user`. This is the ASKING half of the same question,
        # and the two disagreeing is what mints the ghost: flows asks here, is told "no such
        # user", and creates one.
        # ORDER BY id — the same oldest-wins rule as `create_user`, and it has to be the SAME rule:
        # two case-folding lookups that disagree about which duplicate row is the person put the
        # desk on one account and the meetings on another.
        user = (await db.execute(
            select(User).where(func.lower(User.email) == email.lower())
            .order_by(User.id)
        )).scalars().first()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        return UserResponse.model_validate(user)

    # TEST USERS (#1783, app.dev tooling): the accounts on the reserved `example.test` domain, for the
    # terminal's "Test users…" — which exists only where VEXA_DEV_TEST_USERS=1. Declared before
    # `/admin/users/{user_id}` so the path is not read as an id.
    @app.get("/admin/users/test-users", response_model=List[UserResponse],
             dependencies=[Depends(verify_admin_token)])
    async def list_test_users(db: AsyncSession = Depends(get_db)):
        rows = (await db.execute(
            select(User).where(func.lower(User.email).like("%@example.test")).order_by(User.id).limit(200)
        )).scalars().all()
        return [UserResponse.model_validate(u) for u in rows]

    @app.get("/admin/users/{user_id}", response_model=UserResponse,
             dependencies=[Depends(verify_admin_token)])
    async def get_user_by_id(user_id: int, db: AsyncSession = Depends(get_db)):
        user = await db.get(User, user_id)
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        return UserResponse.model_validate(user)

    @app.patch("/admin/users/{user_id}", response_model=UserResponse,
               dependencies=[Depends(verify_admin_token)])
    async def patch_user_by_id(user_id: int, patch: UserAdminPatch,
                               db: AsyncSession = Depends(get_db)):
        user = (
            await db.execute(
                select(User).where(User.id == user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        if patch.max_concurrent_bots is not None:
            user.max_concurrent_bots = patch.max_concurrent_bots
        if patch.data:
            user.data = {
                **(user.data or {}),
                **patch.data.model_dump(exclude_unset=True),
            }
        await db.commit()
        await db.refresh(user)
        return UserResponse.model_validate(user)

    @app.put("/admin/users/{user_id}/bot-limits/raise", response_model=UserResponse,
             dependencies=[Depends(verify_admin_token)])
    async def raise_bot_cap(user_id: int, asked: bot_limits.RaiseRequest, db: AsyncSession = Depends(get_db)):
        """RAISE this account's concurrent-bot cap until a given time (app/bot_limits.py). Admin credential
        only. Refused for a blocked account (own cap 0) or the admin account (409), and for a max at or below
        the account's own cap (422). Replaces any raise the account holds. It ends by itself at ``until``."""
        from sqlalchemy.orm import attributes

        user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        own = int(user.max_concurrent_bots or 0)
        data = user.data if isinstance(user.data, dict) else {}
        if own <= 0 or admin_account.is_admin_account(user.email, data):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail="a blocked account (cap 0) or the admin account is never raised")
        if asked.max_concurrent_bots <= own:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"a raise must be above the account's own cap ({own})")
        user.data = bot_limits.with_raise(data, asked)
        attributes.flag_modified(user, "data")
        await db.commit()
        await db.refresh(user)
        logger.info("bot cap raised: user=%s from=%s to=%s until=%s set_by=%r reason=%r",
                    user_id, own, asked.max_concurrent_bots, asked.until, asked.set_by, asked.reason)
        return UserResponse.model_validate(user)

    @app.delete("/admin/users/{user_id}/bot-limits/raise", response_model=UserResponse,
                dependencies=[Depends(verify_admin_token)])
    async def clear_bot_cap_raise(user_id: int, db: AsyncSession = Depends(get_db)):
        """END this account's raise now; its own cap holds again. Admin credential only."""
        from sqlalchemy.orm import attributes

        user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        user.data = bot_limits.without_raise(user.data)
        attributes.flag_modified(user, "data")
        await db.commit()
        await db.refresh(user)
        logger.info("bot cap raise cleared: user=%s", user_id)
        return UserResponse.model_validate(user)

    @app.put("/admin/users/{user_id}/models", dependencies=[Depends(verify_admin_token)])
    async def set_user_models_as_admin(user_id: int, update: ModelPrefsUpdate,
                                       db: AsyncSession = Depends(get_db)):
        """Set ANOTHER user's model config — the admin-tier twin of ``PUT /user/models``.

        The self-serve route takes the caller's own identity, which is exactly right for a person
        editing their own Settings and exactly wrong for the one caller that has to bind a config
        to somebody else: the rehearsal harness pins a scratch subject under the
        test domain to a runner and an endpoint, and it must be able to do that WITHOUT holding
        that subject's credential and WITHOUT touching the deployment-wide platform setting, which
        would change the model for every person on the instance.

        Same validation, same partial semantics, same masking as the self-serve route — one
        rulebook, two tiers. An empty string clears a field.
        """
        user = (await db.execute(
            select(User).where(User.id == user_id).with_for_update()
        )).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        await _put_user_prefs(update.model_dump(exclude_unset=True), "model_prefs", user, db)
        prefs = (user.data or {}).get("model_prefs") or {}
        return {"mode": prefs.get("mode"), "model": prefs.get("model"),
                "base_url": prefs.get("base_url"),
                "effort": prefs.get("effort"), "runner": prefs.get("runner"),
                "extra_body": prefs.get("extra_body"), "default_model": prefs.get("default_model"),
                "api_key_set": bool(prefs.get("api_key")),
                "api_key": _mask_secret(prefs.get("api_key"))}

    @app.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT,
                dependencies=[Depends(verify_admin_token)])
    async def delete_user_by_id(user_id: int, db: AsyncSession = Depends(get_db)):
        """DELETE one person and everything keyed to them. Irreversible.

        WHY IT HAS TO EXIST. There was no per-user delete anywhere in the product, so the only way
        to remove somebody was `blank-instance.sh`, which deletes EVERY person on the stack — the
        instrument for "reset one test subject" was a wipe of the whole instance. The rule
        (`subject_reset`) is the caller that needs it: a state re-entered in seconds, the instance
        never blanked.

        IT DELETES EXPLICITLY, IN FK ORDER, because the cascade does not exist: `meetings.user_id`
        is a plain Integer with no ForeignKey to `users`, so removing the row alone would leave
        that person's meetings, sessions and transcripts behind, owned by an id that no longer
        names anybody — the ghost-identity failure the rig hit on 2026-09-02, one layer down. The
        order is the one `blank-instance.sh` documents: transcriptions → meeting_sessions →
        meetings → api_tokens → the user.

        It does NOT touch the workspace volume, redis, or the flows lanes: those stores belong to
        other services, and a route that reached into them would be this service writing three
        surfaces it does not own. `subject_reset` clears them through their own owners. Two
        exceptions, each asked through the owner's own door before anything is deleted here: the
        meetings with their recordings (`account_erase.erase_meetings`, meeting-api), and an
        individual account's personal CRM (`orgs.erase_personal_crm`, crm-api), whose org of one goes too.

        Both owners are waited for with NO transaction open: an erase may take minutes, and a database
        that ends idle transactions (60 s on Compose and Helm) would fail the delete after it.
        """
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        meetings_of = select(Meeting.id).where(Meeting.user_id == user_id)
        known = {row[0] for row in (await db.execute(meetings_of)).all()}
        own_crm = await orgs_mod.has_personal(db, user)
        await db.rollback()   # ends the read's transaction; nothing was written
        # FIRST: the meeting rows are all that names the recording files.
        await account_erase_mod.erase_meetings(user_id)
        if own_crm:
            await orgs_mod.erase_personal_crm(user_id)

        user = (await db.execute(
            select(User).where(User.id == user_id).with_for_update()
            .execution_options(populate_existing=True)
        )).scalar_one_or_none()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        meeting_ids = [row[0] for row in (await db.execute(meetings_of)).all()]
        if set(meeting_ids) - known or (not own_crm and await orgs_mod.has_personal(db, user)):
            # Added while the owners were erasing: deleting these rows would leave their files or CRM behind.
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail="something was added to this account while it was being erased; the "
                                "account was not deleted. Call again")
        if meeting_ids:
            await db.execute(delete(Transcription).where(
                Transcription.meeting_id.in_(meeting_ids)))
            await db.execute(delete(MeetingSession).where(
                MeetingSession.meeting_id.in_(meeting_ids)))
            await db.execute(delete(Meeting).where(Meeting.id.in_(meeting_ids)))
        await orgs_mod.delete_personal(db, user_id)
        await db.execute(delete(APIToken).where(APIToken.user_id == user_id))
        await db.execute(delete(PersonPhoto).where(PersonPhoto.user_id == user_id))
        await db.delete(user)
        await db.commit()
        # Their photos' bytes live in the object store (`photo_storage.py`): removed with them.
        photos = photo_storage_mod.from_env()
        if photos is not None:
            try:
                photos.delete_person(user_id)
            except Exception:  # noqa: BLE001 — the row is gone; say so loudly, the objects need a sweep
                logger.error("user %s deleted but their photo objects were not (person-photos/%s/)", user_id, user_id)
        return None

    @app.post("/admin/users/{user_id}/tokens", response_model=TokenResponse,
              status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_admin_token)])
    async def create_token_for_user(
        user_id: int,
        body: TokenCreate = Body(default_factory=TokenCreate),
        scope: str = Query("bot"),
        scopes: Optional[str] = Query(None),
        name: Optional[str] = Query(None),
        expires_in: Optional[int] = Query(None),
        db: AsyncSession = Depends(get_db),
    ):
        user = await db.get(User, user_id)
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        # Body scopes win when present — a JSON mint must not silently fall through to ["bot"] (#922).
        if body.scopes is not None:
            scope_list = [s.strip() for s in body.scopes if s and s.strip()]
        elif scopes is not None:
            scope_list = [s.strip() for s in scopes.split(",") if s.strip()]
        else:
            scope_list = [scope]
        if not scope_list:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="scopes must not be empty")
        invalid = [s for s in scope_list if s not in VALID_SCOPES]
        if invalid:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Invalid scope(s): {invalid}. Valid: {sorted(VALID_SCOPES)}")
        token_name = body.name if body.name is not None else name
        from . import sessions as sessions_mod  # noqa: PLC0415
        if (token_name or "").strip().lower() == sessions_mod.DEFAULT_NAME and sessions_mod.login_name_reserved():
            # the sign-in's own name: with sessions on, the sign-in mints a session, never a key
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"the key name {sessions_mod.DEFAULT_NAME!r} is reserved for sign-in")
        token_expires_in = body.expires_in if body.expires_in is not None else expires_in
        expires_at = None
        if token_expires_in is not None and token_expires_in > 0:
            expires_at = datetime.utcnow() + timedelta(seconds=token_expires_in)
        tok = mint_key(db, user_id=user_id, scopes=scope_list, name=token_name, expires_at=expires_at)
        await db.commit()
        return TokenResponse.model_validate(tok)

    # --- GET /admin/users/{user_id}/tokens → the user's tokens, metadata only (no secret values).
    # Added for the terminal's token self-serve surface: it lists on the user's behalf (admin tier,
    # scoped server-side to the logged-in user) and verifies ownership before forwarding a revoke.
    @app.get("/admin/users/{user_id}/tokens", response_model=List[TokenInfo],
             dependencies=[Depends(verify_admin_token)])
    async def list_tokens_for_user(user_id: int, db: AsyncSession = Depends(get_db)):
        user = await db.get(User, user_id)
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        # An expired token can no longer authenticate (validate.py refuses it), so it is not listed:
        # short-lived keys an automation mints would otherwise bury the person's own keys.
        now = datetime.utcnow()
        rows = (await db.execute(
            select(APIToken).where(APIToken.user_id == user_id)
            .where((APIToken.expires_at.is_(None)) | (APIToken.expires_at > now))
            .order_by(APIToken.id)
        )).scalars().all()
        from .sessions import is_sign_in  # noqa: PLC0415
        return [TokenInfo.model_validate(t).model_copy(update={"sign_in": is_sign_in(t)}) for t in rows]

    @app.delete("/admin/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT,
                dependencies=[Depends(verify_admin_token)])
    async def delete_token(token_id: int, db: AsyncSession = Depends(get_db)):
        tok = await db.get(APIToken, token_id)
        if not tok:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Token not found")
        await db.delete(tok)
        await db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # --- user tier: webhook self-serve (writes to user.data JSONB) ---
    def _webhook_view(data: dict) -> dict:
        """The webhook config as both the read and the write answer it: the URL, the events, and
        whether a secret is set (masked to its last 4 chars). Nothing else in ``users.data`` — a key
        scoped to bots or transcripts reads its own webhook here, never the account's stored model
        key, transcription token or calendar feed URLs."""
        secret = data.get("webhook_secret")
        return {
            "webhook_url": data.get("webhook_url"),
            "webhook_secret_set": bool(secret),
            "webhook_secret": _mask_secret(secret),
            "webhook_events": data.get("webhook_events"),
        }

    @app.put("/user/webhook")
    async def set_user_webhook(webhook_update: WebhookUpdate,
                               user: User = Depends(get_current_user_for_update),
                               db: AsyncSession = Depends(get_db)):
        from sqlalchemy.orm import attributes
        from .ssrf import SSRFError, validate_url
        url = webhook_update.webhook_url.strip()
        if url:
            # Refused here as well as at delivery: a destination this deployment will never POST to
            # is a configuration error the person should see when they save it.
            try:
                validate_url(url, what="webhook_url", resolve=False)
            except SSRFError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
        data = dict(user.data or {})
        data["webhook_url"] = webhook_update.webhook_url
        if webhook_update.webhook_secret:
            data["webhook_secret"] = webhook_update.webhook_secret
        if webhook_update.webhook_events is not None:
            data["webhook_events"] = webhook_update.webhook_events
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        # 0.12 answered this with the user record (`UserResponse`), and callers parse it; 0.13 adds
        # the webhook view at the top level. The record's `data` goes through the same serializer as
        # every /admin/users read, so no stored credential (webhook secret, model key, transcription
        # token, calendar feed URL) is in it.
        record = UserResponse.model_validate(user).model_dump(mode="json")
        # An operator's bot cap raise (who set it, why) is the operator's record, not the person's: it is
        # read on /admin/users only (app/bot_limits.py).
        if isinstance(record.get("data"), dict):
            record["data"].pop(bot_limits.KEY, None)
        return {**record, **_webhook_view(user.data if isinstance(user.data, dict) else {})}

    @app.get("/user/webhook")
    async def get_user_webhook(user: User = Depends(get_current_user)):
        """Read back the caller's webhook config. The secret NEVER leaves in the clear —
        it is masked to its last 4 chars (`********abcd`), enough to recognize which secret
        is set without disclosing it."""
        return _webhook_view(user.data if isinstance(user.data, dict) else {})

    # --- user tier: calendar-sync self-serve (writes to user.data JSONB, like webhook) ---
    from .calendars import (MAX_CALENDAR_CONNECTIONS, connections_from_data,
                            masked_connection, new_connection, store_connections,
                            validate_auto_join_block, validate_bot_name, validate_ics_url)

    async def _save_calendar_connections(user: User, db: AsyncSession,
                                         connections: list[dict]) -> None:
        from sqlalchemy.orm import attributes
        user.data = store_connections(dict(user.data or {}), connections)
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()

    @app.get("/user/calendars")
    async def list_user_calendars(user: User = Depends(get_current_user)):
        connections = connections_from_data(dict(user.data or {}), user.id)
        return {"calendars": [masked_connection(c) for c in connections]}

    @app.post("/user/calendars", status_code=status.HTTP_201_CREATED)
    async def create_user_calendar(calendar: CalendarCreate,
                                   user: User = Depends(get_current_user_for_update),
                                   db: AsyncSession = Depends(get_db)):
        connections = connections_from_data(dict(user.data or {}), user.id,
                                            include_deleted=True)
        if len([c for c in connections if not c.get("deleted")]) >= MAX_CALENDAR_CONNECTIONS:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail=f"at most {MAX_CALENDAR_CONNECTIONS} calendars can be connected")
        data = dict(user.data or {})
        created = new_connection(
            name=calendar.name,
            ics_url=calendar.ics_url,
            auto_join=calendar.auto_join,
            bot_name=calendar.bot_name or data.get("calendar_bot_name") or "Vexa",
        )
        connections.append(created)
        await _save_calendar_connections(user, db, connections)
        return masked_connection(created)

    @app.patch("/user/calendars/{calendar_id}")
    async def update_user_calendar(calendar_id: str, patch: CalendarPatch,
                                   user: User = Depends(get_current_user_for_update),
                                   db: AsyncSession = Depends(get_db)):
        connections = connections_from_data(dict(user.data or {}), user.id,
                                            include_deleted=True)
        target = next((c for c in connections if c["id"] == calendar_id and not c.get("deleted")), None)
        if target is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="calendar not found")
        if patch.name is not None:
            name = patch.name.strip()
            if not name or len(name) > 100:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid name")
            target["name"] = name
        if patch.ics_url is not None:
            target["ics_url"] = validate_ics_url(patch.ics_url)
        if patch.auto_join is not None:
            target["auto_join"] = bool(patch.auto_join)
        if patch.bot_name is not None:
            target["bot_name"] = validate_bot_name(patch.bot_name)
        if patch.enabled is not None:
            target["enabled"] = bool(patch.enabled)
        await _save_calendar_connections(user, db, connections)
        return masked_connection(target)

    @app.delete("/user/calendars/{calendar_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_user_calendar(calendar_id: str,
                                   user: User = Depends(get_current_user_for_update),
                                   db: AsyncSession = Depends(get_db)):
        connections = connections_from_data(dict(user.data or {}), user.id,
                                            include_deleted=True)
        target = next((c for c in connections if c["id"] == calendar_id and not c.get("deleted")), None)
        if target is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="calendar not found")
        target.pop("ics_url", None)
        target["enabled"] = False
        target["deleted"] = True
        await _save_calendar_connections(user, db, connections)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.put("/user/calendar")
    async def set_user_calendar(calendar_update: CalendarUpdate,
                                user: User = Depends(get_current_user_for_update),
                                db: AsyncSession = Depends(get_db)):
        """Set/clear the caller's secret ICS feed URL (+ the global auto-join default for
        imported meetings). ``ics_url: null`` disconnects the calendar. The URL is a SECRET
        (Google/Outlook secret-address feeds) — it is stored, never echoed in the clear."""
        data = dict(user.data or {})
        updated_bot_name = None
        if "bot_name" in calendar_update.model_fields_set:
            bot_name = (calendar_update.bot_name or "").strip()
            if not bot_name:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail="bot_name is required")
            if len(bot_name) > 100:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail="bot_name too long")
            data["calendar_bot_name"] = bot_name
            updated_bot_name = bot_name
            from sqlalchemy.orm import attributes
            user.data = data
            attributes.flag_modified(user, "data")
        connections = connections_from_data(data, user.id, include_deleted=True)
        current = next((c for c in connections if not c.get("deleted")), None)
        if updated_bot_name is not None and current is not None:
            current["bot_name"] = updated_bot_name
        if "ics_url" in calendar_update.model_fields_set:
            url = (calendar_update.ics_url or "").strip()
            if url:
                if current is None:
                    current = new_connection(name="Calendar", ics_url=url,
                                             auto_join=calendar_update.auto_join
                                             if calendar_update.auto_join is not None else True,
                                             bot_name=data.get("calendar_bot_name") or "Vexa")
                    connections.append(current)
                else:
                    current["ics_url"] = validate_ics_url(url)
            else:
                if current is not None:
                    current.pop("ics_url", None)
                    current["enabled"] = False
                    current["deleted"] = True
        if calendar_update.auto_join is not None and current is not None:
            current["auto_join"] = bool(calendar_update.auto_join)
        if "auto_join_block" in calendar_update.model_fields_set:
            data = dict(user.data or {})
            block = validate_auto_join_block(calendar_update.auto_join_block or [])
            if block:
                data["auto_join_block"] = block
            else:
                data.pop("auto_join_block", None)
            from sqlalchemy.orm import attributes
            user.data = data
            attributes.flag_modified(user, "data")
        await _save_calendar_connections(user, db, connections)
        return await get_user_calendar(user)  # the masked read-back shape

    @app.get("/user/calendar")
    async def get_user_calendar(user: User = Depends(get_current_user)):
        """Read back the caller's calendar config. The ICS URL is a secret — masked to its host
        + last 4 chars, enough to recognize WHICH feed is connected without disclosing it."""
        data = user.data if isinstance(user.data, dict) else {}
        current = next(iter(connections_from_data(data, user.id)), None)
        masked = masked_connection(current) if current else None
        return {
            "ics_url_set": bool(masked and masked["ics_url_set"]),
            "ics_url_masked": masked["ics_url_masked"] if masked else None,
            "auto_join": masked["auto_join"] if masked else True,
            "bot_name": data.get("calendar_bot_name") or "Vexa",
            "auto_join_block": list(data.get("auto_join_block") or []),
        }

    # --- user tier: model + transcription self-serve prefs (users.data JSONB, like webhook) ---
    async def _put_user_prefs(update_fields: dict, data_key: str, user: User,
                              db: AsyncSession, *, language_fields: Optional[dict] = None) -> dict:
        from sqlalchemy.orm import attributes
        cleaned = validate_config_fields(update_fields)
        data = dict(user.data or {})
        data[data_key] = apply_config_update(data.get(data_key) or {}, cleaned)
        if language_fields:
            data[data_key] = transcription_language_mod.apply(data[data_key], language_fields)
        if not data[data_key]:
            data.pop(data_key, None)  # fully cleared → back to platform/env defaults
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        return data.get(data_key) or {}


    # ── person facts (settings-to-identity) ───────────────────────────────────────────────────
    # `timezone` and the mail preferences moved here out of `.settings.json`, a file in a workspace
    # in the AGENT domain. That made flows and the control MCP depend on a third domain for a fact
    # about a PERSON — so a deployment without agents had people with no clock and no way to stop
    # the mail. Identity is the only domain everyone may depend on; these are its kind of fact.
    #
    # `bot_name` is NOT here on purpose: a bot default is a fact about the bot, and meetings already
    # resolves one through /internal/users/{id}/bot-context.

    @app.put("/user/models")
    async def set_user_models(update: ModelPrefsUpdate,
                              user: User = Depends(get_current_user_for_update),
                              db: AsyncSession = Depends(get_db)):
        """Set the caller's model config (partial; empty string clears a field). ``api_key``
        is a SECRET — stored, never echoed in the clear."""
        await _put_user_prefs(update.model_dump(exclude_unset=True), "model_prefs", user, db)
        return await get_user_models(user)

    @app.get("/user/models")
    async def get_user_models(user: User = Depends(get_current_user)):
        data = user.data if isinstance(user.data, dict) else {}
        prefs = data.get("model_prefs") or {}
        return {
            "mode": prefs.get("mode"),
            "model": prefs.get("model"),
            "base_url": prefs.get("base_url"),
            "effort": prefs.get("effort"),
            "runner": prefs.get("runner"),
            "default_model": prefs.get("default_model"),
            "api_key_set": bool(prefs.get("api_key")),
            "api_key": _mask_secret(prefs.get("api_key")),
        }

    @app.put("/user/transcription")
    async def set_user_transcription(update: TranscriptionPrefsUpdate,
                                     user: User = Depends(get_current_user),
                                     db: AsyncSession = Depends(get_db)):
        """Set the caller's transcription backend override. ``token`` is a SECRET — masked on read.

        A person's own endpoint is a destination this deployment's bots send meeting audio to, so it
        is held to the outbound URL guard: an internal or private address is refused here (422) and
        by the bot at every request. The deployment's own STT (env or platform setting) is not."""
        from .ssrf import SSRFError, validate_url

        class _TranscriptionRejected(Exception):
            """The endpoint is refused: nothing is stored, the caller gets the typed 422 below."""
            def __init__(self, kind: str, http_status, reason: str):
                super().__init__(reason)
                self.kind, self.http_status, self.reason = kind, http_status, reason

        def _rejected(exc: _TranscriptionRejected) -> JSONResponse:
            logger.info("transcription endpoint rejected user=%s kind=%s status=%s",
                        user.id, exc.kind, exc.http_status)
            # `detail` is a STRING (every client renders it as one; the terminal shows it as-is);
            # the typed fields sit beside it. Neither the URL nor the token is in any of them.
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={
                "detail": exc.reason, "error": "transcription_endpoint_rejected",
                "kind": exc.kind, "status": exc.http_status})

        url = (update.url or "").strip()
        if url:
            try:
                validate_url(url, what="url", resolve=False)
            except SSRFError as exc:
                if "internal or private" in str(exc):
                    return _rejected(_TranscriptionRejected("internal_address", None, str(exc)))
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
        fields = update.model_dump(exclude_unset=True)
        language_fields = {k: fields.pop(k) for k in ("language", "allowed_languages") if k in fields}
        if language_fields:
            # Checked against the WHOLE stored default before anything is written, so a change to
            # one half that breaks the rule with the other half is refused, not half-applied.
            stored = (user.data if isinstance(user.data, dict) else {}).get("transcription_prefs") or {}
            try:
                transcription_language_mod.apply(stored, language_fields)
            except transcription_language_mod.Refused as refused:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused))
        endpoint_changes = bool({"url", "token", "model"} & fields.keys())
        cleaned = validate_config_fields(dict(fields)) if endpoint_changes else {}

        def _merged_endpoint(row: User) -> tuple:
            """The (url, token, model) the person would END UP with: this write merged over what is saved."""
            prefs = (row.data if isinstance(row.data, dict) else {}).get("transcription_prefs") or {}
            merged = apply_config_update(prefs, cleaned)
            return (merged.get("url") or "", merged.get("token") or "", merged.get("model") or "")

        async def _judge(endpoint: tuple):
            """Probe the merged endpoint. Returns the `probe` note to answer with, or raises the typed
            422 (nothing stored). A config fault (bad/missing token, unfunded, wrong path) and an
            internal address refuse; `unreachable` is liveness, not config, so it saves (same rule
            as the env gate) and is reported in the response."""
            import asyncio  # noqa: PLC0415
            from . import transcription_probe as probe_mod  # noqa: PLC0415
            url, token, model = endpoint
            if not url:
                return None
            try:
                verdict = await asyncio.to_thread(probe_mod.probe_endpoint, url, token, model=model)
            except SSRFError as exc:
                raise _TranscriptionRejected("internal_address", None, str(exc))
            if not verdict["ok"] and probe_mod.is_config_fault(verdict["kind"]):
                raise _TranscriptionRejected(verdict["kind"], verdict.get("status"), verdict["reason"])
            if not verdict["ok"]:
                return {"ok": False, "kind": verdict["kind"]}
            return {"ok": True}

        probe_note = None
        probed = None
        if endpoint_changes:
            # Probed BEFORE the row lock is taken below: a slow endpoint must not hold the user's
            # row (and a transaction) for up to the probe timeout.
            probed = _merged_endpoint(user)
            try:
                probe_note = await _judge(probed)
            except _TranscriptionRejected as exc:
                return _rejected(exc)
        user = await get_current_user_for_update(user, db)
        if endpoint_changes and _merged_endpoint(user) != probed:
            # A concurrent write changed another part (url, token or model) between the probe and the
            # lock: what would be stored is not what was judged, so it is judged again, under the
            # lock, before anything is written. Nothing ever lands unprobed.
            try:
                probe_note = await _judge(_merged_endpoint(user))
            except _TranscriptionRejected as exc:
                return _rejected(exc)
        await _put_user_prefs(fields, "transcription_prefs", user, db, language_fields=language_fields)
        view = await get_user_transcription(user)
        if probe_note:
            view["probe"] = probe_note
        return view

    @app.get("/user/transcription")
    async def get_user_transcription(user: User = Depends(get_current_user)):
        data = user.data if isinstance(user.data, dict) else {}
        prefs = data.get("transcription_prefs") or {}
        return {
            "url": prefs.get("url"),
            "token_set": bool(prefs.get("token")),
            "token": _mask_secret(prefs.get("token")),
            "model": prefs.get("model"),
            **transcription_language_mod.read(prefs),
        }

    # The person's OWN settings and workspace regime, and identity's MCP tool manifest
    # (Vexa-ai/vexa#1783) — `person_doors.py`.
    app.include_router(person_doors_mod.build_router(get_current_person, get_current_person_for_update))
    # THE WORKSPACE REGISTRY (MIGRATION-0009): workspaces, memberships and invites,
    # identity their one writer, agent-api their caller over the internal tier — `workspace_registry.py`.
    app.include_router(workspace_registry_mod.build_router())
    # A person's photo: their own upload/remove, the sign-in capture, the bytes for agent-api.
    app.include_router(person_photo_doors_mod.build_router(get_current_person))
    # PUBLIC PROFILES (`public_profile.py`): the one writer of a person's public profile, the
    # directory and the internal doors crm-api reads live; all refused unless `public_profiles` is on.
    app.include_router(profile_doors_mod.build_router(get_current_person, get_current_person_for_update))
    profile_doors_mod.gate(app)

    app.include_router(validate_mod.router)  # POST /internal/validate — the gateway's authz oracle
    app.include_router(signin_links_mod.router)  # POST /internal/signin-links/redeem — a link signs in once

    async def _load_user(
        user_id: str,
        db: AsyncSession,
        *,
        for_update: bool = False,
    ) -> User:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
        statement = select(User).where(User.id == uid)
        if for_update:
            statement = statement.with_for_update()
        user = (await db.execute(statement)).scalar_one_or_none()
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
        return user

    # --- internal tier: the org (MIGRATION-0008) — an account's home org and role, read-only.
    app.include_router(orgs_mod.build_router(_load_user))

    # --- internal tier: the workspace principal (MIGRATION-0009).
    from . import principals as principals_mod  # noqa: PLC0415
    app.include_router(principals_mod.build_router())

    # --- internal tier + the terminal's second secret: the `session` credential (MIGRATION-0010).
    from . import sessions as sessions_mod  # noqa: PLC0415
    app.include_router(sessions_mod.build_router())

    # --- internal tier: instance identity — admin existence + the admin claim.
    #     A fresh install has NO admin unless VEXA_ADMIN_EMAILS names them; the login surface (via
    #     the terminal, which fronts this edge) shows a one-time "set up your instance" claim
    #     screen. Who may claim is `signin_allow.may_claim`, decided here and nowhere else. The claim
    #     is race-safe: a pg advisory xact lock serializes concurrent claims so exactly ONE wins. ---
    _BOOTSTRAP_ADMIN_LOCK = ADMIN_CLAIM_LOCK
    _admin_exists = admin_claimed

    async def _instance_state(db: AsyncSession) -> dict:
        """THE INSTANCE STATE, computed in exactly ONE place: does this instance have an admin — a
        claimed one, or the addresses VEXA_ADMIN_EMAILS names? It used to carry the company-layer
        gate as well; that gate is gone."""
        admins, _ = signin_allow.admin_emails()
        return {"admin_exists": bool(admins) or await _admin_exists(db)}

    async def _effective_allow(db: AsyncSession) -> list:
        """The sign-in allow-list in force: VEXA_SIGNIN_ALLOW plus the admin-edited `signin` row."""
        env_valid, _ = signin_allow.env_entries()
        return signin_allow.effective(
            env_valid,
            (await read_platform_setting(signin_allow.SETTING_KEY, db)).get(
                signin_allow.SETTING_FIELD, ""))

    @app.get("/internal/instance", include_in_schema=False, response_model=InstanceState)
    async def instance_status(request: Request, db: AsyncSession = Depends(get_db)):
        check_internal(request)
        return await _instance_state(db)

    @app.get("/admin/instance", include_in_schema=False,
             dependencies=[Depends(verify_admin_token)])
    async def instance_status_v012(db: AsyncSession = Depends(get_db)):
        """UPGRADE COMPATIBILITY for a 0.12 flows engine kept beside this tier. That engine gates
        every reaction on this read (admin key, fail-closed) and opens only on
        `global_setup == "completed"`. The answer is the 0.12 document, computed by the 0.12 rule
        from the `global_setup` row the instance already stores: an upgraded instance keeps exactly
        the gate it had, a fresh one (no row) reads `missing`. Nothing in 0.13 writes that row."""
        value = await read_platform_setting("global_setup", db)
        state = "completed" if str(value.get("state", "")).strip() == "completed" else "missing"
        return {"admin_exists": (await _instance_state(db))["admin_exists"],
                "global_setup": state, "company": value.get("company") or None}

    @app.post("/internal/bootstrap-admin", include_in_schema=False, response_model=AdminClaimResponse)
    async def bootstrap_admin(payload: AdminClaimRequest, request: Request,
                              db: AsyncSession = Depends(get_db)):
        """Claim the admin role for `user_id` IF `signin_allow.may_claim` allows it — which needs
        the one-time claim code (`claim_code`) unless VEXA_ADMIN_EMAILS already names the admins.
        Race-safe: under the advisory lock the first permitted caller claims and the code is retired
        in the same transaction, so every later caller gets claimed=False.

        Answers {"claimed", "admin_exists", "why"}; `why` is `claimed`, `admin-exists` (somebody
        holds the role, or VEXA_ADMIN_EMAILS names the admins), `bad-code` (no code, a wrong one, or
        one already used) or `not-allowed` (an allow-list is configured and this address is not on
        it)."""
        from sqlalchemy import text as sa_text
        from sqlalchemy.orm import attributes

        check_internal_no_dev_bypass(request)
        user = await _load_user(
            str(payload.user_id),
            db,
            for_update=True,
        )
        await db.execute(sa_text("SELECT pg_advisory_xact_lock(:key)"),
                         {"key": _BOOTSTRAP_ADMIN_LOCK})
        admins, _ = signin_allow.admin_emails()
        claimed_already = await _admin_exists(db)
        code_ok = claim_code.matches(payload.claim_code, await _claim_record(db))
        allowed, why = signin_allow.may_claim(
            user.email, admin_claimed=claimed_already, admins=admins,
            allow=await _effective_allow(db), code_ok=code_ok)
        if not allowed:
            return {"claimed": False, "admin_exists": claimed_already or bool(admins), "why": why}
        data = dict(user.data or {})
        data["is_admin"] = True
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await _write_claim_record(db, {})          # the code works once
        await db.commit()
        return {"claimed": True, "admin_exists": True, "why": why}

    @app.post("/internal/signin-admission", include_in_schema=False,
              response_model=SigninAdmissionResponse)
    async def signin_admission(payload: SigninAdmissionRequest, request: Request,
                               db: AsyncSession = Depends(get_db)):
        """MAY THIS ADDRESS SIGN IN? Asked by every terminal sign-in door BEFORE anything is created
        or sent (Vexa-ai/vexa#1783). Decided here because this service owns every input: the user
        rows, the claimed admin, VEXA_ADMIN_EMAILS, the `signin` settings row, and the
        VEXA_SIGNIN_ALLOW seed. The rule itself is `signin_allow.decide`; the terminal holds no part
        of it.

        Answers `SigninAdmissionResponse` (signin.v1). The caller must read `admitted` as POSITIVE
        evidence — only a literal true admits — so an older admin-api with no such route (404), an
        unreachable one, or a malformed body all refuse. That is the fail-closed direction.

        Internal tier WITHOUT the dev-mode escape: the answer says whether an address has an account
        here, which is exactly the enumeration the sign-in form is built not to reveal, so this door
        is never open without the secret, dev mode included."""
        check_internal_no_dev_bypass(request)
        admitted, why = await _admission(payload.email, db, claim_code_value=payload.claim_code,
                                         via_invite=bool(payload.via_invite))
        return {"admitted": admitted, "why": why}

    @app.post("/admin/signin-admission", include_in_schema=False, response_model=NewAccountAnswer,
              dependencies=[Depends(verify_admin_token)])
    async def new_account_admission(payload: NewAccountRequest, db: AsyncSession = Depends(get_db)):
        """MAY THIS ADDRESS GET AN ACCOUNT BY SIGNING IN? For a door that holds the admin key and not
        the internal secret: the dashboard asks before it makes an account. The answer is the same
        whether the address has an account or not, names no entry of the list and changes nothing."""
        allow = await _effective_allow(db)
        admitted, _ = signin_allow.decide(
            payload.email, user_exists=False, is_admin=False, admin_claimed=True, allow=allow,
            admins=signin_allow.admin_emails()[0], admin_accounts=admin_account.designated()[0])
        return {"admitted": admitted, "list_set": bool(allow)}

    async def _admission(email: str, db: AsyncSession, *, claim_code_value: Optional[str] = None,
                         via_invite: bool = False) -> "tuple[bool, str]":
        """(admitted, why) for this address — THE decision every sign-in door asks, here and from
        `POST /connect` (app/connect.py, which presents no claim code and no invite)."""
        email = signin_allow.normalize_email(email)
        if not signin_allow.is_address(email):
            return False, signin_allow.WHY_NOT_ALLOWED
        user = (await db.execute(
            select(User).where(func.lower(User.email) == email).limit(1)
        )).scalars().first()
        data = user.data if user is not None and isinstance(user.data, dict) else {}
        admins, _ = signin_allow.admin_emails()
        allow = await _effective_allow(db)
        # The claim-code door is only consulted when nothing else could admit and it is open at all
        # (nobody claimed, nothing configured) — two queries fewer on the common path.
        admin_claimed_now, code_ok = True, False
        if user is None and not admins and not allow:
            admin_claimed_now = await _admin_exists(db)
            if not admin_claimed_now:
                code_ok = claim_code.matches(claim_code_value, await _claim_record(db))
        return signin_allow.decide(
            email,
            user_exists=user is not None,
            is_admin=data.get("is_admin") is True,
            admins=admins,
            admin_claimed=admin_claimed_now,
            allow=allow,
            claim_code_ok=code_ok,
            admin_accounts=admin_account.designated()[0],
            invited=via_invite,
            invites_admit=signin_allow.invites_admit(),
        )

    # --- POST /connect — a verified sign-in elsewhere gets its user and that user's own key, once
    #     (app/connect.py). No admin key and no internal secret: the raw ID token is the credential.
    async def _connect_find_or_create(email: str, name: Optional[str], db: AsyncSession) -> int:
        made = await create_user(UserCreate(email=email, name=name), Response(), db)
        return made.id

    app.include_router(connect_mod.build_router(find_or_create=_connect_find_or_create,
                                                admission=_admission, load_user=_load_user,
                                                mint_key=mint_key))

    @app.post("/internal/admin-claim/check", include_in_schema=False,
              response_model=ClaimCodeCheckResponse)
    async def admin_claim_check(payload: ClaimCodeCheckRequest, request: Request,
                                db: AsyncSession = Depends(get_db)):
        """Is this the live admin claim code? The terminal's claim screen asks before it lets a code
        ride a sign-in, so a typo is answered at once rather than as a sign-in that never arrives.
        True only while the claim is open (nobody claimed, VEXA_ADMIN_EMAILS empty)."""
        check_internal(request)
        admins, _ = signin_allow.admin_emails()
        valid = (not admins and not await _admin_exists(db)
                 and claim_code.matches(payload.claim_code, await _claim_record(db)))
        return {"valid": bool(valid)}

    # --- GET /internal/users/by-email/{email} → JUST the id, for the internal tier ---
    # The post-meeting run mounts the desks of the people who were in the meeting, and it starts
    # from the invite's ATTENDEE addresses. agent-api therefore has to turn an address into a
    # subject, and until this route existed it had only two ways to do it, both wrong:
    #
    #   * `GET /admin/users/email/{email}`, which is gated by `verify_admin_token` — a credential
    #     that can also CREATE and PATCH users. Handing agent-api an admin token so it can ask one
    #     read-only question is a permanent over-grant for a temporary need.
    #   * guessing the subject from a speaker's display name, which mounts the WRONG HUMAN'S desk.
    #     Not a risk worth carrying at any price.
    #
    # So: the narrowest possible door. Same internal-secret tier the gateway's authz oracle already
    # uses, and the response is ONLY the id. Never name, never email, never scopes, never `data` —
    # the caller already knows the address it asked about, and everything else would be a new
    # disclosure this question does not need. A route that answers exactly one question cannot be
    # repurposed into a directory.
    #
    # 404 for an unknown address is deliberate and safe here: the caller is already inside the
    # internal tier, so this leaks nothing to anyone who was not trusted with far more. The mount
    # path treats it as "no subject yet — skip this desk", and the drop step creates it afterwards.
    @app.get("/internal/users/by-email/{email}", include_in_schema=False)
    async def internal_user_id_by_email(email: str, request: Request,
                                        db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        # Case-folded — the mount path reads this one, so an exact match here silently
        # drops a mixed-case signup out of every meeting room they are actually in.
        user = (await db.execute(
            select(User).where(func.lower(User.email) == email.lower())
        )).scalars().first()
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        return {"id": user.id}

    # The reverse of the door above: a subject's verified address, for meeting-api to name the
    # people a meeting is shared with on its OWNER's access list (Vexa-ai/vexa#1801). Readers who
    # redeemed a share before meeting-api kept a roster carry only an id; this is how that roster is
    # backfilled. Internal tier only, like every route on this prefix — an owner's view never
    # reaches identity directly, and a subject with no address answers 404.
    @app.get("/internal/users/{user_id}/email", include_in_schema=False)
    async def internal_user_email(user_id: int, request: Request,
                                  db: AsyncSession = Depends(get_db)):
        # NO DEV-MODE BYPASS: this reads one named person's address by path id.
        check_internal_no_dev_bypass(request)
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user or not user.email:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
        return {"id": user.id, "email": user.email}

    # The flows tier's way to put a person on the platform (an invite's organiser, a meeting's
    # attendees, an allow-listed sender) WITHOUT the admin key: the admin key also mints any user's
    # tokens and patches any account, and flows holds no credential that can do either. Same
    # creation as POST /admin/users — one point a person enters, one onboarding fact — and an
    # answer of exactly the id and the address, so the door cannot be read as a directory.
    @app.post("/internal/users", include_in_schema=False)
    async def internal_ensure_user(request: Request, response: Response,
                                   payload: Dict[str, Any] = Body(...),
                                   db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        email = str((payload or {}).get("email") or "").strip()
        if "@" not in email:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="email required")
        name = (payload or {}).get("name")
        made = await create_user(UserCreate(email=email, name=str(name) if name else None),
                                 response, db)
        return {"id": made.id, "email": made.email}

    # A person's identity as the edge would stamp it for their own key, minus the scopes: the
    # gateway's service door signs it, with the fixed scopes the door grants, onto the meetings calls
    # the flows tier makes for that person — so flows never holds a token of theirs. A workspace
    # principal is not a person and has none.
    @app.get("/internal/users/{user_id}/identity", include_in_schema=False)
    async def internal_user_identity(user_id: str, request: Request,
                                     db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        from . import principals as principals_mod  # noqa: PLC0415
        if principals_mod.is_principal_account(user):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown user")
        is_admin = signin_allow.is_admin(user.email, user.data, signin_allow.admin_emails()[0])
        return validate_mod.identity_of(user, scopes=[], is_admin=is_admin)

    @app.get("/internal/users/{user_id}/is-admin", include_in_schema=False)
    async def user_is_admin(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
        """Is THIS subject the instance admin? The role oracle agent-api asks before it mounts the
        organisation tier read-write. It exists because the admin is CLAIMED at first sign-in — long
        after any deployment env was written — so an env allow-list could never have been the
        definition of who may rewrite how every agent in the company behaves."""
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        # `admin_account` is the question agent-api actually asks before it lets anybody write
        # `_global`: is this the deployment's dedicated admin account (app/admin_account.py)? It is
        # NOT `is_admin` — the instance admin is a person, and a person's chats read `_global` only.
        return {"user_id": user.id, "email": user.email,
                "is_admin": signin_allow.is_admin(user.email, user.data, signin_allow.admin_emails()[0]),
                "admin_account": admin_account.is_admin_account(user.email, user.data)}

    @app.post("/internal/release-admin", include_in_schema=False)
    async def release_admin(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
        """RELEASE the admin role from a user so the instance can be claimed again — with a fresh
        claim code, which this answers (`claim_code`) and logs whenever no admin remains.

        The counterpart of bootstrap-admin, and it exists for one honest reason: an instance whose
        admin is a leftover TEST IDENTITY cannot rehearse first-run, and the alternative was hand
        surgery on a jsonb column by whoever remembered the query. A named route is auditable; a
        one-off UPDATE in somebody's shell is not. Internal-tier only, and it deliberately does NOT
        delete the user or anything they own — role, and only role."""
        from sqlalchemy.orm import attributes
        check_internal_no_dev_bypass(request)
        user = await _load_user(str(payload.get("user_id", "")), db, for_update=True)
        data = dict(user.data or {})
        had = data.pop("is_admin", None) is True
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        body = {"user_id": user.id, "email": user.email, "released": had,
                **(await _instance_state(db))}
        # An instance handed back to first run needs a claim code to be claimed again. The caller
        # holds the internal secret, so it is given the code as well as the log.
        if not body["admin_exists"]:
            code, _ = await issue_admin_claim_code(
                db, host=socket.gethostname(), now=datetime.now(timezone.utc), force=True)
            if code:
                claim_log.warning(claim_code.announcement(code))
                body["claim_code"] = code
        return body

    # --- internal tier: workspace membership index — the DERIVED users.data.memberships[]
    #     mirror of the authoritative policy/members.json in each shared workspace's git repo. agent-api
    #     (no DB) POSTs mirror updates here over the same X-Internal-Secret internal edge as /internal/
    #     validate. The git file is the source of truth: this index is a rebuildable listing cache.
    @app.get("/internal/users/{user_id}/memberships", include_in_schema=False)
    async def list_memberships(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        data = user.data if isinstance(user.data, dict) else {}
        return {"memberships": data.get("memberships", [])}

    # --- internal tier: is one of a person's API keys still live? Read-only: it stamps no last-used
    #     time. meeting-api asks it before it starts a bot request that waited in its admission
    #     queue, naming the key by the id /internal/validate answered as `key_id` (never the key).
    @app.get("/internal/users/{user_id}/api-keys/{key_id}", include_in_schema=False)
    async def internal_api_key_state(user_id: int, key_id: int, request: Request,
                                     db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        row = (await db.execute(
            select(APIToken.id, APIToken.expires_at)
            .where(APIToken.id == key_id, APIToken.user_id == user_id)
        )).first()
        active = row is not None and (row.expires_at is None or row.expires_at >= datetime.utcnow())
        return {"active": active}

    @app.post("/internal/users/{user_id}/memberships", include_in_schema=False)
    async def upsert_membership(user_id: str, payload: dict, request: Request,
                                db: AsyncSession = Depends(get_db)):
        """Upsert {workspace_id, role, added_at} into the user's memberships[] (idempotent per ws)."""
        check_internal_no_dev_bypass(request)
        from sqlalchemy.orm import attributes
        user = await _load_user(user_id, db, for_update=True)
        ws_id = payload.get("workspace_id")
        if not ws_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="workspace_id required")
        entry = {"workspace_id": ws_id, "role": payload.get("role", "viewer"),
                 "added_at": payload.get("added_at")}
        data = dict(user.data or {})
        memberships = [m for m in (data.get("memberships") or []) if m.get("workspace_id") != ws_id]
        memberships.append(entry)
        data["memberships"] = memberships
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        return {"memberships": memberships}

    @app.delete("/internal/users/{user_id}/memberships/{workspace_id}", include_in_schema=False)
    async def remove_membership(user_id: str, workspace_id: str, request: Request,
                                db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        from sqlalchemy.orm import attributes
        user = await _load_user(user_id, db, for_update=True)
        data = dict(user.data or {})
        memberships = [m for m in (data.get("memberships") or []) if m.get("workspace_id") != workspace_id]
        data["memberships"] = memberships
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        return {"memberships": memberships}

    # --- internal tier: calendar-sync configs — meeting-api's ICS poller discovers every user
    #     with a connected feed over the same X-Internal-Secret edge as /internal/validate. The
    #     secret URL crosses ONLY this internal hop (never a user-facing response). With `limit`
    #     the answer is one page of that many users in id order, each with all their connections,
    #     and `next_cursor` (null on the last page) asks for the next. Without `limit` it is every
    #     user at once, as a caller that does not page expects. ---
    @app.get("/internal/calendar-configs", include_in_schema=False)
    async def list_calendar_configs(
        request: Request, db: AsyncSession = Depends(get_db),
        limit: Optional[int] = Query(default=None, ge=1, le=500),
        cursor: Optional[str] = Query(default=None, max_length=64),
    ):
        check_internal_no_dev_bypass(request)
        from sqlalchemy import or_
        from .calendars import decode_configs_cursor, encode_configs_cursor, internal_connections
        query = select(User).where(or_(
            User.data["calendar_ics_url"].astext.isnot(None),
            User.data["calendar_connections"].astext.isnot(None),
        )).order_by(User.id)
        if cursor is not None:
            query = query.where(User.id > decode_configs_cursor(cursor))
        if limit is not None:
            query = query.limit(limit + 1)  # one more than asked, to know whether a page follows
        rows = (await db.execute(query)).scalars().all()
        next_cursor = None
        if limit is not None and len(rows) > limit:
            rows = rows[:limit]
            next_cursor = encode_configs_cursor(rows[-1].id)
        configs = []
        for u in rows:
            data = u.data if isinstance(u.data, dict) else {}
            configs.extend(internal_connections(data, u.id))
        return {"configs": configs, "next_cursor": next_cursor}

    @app.get("/internal/users/{user_id}/settings", include_in_schema=False)
    async def get_user_settings_internal(user_id: str, request: Request,
                                         db: AsyncSession = Depends(get_db)):
        """This person's settings, for flows. An allowed door: flows may call identity, and reading
        `.settings.json` off agent-api — which is what this replaces — was not.

        An unknown user is a 404 and never a defaulted answer: "defaults for somebody who exists"
        and "defaults for somebody who does not" are opposite facts, and the second one means a flow
        is about to mail a person who is not there.

        NO DEV-MODE BYPASS (see `check_internal_no_dev_bypass`): the person is named in the PATH by
        the caller, so an unauthenticated dev-mode answer here is a cross-user read of somebody's
        private preferences."""
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        data = user.data if isinstance(user.data, dict) else {}
        # + the notification policy the delivery gate reads: one read, the
        # same door, so flows never has to ask twice before it decides whether to mail somebody.
        return {**person_settings_mod.read_person_facts(data),
                notification_policy_mod.KEY: notification_policy_mod.read(data)}

    @app.get("/internal/presence", include_in_schema=False)
    async def get_presence_internal(request: Request, ids: str = "",
                                    db: AsyncSession = Depends(get_db)):
        """Each named person's own `presence` choice, for agent-api composing a desktop or the
        home's people strip: ``{"presence": {"<id>": true | false | null}}``. ``null`` is "never
        chosen" (shown by default) — agent-api needs that once, to carry an opt-out recorded before
        this setting existed without overriding a later choice. An unknown id, or one that is not
        an id, is ABSENT and never defaulted; the caller treats absence as hidden.

        One read answers at most ``PRESENCE_IDS_MAX`` people. NO DEV-MODE BYPASS: it names other
        people's choices."""
        check_internal_no_dev_bypass(request)
        wanted = []
        for part in (ids or "").split(","):
            part = part.strip()
            if part.isdigit() and int(part) not in wanted:
                wanted.append(int(part))
        if len(wanted) > PRESENCE_IDS_MAX:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"at most {PRESENCE_IDS_MAX} ids per read")
        if not wanted:
            return {"presence": {}}
        rows = (await db.execute(select(User).where(User.id.in_(wanted)))).scalars().all()
        return {"presence": {str(u.id): person_settings_mod.presence_choice(
            u.data if isinstance(u.data, dict) else {}) for u in rows}}

    @app.put("/internal/users/{user_id}/settings", include_in_schema=False)
    async def put_user_settings_internal(user_id: str, payload: dict, request: Request,
                                         db: AsyncSession = Depends(get_db)):
        """SET this person's settings — the write half of the door above.

        WHY IT HAD TO EXIST. The read door shipped alone: `person_settings.apply` had no caller
        anywhere, so identity could only ever answer DEFAULTS. Every person who had turned their
        minutes off, or who lives outside UTC, silently reverted on upgrade — mail resumed, in the
        wrong clock — and the vocabulary that was moved here to end "mail everybody everything, in
        UTC" produced exactly that. A read-only settings store is not a settings store.

        Partial: only the keys sent are changed. VALIDATED ALL-OR-NOTHING by `apply` — a
        half-applied change is a person who believes they turned two things off and turned one.
        Refusals name the vocabulary (422) rather than ignoring the key, because a setting that
        silently does nothing is worse than an error.

        `bot_name` IS REFUSED HERE, deliberately. It is a fact about the BOT, the meetings domain
        owns it, and it already has a door (`/internal/users/{id}/bot-context`, backed by the same
        `users.data.calendar_bot_name` this service stores). Accepting it on the PERSON's settings
        door would be a second name for one fact. The one-shot importer below still carries it into
        that store, which is what a migration off the old file has to do."""
        check_internal_no_dev_bypass(request)
        if not isinstance(payload, dict):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="body must be an object of settings to change")
        if person_settings_mod.BOT_NAME_KEY in payload:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "refused": "bot_name is not a person setting",
                "why": ("a bot default is a fact about the bot; meetings owns it and resolves it "
                        "on every spawn path through /internal/users/{id}/bot-context"),
                "the_settings_that_exist": person_settings_mod.read_person_facts({}),
            })
        from sqlalchemy.orm import attributes

        user = await _load_user(user_id, db, for_update=True)
        try:
            user.data = person_settings_mod.apply(
                user.data if isinstance(user.data, dict) else {}, payload)
        except person_settings_mod.Refused as refused:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused.detail)
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return person_settings_mod.read_person_facts(
            user.data if isinstance(user.data, dict) else {})

    @app.put("/internal/users/{user_id}/provider-subject", include_in_schema=False)
    async def put_provider_subject(user_id: str, payload: ProviderSubjectBindRequest, request: Request,
                                   db: AsyncSession = Depends(get_db)):
        """BIND this account to the OAuth identity signing in to it (signin.v1
        ``ProviderSubjectBindRequest``; rule in ``app/provider_subjects.py``). The terminal asks on
        every Google or Microsoft sign-in, after the account is found or created and before a token
        is minted: the first sign-in through a provider records its stable subject, a later one
        with the same subject passes, and one with another subject is refused with 409 and changes
        nothing. Internal tier without the dev-mode escape: it writes one named person's account."""
        check_internal_no_dev_bypass(request)
        from sqlalchemy.orm import attributes

        user = await _load_user(user_id, db, for_update=True)
        data = user.data if isinstance(user.data, dict) else {}
        try:
            new_data, bound = provider_subjects_mod.bind(data, payload.subject)
        except provider_subjects_mod.Mismatch as m:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail=f"this account is bound to another {m.args[0]} identity")
        if bound == "first":
            user.data = new_data
            attributes.flag_modified(user, "data")
            db.add(user)
            await db.commit()
        return {"bound": bound}

    @app.put("/internal/users/{user_id}/email-verified", include_in_schema=False)
    async def put_email_verified(user_id: str, payload: EmailVerifiedRequest, request: Request,
                                 db: AsyncSession = Depends(get_db)):
        """RECORD that this account's address was proven at sign-in: the terminal asks after an
        emailed sign-in link was redeemed (`magic_link`) or an identity provider vouched for the
        address (`oidc:<provider>`). A direct login without proof of the inbox never calls it. It is
        what lets a company domain be verified through an admin email on it (`public_profile`).
        Internal tier without the dev-mode escape: it writes one named person's account."""
        check_internal_no_dev_bypass(request)
        from sqlalchemy.orm import attributes
        from . import public_profile as public_profile_mod

        user = await _load_user(user_id, db, for_update=True)
        data = user.data if isinstance(user.data, dict) else {}
        try:
            new_data = public_profile_mod.record_email_verified(data, str(user.email or ""), via=payload.via)
        except public_profile_mod.Refused as r:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=r.detail)
        user.data = new_data
        try:
            attributes.flag_modified(user, "data")
        except Exception:  # noqa: BLE001 — a plain object in the offline tests
            pass
        db.add(user)
        await db.commit()
        return {"verified": new_data[public_profile_mod.EMAIL_VERIFIED_KEY]["email"]}

    @app.post("/admin/users/{user_id}/settings/import", include_in_schema=False,
              dependencies=[Depends(verify_admin_token)])
    async def import_user_settings(user_id: str, payload: dict,
                                   db: AsyncSession = Depends(get_db)):
        """THE ONE-SHOT MIGRATION off `.settings.json`, driven by an operator.

        The body is that file's own shape — a flat object, e.g.
        ``{"timezone": "Europe/Lisbon", "mail_minutes": false, "bot_name": "Notes"}``. An operator
        who still has those files (they lived in each person's workspace in the AGENT domain) POSTs
        each one here; `plan_import` decides, and its three rules are the migration's whole
        contract: a key the person has ALREADY set through the write door is KEPT (so the sweep is
        re-runnable across an estate where somebody has since changed a preference), `bot_name` goes
        into the BOT's own store and only when that store is empty (nobody's bot changes name in
        either direction), and an unknown key is DROPPED rather than refused (a migration that stops
        on one odd key leaves half the estate on the old store, and there is no second run that
        fixes that).

        ADMIN-TIER, not internal: it is an operator act on a named person, and the operator token is
        the credential an operator has. The response says what happened to every key — imported,
        kept, dropped — because a migration whose result you cannot read is a migration nobody can
        confirm ran."""
        if not isinstance(payload, dict):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="body must be the old .settings.json object")
        from sqlalchemy.orm import attributes

        user = await _load_user(user_id, db, for_update=True)
        new_data, imported, kept, dropped = person_settings_mod.plan_import(
            user.data if isinstance(user.data, dict) else {}, payload)
        user.data = new_data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return {
            "imported": sorted(imported),
            "kept": kept,
            "dropped": dropped,
            "settings": person_settings_mod.read(
                user.data if isinstance(user.data, dict) else {}),
        }


    # --- internal tier: per-user spawn context — the auto-join sweep's stand-in for the headers
    #     the gateway injects on POST /bots (X-User-Limits + webhook config from /internal/validate).
    #     Same shape /internal/validate returns for those fields, keyed by user id. ---
    @app.get("/internal/users/{user_id}/bot-context", include_in_schema=False)
    async def get_bot_context(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        data = user.data if isinstance(user.data, dict) else {}
        resp: dict = {
            # The admin account launches no bot, whatever its row says (app/admin_account.py).
            # A pay-as-you-go account with the bot limit switch off: None, no cap (validate.bot_cap).
            "max_concurrent": validate_mod.bot_cap(
                user.max_concurrent_bots, is_account=admin_account.is_admin_account(user.email, data),
                data=data),
            "bot_name": data.get("calendar_bot_name") or "Vexa",
            # The owner's auto-join block list, enforced by meeting-api's sweep. Always stated, so
            # the sweep never has to tell "no list" from "an older identity".
            "auto_join_block": list(data.get("auto_join_block") or []),
        }
        # Fixture collection: whether this spawn tapes its raw captured-signal stream.
        # ALWAYS present in the response — a missing key downstream is indistinguishable from an
        # unreachable identity, and bot_spawn must default ON in BOTH cases, so it is stated here
        # rather than inferred there.
        # guest_prelobby_failure: person > organisation (platform `meet_join`) > default.
        person = data.get("person_settings") if isinstance(data.get("person_settings"), dict) else {}
        resp["guest_prelobby_failure"] = platform_settings_mod.guest_prelobby_failure(
            person.get("guest_prelobby_failure"), await read_platform_setting("meet_join", db))
        resp["capture_signal"] = _resolve_capture_signal(
            data, await read_platform_setting("diagnostics", db)
        )
        # The account's bot limits (bot-limits.v1): always stated, so meetings can tell an identity
        # that has none from one too old to send them. Admission comes from the environment only.
        resp[bot_admission_mod.KEY] = bot_admission_mod.resolve(user)
        if data.get("webhook_url"):
            resp["webhook_url"] = data["webhook_url"]
            if data.get("webhook_secret"):
                resp["webhook_secret"] = data["webhook_secret"]
            if data.get("webhook_events"):
                resp["webhook_events"] = data["webhook_events"]
        # The effective transcription backend (user pref > platform setting) — bot_spawn overrides
        # its env-derived TRANSCRIPTION_SERVICE_URL/TOKEN with this when present. The token crosses
        # ONLY this internal hop.
        user_transcription = data.get("transcription_prefs") or {}
        platform_transcription = await read_platform_setting("transcription", db)
        if user_transcription.get("url"):
            # Selecting a customer endpoint changes the credential owner too. Never fill a
            # missing customer token/model from the platform record: that would disclose a Vexa
            # provider credential to an arbitrary customer-controlled host.
            transcription = {
                key: user_transcription[key]
                for key in TRANSCRIPTION_FIELDS
                if user_transcription.get(key) not in (None, "")
            }
        else:
            # A person's model names what THEIR endpoint serves. With no endpoint of their own it is
            # not sent to the deployment's, which would answer it as an unknown model.
            transcription = _resolve_effective(
                {k: v for k, v in user_transcription.items() if k != "model"},
                platform_transcription,
                TRANSCRIPTION_FIELDS,
            )
        # The person's default transcription language (transcription-language.v1 user tier), only
        # when they set one; meetings decides its precedence against the request and the deployment.
        language = transcription_language_mod.for_bot_context(user_transcription)
        if language:
            resp["transcription_language"] = language
        if transcription:
            # Ownership follows the URL that will actually serve this spawn. This non-secret
            # discriminator crosses only the internal bot-context edge; the URL/token remain
            # internal and never enter the public completion provenance.
            transcription["provider"] = (
                "customer" if user_transcription.get("url") else "vexa"
            )
            resp["transcription"] = transcription
        return resp

    app.include_router(platform_settings_mod.router)  # GET/PUT /internal/settings/{key}

    # --- internal tier: the dispatch-time model config — agent-api resolves the subject's
    #     effective model setup (user pref > platform setting) in ONE call. Secrets (api_key)
    #     cross ONLY this internal hop, straight into the worker's brokered env.
    @app.get("/internal/users/{user_id}/model-config", include_in_schema=False)
    async def get_model_config(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
        check_internal_no_dev_bypass(request)
        user = await _load_user(user_id, db)
        data = user.data if isinstance(user.data, dict) else {}
        return {"models": _effective_models(
            data.get("model_prefs") or {},
            await read_platform_setting("models", db),
        )}

    @app.get("/")
    async def root():
        return {"message": "Vexa Admin API"}

    return app
