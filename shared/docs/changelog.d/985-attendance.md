- **Who attended a meeting, through the API (#985).** Where a deployment keeps participants
  (`RETAIN_PARTICIPANTS=true`), `GET /meetings/{meeting_id}` gives, for a finished meeting, the names the bot saw
  and when each was first and last seen. The dashboard does not show them. Zoom and Jitsi now report silent
  people too. See [Meetings API](/api/meetings#who-was-there-and-who-was-shown-speaking).
