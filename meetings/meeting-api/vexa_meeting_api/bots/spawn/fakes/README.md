# spawn/fakes

Stand-ins for everything a spawn needs from outside, so the folder runs with no database:
one class per port in `ports/`, under the same file name, all over one `MeetingTable`.
They hold no product rule of their own; what a row looks like comes from `../hot_launches.py`,
`../stop_timing.py` and the marks in `ports/meeting_rows.py`, the same code the Postgres side uses.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: `InMemoryMeetingRepo`, `MeetingTable` and the ten classes |
| `meeting_rows.py` | `InMemoryMeetingRows`; `MeetingTable`, the state all stand-ins share |
| `seats.py` | `InMemorySeats`; check and insert with no await between them |
| `admission_queue.py` | `InMemoryAdmissionQueue` |
| `sessions.py` | `InMemorySessions` |
| `status_by_session.py` | `InMemoryStatusBySession` |
| `sweep_listings.py` | `InMemorySweepListings` |
| `service_authority.py` | `InMemoryServiceAuthority` |
| `hot_launches.py` | `InMemoryHotLaunches` |
| `signed_in_profile.py` | `InMemorySignedInProfile` |
| `past_meetings.py` | `InMemoryPastMeetings` |
| `meeting_repo.py` | `InMemoryMeetingRepo`: the ten joined; `sessions`, `reopened`, `set_status` for a test |
