"""A Vexa call: a meeting on the deployment's own LiveKit server, with a hidden listener that
transcribes each participant."""
from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.end import discard_call, end_call_room
from vexa_meeting_api.meeting.calls.errors import CallsMisconfigured, CallsNotDeployed
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig, participant_token
from vexa_meeting_api.meeting.calls.start import prepare_call, record_meeting

__all__ = [
    "Calls",
    "CallsMisconfigured",
    "CallsNotDeployed",
    "LiveKitConfig",
    "discard_call",
    "end_call_room",
    "participant_token",
    "prepare_call",
    "record_meeting",
]
