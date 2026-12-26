"""Platforms a bot reaches through ONE login of the whole deployment, and who may use it.

A Discord bot joins with the deployment's own bot token and a Nextcloud Talk bot signs in as the
deployment's own user, so whoever may ask for one can bring it into any room that login can enter. The operator therefore names those people, per platform: a comma-separated
list of user ids, or ``*`` for everybody. Unset, the platform is off and is refused like one this
deployment has never heard of.
"""
from __future__ import annotations

import os
from typing import Optional

#: platform → the setting that names its users
SHARED_LOGIN_USERS_ENV = {"discord": "DISCORD_USERS", "nextcloud_talk": "NEXTCLOUD_TALK_USERS"}


def _users(platform: str) -> frozenset[str]:
    raw = os.getenv(SHARED_LOGIN_USERS_ENV[platform]) or ""
    return frozenset(u.strip() for u in raw.split(",") if u.strip())


def platform_is_off(platform: str) -> bool:
    return platform in SHARED_LOGIN_USERS_ENV and not _users(platform)


def may_use(platform: str, user_id: Optional[object]) -> bool:
    if platform not in SHARED_LOGIN_USERS_ENV:
        return True
    users = _users(platform)
    return "*" in users or (user_id is not None and str(user_id) in users)


class SharedLoginRefused(PermissionError):
    """This person may not send a bot through the deployment's own login."""

    def __init__(self, platform: str) -> None:
        super().__init__(f"sending a bot to {platform} is not open to this account on this deployment "
                         f"({SHARED_LOGIN_USERS_ENV[platform]})")
