"""The one picture of why a bot did not get in.

The only names other folders import.
"""
from vexa_meeting_api.outputs.join_screenshots.deletion import delete_meeting_screenshots
from vexa_meeting_api.outputs.join_screenshots.router import build_router

__all__ = [
    "build_router",
    "delete_meeting_screenshots",
]
