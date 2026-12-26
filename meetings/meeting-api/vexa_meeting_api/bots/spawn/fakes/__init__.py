"""Stand-ins for everything a spawn needs from outside, so this folder runs with no database."""
from vexa_meeting_api.bots.spawn.fakes.admission_queue import InMemoryAdmissionQueue
from vexa_meeting_api.bots.spawn.fakes.hot_launches import InMemoryHotLaunches
from vexa_meeting_api.bots.spawn.fakes.meeting_repo import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import InMemoryMeetingRows, MeetingTable
from vexa_meeting_api.bots.spawn.fakes.past_meetings import InMemoryPastMeetings
from vexa_meeting_api.bots.spawn.fakes.seats import InMemorySeats
from vexa_meeting_api.bots.spawn.fakes.service_authority import InMemoryServiceAuthority
from vexa_meeting_api.bots.spawn.fakes.sessions import InMemorySessions
from vexa_meeting_api.bots.spawn.fakes.signed_in_profile import InMemorySignedInProfile
from vexa_meeting_api.bots.spawn.fakes.status_by_session import InMemoryStatusBySession
from vexa_meeting_api.bots.spawn.fakes.sweep_listings import InMemorySweepListings
from vexa_meeting_api.bots.workloads.fakes import FakeRuntimeClient

__all__ = [
    "FakeRuntimeClient",
    "InMemoryMeetingRepo",
    "InMemoryMeetingRows",
    "InMemorySeats",
    "InMemoryAdmissionQueue",
    "InMemorySessions",
    "InMemoryStatusBySession",
    "InMemorySweepListings",
    "InMemoryServiceAuthority",
    "InMemoryHotLaunches",
    "InMemorySignedInProfile",
    "InMemoryPastMeetings",
    "MeetingTable",
]
