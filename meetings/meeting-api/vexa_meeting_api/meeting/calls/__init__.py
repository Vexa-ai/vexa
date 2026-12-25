"""A Vexa call: a meeting on the deployment's LiveKit server, or a room of the person's own, with a listener that
transcribes each participant. The listener is hidden on the deployment's server and seen on the person's."""
from vexa_meeting_api.meeting.calls.customer_server import forget, prepare_own_room
from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.end import discard_call, end_call_room
from vexa_meeting_api.meeting.calls.errors import CallsMisconfigured, CallsNotDeployed, OwnServerUnavailable
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig, participant_token
from vexa_meeting_api.meeting.calls.router import build_router
from vexa_meeting_api.meeting.calls.start import prepare_call, record_meeting

__all__ = [
    "Calls",
    "CallsMisconfigured",
    "CallsNotDeployed",
    "LiveKitConfig",
    "OwnServerUnavailable",
    "build_router",
    "discard_call",
    "end_call_room",
    "forget",
    "participant_token",
    "prepare_call",
    "prepare_own_room",
    "record_meeting",
]
