- **The last words of a call are kept when the speech service is slow.** A bot that stopped with no termination
  signal gave up 25 s after the stop on what the speech service still owed and reported it missing. It now waits
  while the service has a request on its way, ending 25 s after the last answer and at most 2 min after the stop.
  Every bot stops listening and leaves first (a call leaves its room, taken as left after 8 s when the room does not confirm it, a voice note reads what is left of its stream, for at most 5 s) and
  only then waits. A termination signal still cuts the wait, and whatever is cut is reported missing. The end is
  stamped with when the bot left the call. Until the bot reports, the meeting is shown as running and holds its place
  among the account's bots at once.
