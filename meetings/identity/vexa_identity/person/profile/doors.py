"""The PUBLIC PROFILE doors (``profile.py``, ``company_verification.py``). Every door answers 403 ``feature_disabled``
unless ``public_profiles`` is switched on BY NAME (``VEXA_FEATURES``; ``all`` does not).

    The person, with their own credential:
      GET  /user/profile                      their profile: every field and its public flag, the
                                              state, how many orgs link to it (a count only)
      PUT  /user/profile                      {fields: {name: {value, public}, …}, publish?}
      POST /user/profile/withdraw             hide the whole profile (values kept)
      POST /user/company-verification         {domain} → the TXT record to add
      POST /user/company-verification/check   verified by the TXT record, or an own verified email on it
    Anyone signed in (the directory — no enumeration):
      GET  /user/directory/profiles?q=        ≥ 3 letters, ≤ 10 answers, rate-limited per person
      GET  /user/directory/profiles/{handle}  one published profile, by its opaque handle
    crm-api, with the internal secret:
      GET  /internal/profiles/{handle}        the public view, read live — never copied
      POST /internal/profiles/{handle}/links  {org, linked} — kept only as a salted hash, for the count
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity.schema.models import User
from vexa_identity.person.profile import company_verification, profile as pp
from vexa_identity.db import get_db
from vexa_identity.declared_settings import settings
from vexa_identity.callers.internal_secret import check_internal

LIMITER = pp.RateLimiter(per_minute=settings.integer("VEXA_DIRECTORY_READS_PER_MINUTE", 30))
PREFIXES = ("/user/profile", "/user/directory/", "/user/company-verification", "/internal/profiles/")


class ProfileEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: dict = Field(default_factory=dict, description="name, photo, role, company, links, bio — each {value, public}")
    publish: Optional[bool] = Field(default=None, description="true publishes, false unpublishes, absent keeps")


class Domain(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(max_length=253)


class LinkChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org: str = Field(min_length=1, max_length=200)
    linked: bool


async def published_rows(db: AsyncSession) -> list:
    """Every row with a published profile, as (id, data, email). Seam for the offline tests."""
    q = select(User.id, User.data, User.email).where(User.data[pp.DATA_KEY]["published"].as_boolean().is_(True))
    return [(r[0], r[1] or {}, r[2]) for r in (await db.execute(q)).all()]


#: The expression `ix_users_public_profile_handle` indexes (schema/models.py), spelled the same.
HANDLE_EXPR = "((data -> 'public_profile') ->> 'handle')"


async def user_by_id(db: AsyncSession, user_id: int) -> Optional[User]:
    """One user by id (the legacy-profile door)."""
    return await db.get(User, user_id)


async def user_by_handle(db: AsyncSession, handle: str, *, for_update: bool = False) -> Optional[User]:
    """The owner of a handle. Reads take no row lock; only the link write does."""
    from sqlalchemy import bindparam, text  # noqa: PLC0415
    q = select(User).where(text(f"{HANDLE_EXPR} = :handle").bindparams(bindparam("handle", handle)))
    if for_update:
        q = q.with_for_update()
    return (await db.execute(q)).scalars().first()


def build_router(get_person: Callable, get_person_for_update: Callable) -> APIRouter:
    router = APIRouter()

    async def _save(user: User, data: dict, db: AsyncSession) -> None:
        from sqlalchemy.orm import attributes
        user.data = data
        try:
            attributes.flag_modified(user, "data")
        except Exception:  # noqa: BLE001 — a plain object in the offline tests
            pass
        db.add(user)
        await db.commit()

    def _data(user) -> dict:
        return dict(user.data) if isinstance(getattr(user, "data", None), dict) else {}

    # ── RETIRED: THE profile is the person's claimed
    # CRM record (crm-api `/person/profile`, terminal `/api/person/profile`, public page `/p/<handle>`).
    # One writer: this profile's write path is closed; its reads stay for one release, marked retired,
    # and its values move into the claimed profile when the person claims (`/internal/users/{id}/
    # legacy-profile`, read by crm-api once, on the claim).
    @router.get("/user/profile")
    async def profile_read(user: User = Depends(get_person)):
        """RETIRED, read-only for one release: your old public profile, with where it moved."""
        return {**pp.read_own(_data(user)), "retired": True, "moved_to": pp.MOVED_TO}

    @router.put("/user/profile")
    async def profile_edit(edit: ProfileEdit, user: User = Depends(get_person_for_update)):
        """RETIRED: the profile moved to your claimed record; this write path is closed."""
        raise HTTPException(status.HTTP_410_GONE, detail=pp.moved())

    @router.post("/user/profile/withdraw")
    async def profile_withdraw(user: User = Depends(get_person_for_update)):
        """RETIRED: switch the public page off on your claimed profile instead."""
        raise HTTPException(status.HTTP_410_GONE, detail=pp.moved())

    @router.get("/internal/users/{user_id}/legacy-profile", include_in_schema=False)
    async def legacy_profile(user_id: str, request: Request, db: AsyncSession = Depends(get_db)):
        """The person's old profile values (their own entries, with the public flags), for crm-api to
        carry into the record they just claimed. Internal tier only; never a public read."""
        check_internal(request)
        try:
            uid = int(user_id)
        except ValueError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no such user")
        owner = await user_by_id(db, uid)
        if owner is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no such user")
        own = pp.read_own(_data(owner))
        return {"handle": own["handle"], "published": own["published"], "fields": own["fields"]}

    @router.post("/user/company-verification")
    async def verify_start(body: Domain, user: User = Depends(get_person_for_update),
                           db: AsyncSession = Depends(get_db)):
        """Start verifying a company domain: add the TXT record this answers, then check."""
        try:
            data = company_verification.start_verification(_data(user), body.domain)
        except pp.Refused as r:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=r.detail)
        await _save(user, data, db)
        v = data[company_verification.VERIFY_KEY]
        return {"domain": v["domain"], "txt": v["txt"],
                "how": f"Add a TXT record on {v['domain']} with the value {v['txt']}, then check. "
                       "An email of yours on that domain, once verified, also proves it."}

    @router.post("/user/company-verification/check")
    async def verify_check(user: User = Depends(get_person_for_update), db: AsyncSession = Depends(get_db)):
        data = _data(user)
        v = data.get(company_verification.VERIFY_KEY) or {}
        if not v.get("domain"):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="start a verification first")
        email = str(getattr(user, "email", "") or "")
        data = company_verification.check_verification(
            data, txt_records=company_verification.txt_records(v["domain"]), email=email,
            email_verified=company_verification.email_is_verified(data, email))
        await _save(user, data, db)
        return data[company_verification.VERIFY_KEY]

    @router.get("/user/directory/profiles")
    async def directory_search(request: Request, q: str = "", user: User = Depends(get_person),
                               db: AsyncSession = Depends(get_db)):
        """Find published profiles by name, role or company (at least 3 letters; at most 10 answers)."""
        if not LIMITER.allow(f"u:{user.id}"):
            return JSONResponse(status_code=429, content={"detail": "too many directory reads — try again in a minute"})
        if len(q.strip()) < pp.MIN_QUERY:
            return {"profiles": []}
        return {"profiles": pp.search(await published_rows(db), q)}

    @router.get("/user/directory/profiles/{handle}")
    async def directory_profile(handle: str):
        """RETIRED: a profile's page is `/p/<handle>` now (the claimed record's public page, which
        keeps the handle a claim carries over). Redirects for one release."""
        if not pp.HANDLE_RE.fullmatch(handle or ""):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no such profile")
        # the body says it too: the gateway relays the status and body, not the Location header
        return JSONResponse(status_code=status.HTTP_308_PERMANENT_REDIRECT, headers={"Location": f"/p/{handle}"},
                            content={"retired": True, "moved_to": f"/p/{handle}"})

    @router.get("/internal/profiles/{handle}", include_in_schema=False)
    async def internal_profile(handle: str, request: Request, db: AsyncSession = Depends(get_db)):
        check_internal(request)
        owner = await user_by_handle(db, handle)
        view = pp.public_view(_data(owner), email=getattr(owner, "email", None)) if owner is not None else None
        if view is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no such profile")
        return view

    @router.post("/internal/profiles/{handle}/links", include_in_schema=False)
    async def internal_link(handle: str, body: LinkChange, request: Request, db: AsyncSession = Depends(get_db)):
        check_internal(request)
        owner = await user_by_handle(db, handle, for_update=True)
        if owner is None or (body.linked and pp.public_view(_data(owner)) is None):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no such profile")
        await _save(owner, pp.link(_data(owner), body.org, body.linked), db)
        return {"linked": body.linked}

    return router


def gate(app) -> None:
    """Refuse every profile door with ``feature_disabled`` unless ``public_profiles`` is on by name."""
    @app.middleware("http")
    async def _public_profiles_switch(request: Request, call_next):
        path = request.url.path
        if (path == "/user/profile" or any(path.startswith(p) for p in PREFIXES)) and not pp.feature_on():
            return JSONResponse(status_code=403, content={"detail": pp.refusal()})
        return await call_next(request)
