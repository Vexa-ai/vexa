"""The rule: may this address sign in, and why.

Every sign-in door ends in find-or-create, so this is asked before anything is created or sent. A
sign-in is admitted when the address is one of:

  * an administrator: the claimed one, or an address in `VEXA_ADMIN_EMAILS` or `VEXA_ADMIN_ACCOUNT`;
  * an existing user, so an upgrade locks nobody out;
  * on the allow-list (`vexa_identity.allow_list`);
  * invited by a member, by an invite this deployment mailed to it, unless the operator closed that;
  * on an instance nobody has claimed and nothing has been configured for, the holder of the one-time
    claim code, because that sign-in is the claim.

An instance is closed by default. The sign-in pages only ask and obey: `admit` gathers what the service knows about the address, `decide` is the rule.
"""
from __future__ import annotations

import os
from typing import Iterable, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import allow_list
from vexa_identity.allow_list import ENV_KEY, WILDCARD, env_entries, is_address, matches, normalize_email
from vexa_identity.signin.admin_claim import ADMIN_EMAILS_ENV, admin_claimed, admin_emails, claim_record
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_account, admin_claim, claim_code
from vexa_identity.signin.allowed_now import effective_allow

# The admission reasons. Named, so a log line and a test read the same word.
WHY_ADMIN = "admin"
WHY_ADMIN_EMAIL = "admin-email"
#: `VEXA_ADMIN_ACCOUNT` names this address: the deployment's dedicated admin account (admin_account.py).
WHY_ADMIN_ACCOUNT = "admin-account"
WHY_EXISTING_USER = "existing-user"
WHY_ALLOW_LIST = "allow-list"
WHY_CLAIM_CODE = "claim-code"
WHY_INVITED = "invited"
WHY_NOT_ALLOWED = "not-allowed"


def open_to_everyone() -> bool:
    """True when the deployment's `VEXA_SIGNIN_ALLOW` holds the `*` entry: anybody with an address
    may sign in. Boot logs a warning while it is set, so an open instance is never open silently."""
    valid, _ = env_entries()
    return WILDCARD in valid


def boot_problems() -> List[str]:
    """Every malformed entry in the two sign-in lists the deployment sets, each naming its key.

    The boot refuses on any of them (`boot_checks.refuse_malformed_settings`, "validate at boot, fail
    fast"). A malformed entry never matches anything, so left alone it fails silently and in the
    worst direction: a typo in `VEXA_ADMIN_EMAILS` leaves the instance without the admin it names
    while still closing the claim, and a typo in `VEXA_SIGNIN_ALLOW` turns away the people it was
    written for. Only the deployment's halves are checked here; the admin-edited setting is validated
    when it is written."""
    _, allow_problems = env_entries()
    _, admin_problems = admin_emails()
    return ([f"{ENV_KEY}: {p}" for p in allow_problems]
            + [f"{ADMIN_EMAILS_ENV}: {p}" for p in admin_problems])


def decide(email, *, user_exists: bool, is_admin: bool, admin_claimed: bool,
           allow: Iterable[str], admins: Iterable[str] = (),
           claim_code_ok: bool = False,
           admin_accounts: Iterable[str] = (),
           invited: bool = False, invites_admit: bool = True) -> Tuple[bool, str]:
    """(admitted, why). The order only decides which reason is reported, except for the last row:
    an instance nobody has claimed and nothing has been configured for admits a sign-in that holds
    the claim code, because that sign-in is the claim. `is_admin` is the claimed role on the user
    row; `admins` is `VEXA_ADMIN_EMAILS`; `claim_code_ok` says the sign-in presented the live code;
    `admin_accounts` is `VEXA_ADMIN_ACCOUNT` — the deployment names its admin account, so that address
    may sign in to be created (and is stamped only if it has no row yet: `admin_account`)."""
    e = normalize_email(email)
    if not is_address(e):
        return False, WHY_NOT_ALLOWED
    admins = set(admins)
    allow = list(allow)
    if is_admin:
        return True, WHY_ADMIN
    if e in admins:
        return True, WHY_ADMIN_EMAIL
    if e in set(admin_accounts):
        return True, WHY_ADMIN_ACCOUNT
    if user_exists:
        return True, WHY_EXISTING_USER
    if matches(e, allow):
        return True, WHY_ALLOW_LIST
    # AN INVITE IS A WAY IN (a new deployment admits invited addresses by default).
    # `invited` is the terminal's join POST, made only after agent-api spent the sign-in half of an
    # invite this deployment MAILED to this exact address — the mailbox is proven and a member of a
    # workspace asked for this person. The operator can close it (`VEXA_SIGNIN_INVITES_ADMIT=0`).
    if invited and invites_admit:
        return True, WHY_INVITED
    if not admin_claimed and not admins and not allow and claim_code_ok:
        return True, WHY_CLAIM_CODE
    return False, WHY_NOT_ALLOWED


def invites_admit() -> bool:
    """`VEXA_SIGNIN_INVITES_ADMIT` — on unless the operator set it to 0/false/off."""
    return (os.getenv("VEXA_SIGNIN_INVITES_ADMIT", "1") or "1").strip().lower() not in ("0", "false", "off", "no")


async def admit(email: str, db: AsyncSession, *, claim_code_value: Optional[str] = None,
                via_invite: bool = False) -> "tuple[bool, str]":
    """(admitted, why) for this address — THE decision every sign-in door asks, here and from
    `POST /connect` (`connect.py`, which presents no claim code and no invite)."""
    email = allow_list.normalize_email(email)
    if not allow_list.is_address(email):
        return False, WHY_NOT_ALLOWED
    user = (await db.execute(
        select(User).where(func.lower(User.email) == email).limit(1)
    )).scalars().first()
    data = user.data if user is not None and isinstance(user.data, dict) else {}
    admins, _ = admin_claim.admin_emails()
    allow = await effective_allow(db)
    # The claim-code door is only consulted when nothing else could admit and it is open at all
    # (nobody claimed, nothing configured) — two queries fewer on the common path.
    admin_claimed_now, code_ok = True, False
    if user is None and not admins and not allow:
        admin_claimed_now = await admin_claimed(db)
        if not admin_claimed_now:
            code_ok = claim_code.matches(claim_code_value, await claim_record(db))
    return decide(
        email,
        user_exists=user is not None,
        is_admin=data.get("is_admin") is True,
        admins=admins,
        admin_claimed=admin_claimed_now,
        allow=allow,
        claim_code_ok=code_ok,
        admin_accounts=admin_account.designated()[0],
        invited=via_invite,
        invites_admit=invites_admit(),
    )
