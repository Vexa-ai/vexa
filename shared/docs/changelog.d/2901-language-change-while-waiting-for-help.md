- **Changing the language of a bot that waits for help reaches the bot.** `PUT /bots/{platform}/{native_meeting_id}/config`
  answered 404 "No active bot" for a bot in `needs_help`, although the bot was running. It now sends the change to
  the bot as for any other running status; a bot in `stopping` is still not told.
