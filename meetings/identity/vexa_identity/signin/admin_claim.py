"""Who is an administrator, and who may claim the role.

An instance has an administrator when a user holds the role (`users.data.is_admin`) or the
deployment names administrators in `VEXA_ADMIN_EMAILS`. Otherwise the role is claimed once, with the
one-time code (`claim_code`), and by an address on the allow-list while one is configured.
"""
from __future__ import annotations

import os
from typing import Iterable, List, Tuple, Optional

from vexa_identity.allow_list import WILDCARD, entry_problem, matches, normalize_email, split_entries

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
