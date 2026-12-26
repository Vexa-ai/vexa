- **A recording whose bot stopped without its last chunk is closed once the meeting has ended.** Such a
  recording stayed `in_progress` for good. The first read of its playable file after the meeting ended now
  marks it `completed` with `incomplete: true` and logs `recording_completed`. Its end may be missing, and
  no time is known for that, so such a recording can be `incomplete: true` without `gaps`. If the bot's
  final chunk still arrives, the recording is completed again as a whole one and the mark goes away.
