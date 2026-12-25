- **A meeting's end is stamped with when the bot left the call.** The bot used to stamp its end when it reported it,
  after it had waited for the last words from the speech service and for the recording to reach storage, so that
  wait counted as time in the meeting. The end now carries the time the bot's leave settled (when the leave does not
  settle, when its bound ran out; when the page had died, when the end began), never before the admission and never
  after the report. A bot that waits in the call before it leaves is counted for that wait, at most 2 minutes.
