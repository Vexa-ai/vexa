- **A Discord bot told to leave now leaves even after its Redis connection dropped.** One lost connection, or one
  command that was not UTF-8, ended the bot's command listener for good: a leave or a language change sent after it
  was not heard, and the bot went on listening to the call until the meeting's stop sweep removed it. The listener now
  listens again after a short pause.
