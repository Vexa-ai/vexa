"""The platforms a bot account signs in to, and which meeting platform each one serves."""
from __future__ import annotations

import re

PLATFORMS = ("google", "microsoft", "zoom")
MEETING_PLATFORM_ACCOUNT = {"google_meet": "google", "teams": "microsoft", "zoom": "zoom"}
PLATFORM_LABELS = {"google": "Google", "microsoft": "Microsoft", "zoom": "Zoom"}

#: Account, session and check ids share one shape: 32 lowercase hex characters.
ACCOUNT_ID = re.compile(r"^[a-f0-9]{32}$")
SESSION_ID = ACCOUNT_ID

#: A meeting spawned on an account carries this key in `meeting.data.auth_userdata_path`, so the
#: live meetings on one account can be counted.
USERDATA_KEY_PREFIX = "bot-account:"


def userdata_key(account_id: str) -> str:
    return f"{USERDATA_KEY_PREFIX}{account_id}"


def default_display_name(platform: str) -> str:
    """The name an account gets when the person gave none."""
    return f"{PLATFORM_LABELS[platform]} bot account"
