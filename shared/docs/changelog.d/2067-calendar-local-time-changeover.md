- **A calendar call that ended, or that you switched off, is not planned again.** A call cancelled for next week no longer
  hides the one that ended today, a finished call no longer takes over another meeting planned on the same link, and a bot that
  failed to join does not bring back a call whose bot you had switched off. For an install that planned repeating events by
  stepping them in UTC, `VEXA_CALENDAR_LOCAL_TIME_FROM` and `VEXA_CALENDAR_LOCAL_TIME_UNTIL` say from when (and until when) calls
  are planned in the event's own time zone, so no call gets a second bot while it moves over. Unset, a series always
  keeps its own time zone. See [Configuration](/configuration#auto-join--calendar-sync).
