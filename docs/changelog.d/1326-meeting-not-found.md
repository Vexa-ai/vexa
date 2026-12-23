- **Google Meet: a link with no meeting behind it ends as `meeting_not_found`.** The bot reads Meet's own
  "Check your meeting code" screen, stops within seconds, and no second bot is sent to the same dead
  link. `completion_reason` gains this one value; a client that maps the values should add it.
