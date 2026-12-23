"""Every environment reading of bot accounts, done once: timeouts, who may open a browser, cost bounds."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional

from vexa_shared import outbound_url

SESSIONS_WHO_ENV = "VEXA_BROWSER_BOTS_WHO"
SIGNIN_EXTRA_HOSTS_ENV = "VEXA_BOT_SIGNIN_EXTRA_HOSTS"
MAX_BROWSERS_ENV = "VEXA_BOT_ACCOUNTS_MAX_BROWSERS"
OPENS_PER_HOUR_ENV = "VEXA_BOT_ACCOUNTS_OPENS_PER_HOUR"
MAX_PER_OWNER_ENV = "VEXA_BOT_ACCOUNTS_MAX_PER_OWNER"
MAX_COMPANY_ENV = "VEXA_BOT_ACCOUNTS_MAX_COMPANY"
SESSION_TIMEOUT_ENV = "VEXA_BOT_ACCOUNTS_SESSION_TIMEOUT_S"
CHECK_TIMEOUT_ENV = "VEXA_BOT_ACCOUNTS_CHECK_TIMEOUT_S"
WORKLOAD_HOST_ENV = "VEXA_BOT_ACCOUNTS_WORKLOAD_HOST"
ACCOUNT_MAX_MEETINGS_ENV = "VEXA_BOT_ACCOUNT_MAX_MEETINGS"
CALLBACK_BASE_ENV = "MEETING_API_URL"

#: Live meetings one bot account serves at once when the env names none; the env may say 1..100.
DEFAULT_ACCOUNT_MEETING_CAP = 10

_HOST_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


@dataclass(frozen=True)
class Settings:
    #: meeting-api's own base URL on the bots network; the workload calls back here.
    callback_base: str = "http://meeting-api:8080"
    session_timeout_s: int = 900
    check_timeout_s: int = 180
    #: How the workload's host is named on the bots network (runtime.v1 carries no address).
    host_template: str = "vexa-{workload_id}"
    #: Extra hosts the sign-in browser may reach: a company identity provider the platform hands off to.
    signin_extra_hosts: tuple = ()
    #: Who may open a sign-in or check browser: `all`, `admins` or `admin_account`.
    sessions_who: str = "all"
    #: Sign-in plus check browsers open at once across the deployment; 0 is no deployment cap.
    max_browsers: int = 0
    #: Browsers one person may start per hour; 0 is no hourly bound.
    opens_per_hour: int = 0
    #: Saved accounts one person may hold per platform.
    max_accounts_per_owner: int = 3
    #: Saved company accounts per platform: one owner shared by every bot, so a wider cap.
    max_company_accounts: int = 20

    @classmethod
    def from_env(cls, env: Optional[dict] = None) -> "Settings":
        """Read every key above. A number that does not parse or is out of range reads as its default;
        an extra sign-in host that may not widen the browser raises `ValueError` and refuses the boot."""
        env = os.environ if env is None else env

        def number(name: str, default: int, *, least: int = 1) -> int:
            try:
                v = int(str(env.get(name) or "").strip() or default)
            except ValueError:
                return default
            return v if v >= least else default

        return cls(
            callback_base=(env.get(CALLBACK_BASE_ENV) or "http://meeting-api:8080").rstrip("/"),
            session_timeout_s=number(SESSION_TIMEOUT_ENV, 900),
            check_timeout_s=number(CHECK_TIMEOUT_ENV, 180),
            host_template=(env.get(WORKLOAD_HOST_ENV) or "vexa-{workload_id}"),
            signin_extra_hosts=parse_signin_extra_hosts(env.get(SIGNIN_EXTRA_HOSTS_ENV)),
            sessions_who=_sessions_who(env.get(SESSIONS_WHO_ENV)),
            max_browsers=number(MAX_BROWSERS_ENV, 0, least=0),
            opens_per_hour=number(OPENS_PER_HOUR_ENV, 0, least=0),
            max_accounts_per_owner=number(MAX_PER_OWNER_ENV, 3),
            max_company_accounts=number(MAX_COMPANY_ENV, 20),
        )

    def account_cap(self, owner: str) -> int:
        """Saved accounts this owner may hold per platform."""
        return self.max_company_accounts if owner == "company" else self.max_accounts_per_owner

    def host_for(self, workload_id: str) -> str:
        return self.host_template.format(workload_id=workload_id)


def account_meeting_cap(env=None) -> int:
    """`VEXA_BOT_ACCOUNT_MAX_MEETINGS`, held to 1..100. Read on every spawn, so a change needs no restart."""
    raw = ((env if env is not None else os.environ).get(ACCOUNT_MAX_MEETINGS_ENV) or "").strip()
    try:
        v = int(raw) if raw else DEFAULT_ACCOUNT_MEETING_CAP
    except ValueError:
        return DEFAULT_ACCOUNT_MEETING_CAP
    return v if 1 <= v <= 100 else DEFAULT_ACCOUNT_MEETING_CAP


def parse_signin_extra_hosts(raw: Optional[str]) -> tuple:
    """`VEXA_BOT_SIGNIN_EXTRA_HOSTS` as exact host names, or `ValueError` naming the first entry that is
    a wildcard, an IP literal, a single label, `localhost` or a metadata name."""
    entries = []
    for part in (raw or "").split(","):
        entry = part.strip().lower().rstrip(".")
        if not entry:
            continue
        if "*" in entry:
            raise ValueError(f"{SIGNIN_EXTRA_HOSTS_ENV}: {part.strip()!r} is a wildcard; name each sign-in "
                             "host exactly (for example adfs.example.com, login.example.okta.com)")
        name = entry
        if (outbound_url.literal_address(name) is not None or outbound_url.is_blocked_hostname(name)
                or not _HOST_NAME.match(name) or name.rsplit(".", 1)[-1].isdigit()):
            raise ValueError(f"{SIGNIN_EXTRA_HOSTS_ENV}: {part.strip()!r} is not a host name a sign-in "
                             "browser may reach (an IP literal, a single label, localhost or a metadata name)")
        entries.append(entry)
    return tuple(entries)


def _sessions_who(raw: Optional[str]) -> str:
    """Empty is `all`. Any value that is not `all` or `admins` narrows to `admin_account`: an
    unknown word never opens sessions wider."""
    v = (raw or "").strip().lower()
    if v in ("", "all"):
        return "all"
    return "admins" if v == "admins" else "admin_account"
