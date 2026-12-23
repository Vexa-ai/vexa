"""The grammar of the sign-in allow-list: exact addresses and @domain entries.

The list in force is the deployment's `VEXA_SIGNIN_ALLOW` plus the `signin` platform setting an
administrator edits. A domain entry matches that domain exactly, an exact entry that address exactly,
and case never matters. There is no pattern syntax; the entry `*` alone means everyone, and only the
deployment may write it, where the boot warns about it: the setting refuses it, and a `*` already
stored there is ignored.
"""
from __future__ import annotations

import os
import re
from typing import Iterable, List, Optional, Tuple

ENV_KEY = "VEXA_SIGNIN_ALLOW"
# The explicit "everyone may sign in" entry. Accepted only as a whole entry, never as a pattern.
WILDCARD = "*"
SETTING_KEY = "signin"
SETTING_FIELD = "allow"
SETTING_FIELDS = (SETTING_FIELD,)
# Bounds. An address is at most 254 characters (RFC 5321); a list longer than this is a directory,
# and a domain entry is the tool for that.
MAX_ENTRY_LEN = 254
MAX_ENTRIES = 1000
#: Why the admin-edited list refuses `*`. Opening the instance to every address is the operator's
#: decision, made in the deployment's environment where the boot warns about it — not a Settings
#: entry that opens the instance with nothing logged.
WILDCARD_OPERATOR_ONLY = (f"'{WILDCARD}' (anyone may sign in) is an operator-only opt-in: it is set in "
                          f"{ENV_KEY} on the deployment, not here. This list takes addresses and "
                          f"@domain entries.")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN_RE = re.compile(rf"^{_LABEL}(?:\.{_LABEL})+$")
_LOCAL_RE = re.compile(r'^[^\s@,;<>"]+$')
# Separators an operator plausibly types between entries: commas, semicolons, any whitespace
# (so one-per-line from a textarea works the same as an env var on one line).
_SPLIT_RE = re.compile(r"[\s,;]+")


class InvalidAllowList(ValueError):
    """At least one entry is neither an address nor an @domain. Carries every problem, so the
    caller can say all of them at once rather than one per round-trip."""

    def __init__(self, problems: List[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


# ── the list in force ──


def effective(env: Iterable[str], setting_value) -> List[str]:
    """The effective list: the env entries plus the settings entries, de-duplicated. Invalid stored
    entries (only possible if the row was written around the validator) are dropped, never
    widened — and so is a stored `*`, written before the setting refused it: only the operator's
    `VEXA_SIGNIN_ALLOW` opens the instance (:func:`stored_wildcard` names it at boot)."""
    stored = [e for e in parse(setting_value)[0] if e != WILDCARD]
    out: List[str] = []
    seen = set()
    for entry in list(env) + stored:
        if entry not in seen:
            seen.add(entry)
            out.append(entry)
    return out


def env_entries() -> Tuple[List[str], List[str]]:
    """The deployment's seed, `VEXA_SIGNIN_ALLOW`, read on every call (so a test or an operator
    sees the value now in the environment, not the one at import). An invalid entry never matches
    anything; it is reported, never guessed into a domain."""
    return parse(os.getenv("VEXA_SIGNIN_ALLOW", ""))


def matches(email, entries: Iterable[str]) -> bool:
    """Does this address match an exact entry, or the @domain entry for its domain?"""
    e = normalize_email(email)
    if not is_address(e):
        return False
    allowed = set(entries)
    if WILDCARD in allowed:
        return True
    return e in allowed or ("@" + e.rpartition("@")[2]) in allowed


# ── writing the administrator's half ──


def normalize_setting(raw) -> str:
    """The canonical stored form of an admin-written list: valid entries joined by ", ".

    ALL-OR-NOTHING: one bad entry refuses the whole write. Storing the good half and dropping the
    rest would answer 200 for a list that is not the one the admin typed — the same silent partial
    write `PUT /internal/settings/{key}` already refuses for unknown fields. `*` is one of the
    refused entries here (:data:`WILDCARD_OPERATOR_ONLY`)."""
    valid, problems = parse(raw)
    if WILDCARD in valid:
        valid = [e for e in valid if e != WILDCARD]
        problems = problems + [WILDCARD_OPERATOR_ONLY]
    if problems:
        raise InvalidAllowList(problems)
    if len(valid) > MAX_ENTRIES:
        raise InvalidAllowList([f"{len(valid)} entries — at most {MAX_ENTRIES}; "
                                f"use an @domain entry for a whole organisation"])
    return ", ".join(valid)


def stored_wildcard(setting_value) -> bool:
    """Does the admin-edited setting hold `*`? It is ignored (:func:`effective`); the boot says so,
    so an operator who finds it there knows the setting did not open the instance."""
    return WILDCARD in parse(setting_value)[0]


# ── one entry ──


def parse(raw) -> Tuple[List[str], List[str]]:
    """(valid entries, de-duplicated in the order written; one sentence per invalid entry)."""
    valid: List[str] = []
    problems: List[str] = []
    seen = set()
    for entry in split_entries(raw):
        problem = entry_problem(entry)
        if problem:
            problems.append(problem)
        elif entry not in seen:
            seen.add(entry)
            valid.append(entry)
    return valid, problems


def split_entries(raw) -> List[str]:
    """The raw entries, lower-cased and trimmed, in the order written. Accepts a string (any of the
    separators above) or a list of strings."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        parts: Iterable[str] = (str(x) for x in raw)
    else:
        parts = _SPLIT_RE.split(str(raw))
    return [p.strip().lower() for p in parts if p and p.strip()]


def entry_problem(entry: str) -> Optional[str]:
    """None when `entry` is a valid allow-list entry, else one sentence saying what is wrong."""
    if entry == WILDCARD:
        return None
    if len(entry) > MAX_ENTRY_LEN:
        return f"{entry[:40]!r}… is longer than {MAX_ENTRY_LEN} characters"
    if entry.startswith("@"):
        return None if _DOMAIN_RE.match(entry[1:]) else (
            f"{entry!r} is not a domain entry (write a domain as @example.com)")
    local, at, domain = entry.rpartition("@")
    if not at:
        if _DOMAIN_RE.match(entry):
            return (f"{entry!r} has no @ — write @{entry} to allow everyone at that domain, "
                    f"or a full address to allow one person")
        return f"{entry!r} is neither an email address nor an @domain entry"
    if not local or not _LOCAL_RE.match(local) or not _DOMAIN_RE.match(domain):
        return f"{entry!r} is not a valid email address"
    return None


def normalize_email(email) -> str:
    return str(email or "").strip().lower()


def is_address(email: str) -> bool:
    """The minimal shape every sign-in door already enforces: something@domain.tld, no spaces."""
    local, at, domain = email.rpartition("@")
    return bool(at and local and "." in domain and not any(c.isspace() for c in email))
