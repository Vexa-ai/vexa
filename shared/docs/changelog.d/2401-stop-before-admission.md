- **A bot stopped while it waits to be let in no longer stays in the meeting when the host admits it right after.**
  A stop heard between admission and the bot's `active` report was dropped, and the meeting sweep left an
  `active` meeting with a recorded stop running. The bot now reports `active`, starts no capture and leaves as
  soon as it is let in. A bot that does not leave is removed at the sweep's next pass once the stop window has
  passed since its admission; the meeting ends with the reason `stopped`.
