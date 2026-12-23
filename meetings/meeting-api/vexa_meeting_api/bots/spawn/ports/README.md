# spawn/ports

What a spawn needs from outside, as Protocols: the meeting repository cut into small ports by what
callers ask of it. A caller names the small port it uses; `MeetingRepo` joins them
for callers that hold the whole repository.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: every Protocol |
| `meeting_rows.py` | `MeetingRows`: find, read, write and end one meeting row; the marks a start leaves on it |
| `seats.py` | `Seats`: dedup, seat count and insert as one step; `SEAT_STATUSES` |
| `admission_queue.py` | `AdmissionQueue`: a start over the ceiling waits as a queued row |
| `sessions.py` | `Sessions`: one session per launch, respawn and continued run |
| `status_by_session.py` | `StatusBySession`: the status as the bot's session reads and moves it |
| `sweep_listings.py` | `SweepListings`: the rows each background sweep looks at |
| `service_authority.py` | `AuthorityDecisions`: an operator's decisions and the teardowns they ask for |
| `hot_launches.py` | `HotLaunches`: what launches ran, for the automatic stop of `hot` |
| `signed_in_profile.py` | `SignedInProfile`: which meetings hold a stored signed-in profile |
| `past_meetings.py` | `PastMeetings`: a room's history and a person's transcript languages |
| `meeting_repo.py` | `MeetingRepo`: the ten ports above joined |

`sql/` and `fakes/` hold one class per port under the same file name.
