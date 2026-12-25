- **The last words of a call are kept when the speech service is slow.** A bot that stopped with no termination
  signal (a stop word, the time cap, a stop through the API, or a call that ended) gave up 25 s after the stop on
  what the speech service still owed and reported it missing. In a browser meeting it now leaves at once (other bots
  leave after the wait), and it waits while the service has a request on its way, ending 25 s after the last answer
  and at most 10 min after the stop; a termination signal still cuts the wait, and whatever is cut is reported
  missing. After a stop through the API, meeting-api removes the bot 45-125 s later, so a service slower than that
  still loses those words. The meeting is shown as running, and holds its place among the
  account's bots at once, until the wait ends; its time in the meeting ends when the bot left.
