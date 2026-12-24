- **A silent call that still shows people may keep its bot longer, off by default.** With
  `BOT_PEOPLE_STILL_HERE_WINDOW_MS` set (from 10 minutes to 2 hours; Helm `runtime.peopleStillHereWindowMs`, or
  `capture.peopleStillHereWindowMs` of a hot rollout), a Microsoft Teams or Google Meet bot whose meeting page names somebody besides
  it leaves with `left_alone` only after that much silence, or after the silence window where that is longer. The
  page has to keep counting: a count 30 seconds old holds nothing. Unset or `0`, nothing changes.
  See [Configuration](/configuration).
