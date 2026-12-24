- **A slow billing service no longer costs a bot its meeting.** With a service authority configured, an answer
  that came later than `timeout_ms`, or was lost, could stop the bot once the authority recovered, because the
  stored decision counted as too old. A decision on a minute now counts whenever it arrives, if it was made after
  that minute began. Each minute is still decided once. See [Configuration](/configuration).
