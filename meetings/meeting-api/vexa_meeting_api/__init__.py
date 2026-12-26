"""meeting-api: one process that owns a meeting from the request for a bot until its transcript,
recording and status have reached the people allowed to see them.

The service's door is `create_app`. A folder is imported through its own door,
`vexa_meeting_api.<group>.<folder>`, never from here.
"""
from vexa_meeting_api.app import create_app

__all__ = ["create_app"]
