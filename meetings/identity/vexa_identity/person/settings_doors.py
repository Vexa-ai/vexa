"""The routes over a person's settings: their own, by their credential; the reads and the write other
services make by user id, with the internal secret; the operator's one-time import; and identity's MCP
tool manifest.

`build_router` holds the person's own routes. The caller's credential names the person, so no path there
carries a user id. `router` holds the rest.
"""
import json as _json
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import delegation as delegation_mod
from vexa_identity.schema.models import User
from vexa_identity.person import notification_policy as notification_policy_mod
from vexa_identity.person import settings as person_settings_mod
from vexa_identity.person import workspace_regime as workspace_regime_mod
from vexa_identity.db import get_db
from vexa_identity.callers.admin_key import verify_admin_token
from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.people.load import load_user

#: Identity's MCP tool manifest, served at `/.well-known/mcp-tools.json`. It sits inside
#: the package because, of this service's folders, the image copies only vexa_identity/ and admin_api/ (Dockerfile).
_MCP_MANIFEST = Path(__file__).resolve().parents[1] / "mcp.tools.v1.json"


class UserSettingChange(BaseModel):
    """One of the person's settings, changed — the body behind `settings_set`."""
    model_config = ConfigDict(extra="forbid")
    setting: str = Field(..., description="The setting: timezone, mail_minutes, mail_join, mail_rsvp, mail_prep, guest_prelobby_failure or presence.")
    value: str = Field(..., description="Its new value — an IANA zone for timezone; retry_signed_in, guest_retry, fail or empty for guest_prelobby_failure; on/off for the rest.")


class WorkspaceRegimeChange(BaseModel):
    """Where the person's own workspace lives — the body behind `workspace_regime_set`."""
    model_config = ConfigDict(extra="forbid")
    mode: str = Field(..., description="`local` (a directory on their machine) or `cloud` (server-side).")
    local_path: str = Field("", description="For `local`: the ABSOLUTE directory on their machine.")


#: What a worker is told when it tries to change a setting only the person changes themselves.
PERSON_ONLY_REFUSAL = ("this is the person's own choice — they switch it in their own settings; "
                       "a worker acting for them does not change it")


def _delegated(request: Request) -> bool:
    key = request.headers.get("X-API-Key") or ""
    return bool(key) and delegation_mod.is_delegation_token(key)


def build_router(get_current_user: Callable, get_current_user_for_update: Callable) -> APIRouter:
    """The person-scoped doors, bound to main's credential dependencies."""
    router = APIRouter()

    async def _save_user_data(user: User, data: dict, db: AsyncSession) -> None:
        from sqlalchemy.orm import attributes
        user.data = data
        attributes.flag_modified(user, "data")
        db.add(user)
        await db.commit()

    @router.get("/user/settings")
    async def get_user_settings(user: User = Depends(get_current_user)):
        """How Vexa behaves for THIS person — every setting, and what each one means. Per-person,
        effective from the next meeting; changing one never touches anyone else."""
        data = user.data if isinstance(user.data, dict) else {}
        return {
            # The person facts, plus the person's own tier of guest_prelobby_failure (a bot
            # fact flows never reads, so it is not among read_person_facts; the person sees and sets it here).
            "settings": {**person_settings_mod.read_person_facts(data),
                         "guest_prelobby_failure": person_settings_mod.read(data)["guest_prelobby_failure"]},
            "what_each_means": {k: v[2] for k, v in person_settings_mod.VOCAB.items()},
            "to_change": "settings_set(setting=..., value=...) — one at a time",
        }

    @router.put("/user/settings")
    async def set_user_setting(change: UserSettingChange, request: Request,
                               user: User = Depends(get_current_user_for_update),
                               db: AsyncSession = Depends(get_db)):
        """CHANGE ONE of this person's settings when they ask for something that is one. Set it
        rather than explaining it cannot be done, and never edit a flow to achieve it. on/off
        settings accept on/off, true/false, yes/no. An unknown setting is refused WITH the list."""
        if change.setting == person_settings_mod.BOT_NAME_KEY:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "refused": "bot_name is not a person setting",
                "why": "a bot default is a fact about the bot; update_bot_config and the bot's own "
                       "settings carry it",
                "the_settings_that_exist": person_settings_mod.PERSON_MEANINGS,
            })
        if change.setting in person_settings_mod.PERSON_ONLY and _delegated(request):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
                "refused": f"{change.setting} is changed by the person only",
                "why": PERSON_ONLY_REFUSAL})
        try:
            data = person_settings_mod.apply(
                user.data if isinstance(user.data, dict) else {}, {change.setting: change.value})
        except person_settings_mod.Refused as refused:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused.detail)
        await _save_user_data(user, data, db)
        after = person_settings_mod.read_person_facts(data)
        meaning = person_settings_mod.MEANINGS.get(change.setting, change.setting)
        return {
            "changed": {change.setting: after.get(change.setting)}, "settings": after,
            "tell_your_person": f"Done — {meaning}: now {after.get(change.setting)!r}. It applies from "
                                f"the next meeting.",
            "scope": "this is theirs alone; nobody else's Vexa changed",
        }

    @router.get("/user/notifications")
    async def get_user_notifications(user: User = Depends(get_current_user)):
        """How Vexa reaches THIS person outside the app (Settings → Notifications):
        channels, the idle delay before the one email, the digest, quiet hours, the daily attention
        budget, the per-room and per-workspace bell, and sounds. Answers the whole policy with its
        defaults filled, the clock it is stated in, and the global limits the delivery gate keeps."""
        return notification_policy_mod.answer(user.data if isinstance(user.data, dict) else {})

    @router.put("/user/notifications")
    async def set_user_notifications(request: Request, user: User = Depends(get_current_user_for_update),
                                     db: AsyncSession = Depends(get_db)):
        """CHANGE this person's notification policy — any subset of its keys, validated all-or-nothing.
        The person's own credential only: a worker acting for them may not change how they are
        reached (it is how they are interrupted, and the budget is theirs)."""
        if _delegated(request):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
                "refused": "notification settings are changed by the person only",
                "why": "how and when a person is interrupted is their own choice — they change it in "
                       "Settings → Notifications"})
        try:
            patch = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="body must be a JSON object")
        try:
            data = notification_policy_mod.apply(user.data if isinstance(user.data, dict) else {}, patch)
        except notification_policy_mod.Refused as refused:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused.detail)
        await _save_user_data(user, data, db)
        return notification_policy_mod.answer(data)

    @router.get("/user/workspace-regime")
    async def get_user_workspace_regime(user: User = Depends(get_current_user)):
        """Where this person's OWN workspace lives: `cloud` (server-side, the default) or `local` (a
        directory on their machine their agent manages with its native file tools)."""
        return {"regime": workspace_regime_mod.read(user.data if isinstance(user.data, dict) else {})}

    @router.put("/user/workspace-regime")
    async def set_user_workspace_regime(change: WorkspaceRegimeChange,
                                        user: User = Depends(get_current_user_for_update),
                                        db: AsyncSession = Depends(get_db)):
        """MOVE this person's own workspace: `local` with an ABSOLUTE `local_path` on their machine,
        or back to `cloud`. Group workspaces, company claims and flow outputs stay server-side in
        either mode."""
        try:
            data = workspace_regime_mod.apply(
                user.data if isinstance(user.data, dict) else {}, change.mode, change.local_path)
        except workspace_regime_mod.Refused as refused:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=refused.detail)
        await _save_user_data(user, data, db)
        rec = workspace_regime_mod.read(data)
        return {"regime": rec, **workspace_regime_mod.guidance(rec)}

    @router.get("/.well-known/mcp-tools.json", include_in_schema=False)
    async def mcp_tools_manifest():
        """Identity's MCP tool manifest — what the assembled MCP edge
        discovers and binds against this service's own OpenAPI. OPEN, like `/health`: it names
        routes and argument names, never data and never a credential."""
        try:
            return _json.loads(_MCP_MANIFEST.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail=f"this build carries no tool manifest: {e}") from e

    return router


router = APIRouter()


#: The most people one `/internal/presence` read answers — a desktop's members, bounded.
PRESENCE_IDS_MAX = 200


@router.get("/internal/users/{user_id}/settings", include_in_schema=False)
async def get_user_settings_internal(user_id: str, request: Request,
                                     db: AsyncSession = Depends(get_db)):
    """This person's settings, for flows. An allowed door: flows may call identity, and reading
    `.settings.json` off agent-api — which is what this replaces — was not.

    An unknown user is a 404 and never a defaulted answer: "defaults for somebody who exists"
    and "defaults for somebody who does not" are opposite facts, and the second one means a flow
    is about to mail a person who is not there.

    The person is named in the PATH by the caller, so an unauthenticated answer here would be a
    cross-user read of somebody's private preferences."""
    check_internal(request)
    user = await load_user(user_id, db)
    data = user.data if isinstance(user.data, dict) else {}
    # + the notification policy the delivery gate reads: one read, the
    # same door, so flows never has to ask twice before it decides whether to mail somebody.
    return {**person_settings_mod.read_person_facts(data),
            notification_policy_mod.KEY: notification_policy_mod.read(data)}


@router.get("/internal/presence", include_in_schema=False)
async def get_presence_internal(request: Request, ids: str = "",
                                db: AsyncSession = Depends(get_db)):
    """Each named person's own `presence` choice, for agent-api composing a desktop or the
    home's people strip: ``{"presence": {"<id>": true | false | null}}``. ``null`` is "never
    chosen" (shown by default) — agent-api needs that once, to carry an opt-out recorded before
    this setting existed without overriding a later choice. An unknown id, or one that is not
    an id, is ABSENT and never defaulted; the caller treats absence as hidden.

    One read answers at most ``PRESENCE_IDS_MAX`` people. It names other
    people's choices."""
    check_internal(request)
    wanted = []
    for part in (ids or "").split(","):
        part = part.strip()
        # An id is a users.id: ASCII digits that fit a 32-bit integer column.
        if not (part.isascii() and part.isdigit() and len(part) <= 10 and int(part) < 2**31):
            continue
        if int(part) not in wanted:
            wanted.append(int(part))
    if len(wanted) > PRESENCE_IDS_MAX:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"at most {PRESENCE_IDS_MAX} ids per read")
    if not wanted:
        return {"presence": {}}
    rows = (await db.execute(select(User).where(User.id.in_(wanted)))).scalars().all()
    return {"presence": {str(u.id): person_settings_mod.presence_choice(
        u.data if isinstance(u.data, dict) else {}) for u in rows}}


@router.put("/internal/users/{user_id}/settings", include_in_schema=False)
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
    check_internal(request)
    if not isinstance(payload, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="body must be an object of settings to change")
    if person_settings_mod.BOT_NAME_KEY in payload:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "refused": "bot_name is not a person setting",
            "why": ("a bot default is a fact about the bot; meetings owns it and resolves it "
                    "on every spawn path through /internal/users/{id}/bot-context"),
            "the_settings_that_exist": person_settings_mod.PERSON_MEANINGS,
        })
    if payload.get("in_person"):
        # Switched on only by the person, who confirms the text themselves; a service may switch it off.
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "refused": "in_person is switched on by the person only", "why": PERSON_ONLY_REFUSAL})
    from sqlalchemy.orm import attributes

    user = await load_user(user_id, db, for_update=True)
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


@router.post("/admin/users/{user_id}/settings/import", include_in_schema=False,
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
    if payload.get("in_person"):
        # Switched on only by the person, who confirms the text themselves; a service may switch it off.
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "refused": "in_person is switched on by the person only", "why": PERSON_ONLY_REFUSAL})
    from sqlalchemy.orm import attributes

    user = await load_user(user_id, db, for_update=True)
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
