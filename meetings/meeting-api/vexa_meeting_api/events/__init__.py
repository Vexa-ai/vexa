"""What others are told about meetings: webhooks, and facts for an events API.

`from vexa_meeting_api.events import webhooks` is the door to webhooks; the facts are the names below.
"""
from vexa_meeting_api.events.bus import (
    publish_meeting_completed,
    publish_meeting_shared,
    publish_meeting_started,
    share_mail_title,
)

__all__ = [
    "publish_meeting_completed",
    "publish_meeting_shared",
    "publish_meeting_started",
    "share_mail_title",
]
