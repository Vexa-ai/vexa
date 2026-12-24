- **A language change that reached the bots is answered 202 when storing it fails.** After the bots took the new
  language, a database error answered 500, kept the old language on the meeting and left the next bot's meeting
  unwritten. Each bot's meeting is now written on its own; one that fails is logged as `bot_language_store_failed`.
