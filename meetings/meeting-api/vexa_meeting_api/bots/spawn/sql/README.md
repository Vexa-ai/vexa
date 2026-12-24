# spawn/sql

The Postgres side of the meeting repository: one class per port in `ports/`, under the same file
name, each over a SQLAlchemy async session factory. `SqlAlchemyMeetingRepo` joins them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: `SqlAlchemyMeetingRepo` and the ten classes |
| `meeting_rows.py` | `SqlMeetingRows`; `_row_to_dict`, the one shape every answer here has |
| `seats.py` | `SqlSeats`; the per-account advisory lock and the seat count every start goes through |
| `admission_queue.py` | `SqlAdmissionQueue`; takes the same account lock as a start |
| `sessions.py` | `SqlSessions` |
| `status_by_session.py` | `SqlStatusBySession` |
| `sweep_listings.py` | `SqlSweepListings`; windows come from `../stop_timing.py` |
| `service_authority.py` | `SqlServiceAuthority` |
| `hot_launches.py` | `SqlHotLaunches`; narrows rows, the answer is `../hot_launches.py` |
| `signed_in_profile.py` | `SqlSignedInProfile` |
| `past_meetings.py` | `SqlPastMeetings` |
| `meeting_repo.py` | `SqlAlchemyMeetingRepo`: the ten joined over one session factory |

The runtime has no file here: its production side is `../../workloads/http.py`.
