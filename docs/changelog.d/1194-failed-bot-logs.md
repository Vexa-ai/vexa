- **A failed bot can keep its last console lines.** Set `VEXA_BOT_FAILURE_LOGS=true` on the runtime and
  a bot that fails sends up to 50 KiB of its own log with its last status; the meeting keeps it at
  `data.bot_logs`. Secrets in links and the bot's own credentials (the Redis
  address, tokens, keys and the meeting passcode, also URL-encoded) are masked; an error keeps its name,
  message and stack. Off by default. The lines
  are left out of meeting lists and of what anyone but the meeting's owner reads; the owner's own
  webhook for that failure carries them.
