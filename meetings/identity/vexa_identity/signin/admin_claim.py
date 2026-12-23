"""Who is an administrator, and who may claim the role.

An instance has an administrator when a user holds the role (`users.data.is_admin`) or the
deployment names administrators in `VEXA_ADMIN_EMAILS`. Otherwise the role is claimed once, with the
one-time code (`claim_code`), and by an address on the allow-list while one is configured.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Iterable, List, Tuple, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity.allow_list import WILDCARD, entry_problem, matches, normalize_email, split_entries
from vexa_identity.schema.models import PlatformSetting, User
from vexa_identity.signin import claim_code

ADMIN_EMAILS_ENV = "VEXA_ADMIN_EMAILS"
# The claim outcomes (`may_claim` and `POST /internal/bootstrap-admin`).
CLAIMED = "claimed"
CLAIM_ADMIN_EXISTS = "admin-exists"
CLAIM_NOT_ALLOWED = "not-allowed"
CLAIM_BAD_CODE = "bad-code"


def admin_emails() -> Tuple[List[str], List[str]]:
    """The administrators the deployment names, `VEXA_ADMIN_EMAILS` (comma-separated exact
    addresses), read on every call. (valid addresses; one sentence per invalid entry)."""
    valid: List[str] = []
    problems: List[str] = []
    for entry in split_entries(os.getenv(ADMIN_EMAILS_ENV, "")):
        problem = admin_email_problem(entry)
        if problem:
            problems.append(problem)
        elif entry not in valid:
            valid.append(entry)
    return valid, problems


def admin_email_problem(entry: str) -> Optional[str]:
    """None when `entry` is a usable admin address. An admin is one person: a domain entry would make
    everybody at that domain an administrator, so it is refused rather than widened."""
    if entry == WILDCARD:
        return f"{entry!r} is everyone — {ADMIN_EMAILS_ENV} names people, one full address each"
    if entry.startswith("@"):
        return f"{entry!r} is a domain — {ADMIN_EMAILS_ENV} names people, one full address each"
    return entry_problem(entry)


def is_admin(email, data, admins: Iterable[str]) -> bool:
    """THE admin test: the claimed role on the user row, or an address the deployment names."""
    claimed = isinstance(data, dict) and data.get("is_admin") is True
    return claimed or normalize_email(email) in set(admins)


def may_claim(email, *, admin_claimed: bool, allow: Iterable[str],
              admins: Iterable[str] = (), code_ok: bool = False) -> Tuple[bool, str]:
    """(may this user take the admin role now, why). Nobody, once an admin is claimed or while
    `VEXA_ADMIN_EMAILS` names the admins — those addresses already are. Otherwise only with the live
    claim code (`code_ok`): no code, no claim. And while an allow-list is configured, only an address
    on it: the first admin of a closed instance is one of its people."""
    if admin_claimed or list(admins):
        return False, CLAIM_ADMIN_EXISTS
    if not code_ok:
        return False, CLAIM_BAD_CODE
    allow = list(allow)
    if allow and not matches(email, allow):
        return False, CLAIM_NOT_ALLOWED
    return True, CLAIMED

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


async def claim_record(db: AsyncSession) -> dict:
    row = await db.get(PlatformSetting, claim_code.ROW_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def write_claim_record(db: AsyncSession, value: dict) -> None:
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
    admins, _ = admin_emails()
    rec = await claim_record(db)
    if admins or await admin_claimed(db):
        if claim_code.is_live(rec):
            await write_claim_record(db, {})
        await db.commit()
        return None, ("VEXA_ADMIN_EMAILS names the administrators" if admins
                      else "an administrator has claimed this instance")
    holder = None if force else claim_code.held_elsewhere(rec, host=host, now=now)
    if holder:
        await db.commit()
        return None, f"replica {holder} issued the claim code moments ago — it is in that replica's log"
    code = claim_code.generate()
    await write_claim_record(db, claim_code.record(code, host=host, now=now))
    await db.commit()
    return code, "issued"
