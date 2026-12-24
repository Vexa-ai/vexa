"""What is checked before the service serves. A malformed setting refuses the boot; a warning is logged and the
boot goes on.

The checks decide nothing themselves: each asks the module that owns the setting.
"""
from __future__ import annotations

import logging

from sqlalchemy import func
from sqlalchemy.future import select

from vexa_identity import allow_list
from vexa_identity import db as app_db
from vexa_identity.bot_limits import limits
from vexa_identity.bot_limits.capture_signal import capture_signal_default, capture_signal_terms
from vexa_identity.deployment_settings.settings import read_platform_setting
from vexa_identity.events import FLOWS_API_URL_ENV, deprecated_flows_url_env_in_use
from vexa_identity.person.calendars import feed_allowance
from vexa_identity.schema.models import User
from vexa_identity.signin import admin_account, admission
from vexa_shared.settings_check import ConfigError

logger = logging.getLogger("admin_api.boot")


# ── read from the environment, before the database ──

def refuse_malformed_settings() -> None:
    """Refuse the boot on a value its owner cannot read, naming the key and the entry: a malformed entry of a
    sign-in list matches nothing and says nothing."""
    problems = admission.boot_problems() + admin_account.boot_problems()
    if problems:
        raise ConfigError("admin-api refuses to boot — malformed sign-in configuration: "
                          + "; ".join(problems))
    problems = limits.boot_problems()
    if problems:
        raise ConfigError("admin-api refuses to boot: " + "; ".join(problems))
    for read in (capture_signal_default, capture_signal_terms, feed_allowance):
        try:
            read()
        except ValueError as e:
            raise ConfigError(f"admin-api refuses to boot: {e}") from None


def warn_of_settings() -> None:
    """Say at boot that sign-in is open to everyone, and that the flows address still has its old name."""
    if admission.open_to_everyone():
        logger.warning("VEXA_SIGNIN_ALLOW contains '*': ANY email address may sign in to this "
                       "instance and get an account. Meant for dev/demo stacks only.")
    old_name = deprecated_flows_url_env_in_use()
    if old_name:
        logger.warning(
            "%s is DEPRECATED — rename it to %s, the name every flows publisher now uses. "
            "Honoured this release, removed next.",
            old_name, FLOWS_API_URL_ENV,
        )


# ── read from the database, after the schema has converged ──

async def warn_of_stored_open_signin() -> None:
    """A `*` in the admin-edited sign-in list — stored before the setting refused it — is ignored
    (`allow_list.effective`): opening the instance to everyone is the operator's opt-in through
    VEXA_SIGNIN_ALLOW. Say so at boot, so the stored value is not mistaken for an open instance or
    left in place unnoticed. Never fails the boot."""
    try:
        async with app_db.session() as db:
            stored = (await read_platform_setting(allow_list.SETTING_KEY, db)).get(
                allow_list.SETTING_FIELD, "")
    except Exception as exc:  # noqa: BLE001 — the admission ignores it either way
        logger.warning("could not read the sign-in setting at boot (%s)", type(exc).__name__)
        return
    if allow_list.stored_wildcard(stored):
        logger.warning("the admin-edited sign-in list (Settings → sign-in) holds '*'; it is IGNORED — "
                       "opening sign-in to everyone is an operator-only opt-in through "
                       "VEXA_SIGNIN_ALLOW. Remove the entry from the setting.")


async def report_admin_account() -> None:
    """Say at boot what the admin account is (signin/admin_account.py): none configured (nobody writes
    `_global`), or a named address that already belongs to an everyday account — which is NOT turned
    into the admin account, so the operator learns it here rather than from a refusal. Never fails
    the boot, and never names more than the addresses the operator already wrote."""
    names, _ = admin_account.designated()
    if not names:
        logger.info("%s is empty: there is no admin account, so nobody writes _global on this "
                    "deployment (everybody reads it).", admin_account.ENV_KEY)
        return
    try:
        async with app_db.session() as db:
            rows = (await db.execute(
                select(User.email, User.data).where(func.lower(User.email).in_(names)))).all()
    except Exception as exc:  # noqa: BLE001 — a warning, never a boot failure
        logger.warning("could not read the admin account's row at boot (%s)", type(exc).__name__)
        return
    conflicts = [str(e).lower() for e, d in rows if not admin_account.is_stamped(d)]
    if conflicts:
        logger.warning(admin_account.conflicts_message(conflicts))
