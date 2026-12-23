- **Meetings remember who was there and who was shown speaking (#861, #2129).** On a deployment that sets
  `RETAIN_PARTICIPANTS=true` (off by default), when a bot leaves the meeting
  keeps the participants it saw (silent ones too on Google Meet and Teams) and when the platform
  highlighted each of them. `GET /meetings/{id}` returns this as `retained_context`, and
  `GET /meetings/{platform}/{native_meeting_id}/participants` gains the source `observed`. Names belong
  to a connection, not to a voice. Deleting a meeting's artifacts deletes it. See
  [Meetings API](/api/meetings#who-was-there-and-who-was-shown-speaking).
