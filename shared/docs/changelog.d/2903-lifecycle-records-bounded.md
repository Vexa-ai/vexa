- **meeting-api no longer grows with every bot it has seen.** Each replica kept the status record of every bot
  session in memory until it restarted. A session's record is now dropped when the session ends, and past 10,000
  records the least recently used one is dropped; it is made again from the meeting when its bot reports next.
