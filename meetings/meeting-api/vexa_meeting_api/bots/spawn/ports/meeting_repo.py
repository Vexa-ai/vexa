"""MeetingRepo: every small port of this folder joined, for callers that hold the whole repository."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from vexa_meeting_api.bots.spawn.ports.admission_queue import AdmissionQueue
from vexa_meeting_api.bots.spawn.ports.hot_launches import HotLaunches
from vexa_meeting_api.bots.spawn.ports.meeting_rows import MeetingRows
from vexa_meeting_api.bots.spawn.ports.past_meetings import PastMeetings
from vexa_meeting_api.bots.spawn.ports.seats import Seats
from vexa_meeting_api.bots.spawn.ports.service_authority import AuthorityDecisions
from vexa_meeting_api.bots.spawn.ports.sessions import Sessions
from vexa_meeting_api.bots.spawn.ports.signed_in_profile import SignedInProfile
from vexa_meeting_api.bots.spawn.ports.status_by_session import StatusBySession
from vexa_meeting_api.bots.spawn.ports.sweep_listings import SweepListings


@runtime_checkable
class MeetingRepo(
    MeetingRows,
    Seats,
    AdmissionQueue,
    Sessions,
    StatusBySession,
    SweepListings,
    AuthorityDecisions,
    HotLaunches,
    SignedInProfile,
    PastMeetings,
    Protocol,
):
    """The whole repository. A new caller names the small port it needs, not this one."""
