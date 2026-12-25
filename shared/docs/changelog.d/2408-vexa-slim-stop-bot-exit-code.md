- **Python client: `vexa_slim stop-bot` fails when the stop is refused.** It printed the HTTP status and still exited
  0, so a script took the bot as gone while it stayed in the meeting. Any answer other than 2xx now exits 1. On stderr
  it says the bot may still be in the meeting, or, for a 404, that the key has no such meeting.
