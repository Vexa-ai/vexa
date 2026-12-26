"""Who may use a company bot account, and who may manage one."""
from __future__ import annotations

import os
from typing import Optional

COMPANY_BOT_USE_ENV = "VEXA_COMPANY_BOT_USE"
POLICY_VALUES = ("all", "admins", "admin_account", "none")
DEFAULT_POLICY = "admins"

#: What a person is when identity cannot answer: neither role.
NO_ROLES = {"is_admin": False, "admin_account": False}


def company_bot_use(env: Optional[dict] = None) -> str:
    """`VEXA_COMPANY_BOT_USE`; an unknown value reads as `admins`."""
    env = os.environ if env is None else env
    raw = (env.get(COMPANY_BOT_USE_ENV) or "").strip().lower()
    return raw if raw in POLICY_VALUES else DEFAULT_POLICY


def owner_of(user_id: int) -> str:
    """A person as an account's owner is named: `user:<id>`."""
    return f"user:{int(user_id)}"


def visible(account: dict, user_id: int) -> bool:
    """A person sees their own accounts and the company's; anyone else's does not exist for them."""
    return account.get("owner") in (owner_of(user_id), "company")


def usable(account: dict, *, user_id: int, policy: str, roles: dict) -> bool:
    """May this person send a bot that joins as this account: always their own; a company account
    as `policy` and their roles say."""
    if account.get("owner") == owner_of(user_id):
        return True
    if account.get("owner") != "company":
        return False
    if policy == "all":
        return True
    if policy == "admins":
        return bool(roles.get("is_admin") or roles.get("admin_account"))
    if policy == "admin_account":
        return bool(roles.get("admin_account"))
    return False


def manages_company(roles: dict, *, sessions_who: str) -> bool:
    """May this person sign in, sign in again, check or delete a company account: the admin account
    always; an instance admin unless sessions are narrowed to `admin_account`."""
    if roles.get("admin_account") is True:
        return True
    return sessions_who in ("admins", "all") and roles.get("is_admin") is True
