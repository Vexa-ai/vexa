"""An authenticated bot's browser session, read at launch and written back at teardown.

The only names other folders import.
"""
from __future__ import annotations

from vexa_meeting_api.bots.session_profile.bot_credential import bearer_token
from vexa_meeting_api.bots.session_profile.errors import AccountRefused, InvalidSessionProfile
from vexa_meeting_api.bots.session_profile.profile import MAX_BODY_BYTES
from vexa_meeting_api.bots.session_profile.router import build_router
from vexa_meeting_api.bots.session_profile.upload_body import files_body, parse_profile_upload, read_capped

__all__ = [
    "MAX_BODY_BYTES",
    "AccountRefused",
    "InvalidSessionProfile",
    "bearer_token",
    "build_router",
    "files_body",
    "parse_profile_upload",
    "read_capped",
]
