- **A Redis that comes back without its data no longer locks out the bots in a call.** Each bot's
  own Redis user was defined again only from an index kept in Redis itself; now the bots of every
  meeting that is still running get their users back from the meetings table, with the same
  password, so their transcript and commands go on.
