- **The last words of a call are kept when the speech service is slow.** A bot that stopped with no termination
  signal gave up 25 s after the stop on what the speech service still owed and reported it missing. It now waits
  while the service has a request on its way, ending 25 s after the last answer and at most 2 min after the stop. A
  bot in a browser meeting leaves first and then waits. Other bots (calls, voice notes, meeting backends) wait in the
  call only for an end nobody asked for (an empty room, the time cap); when a person ends it (a stop through the API,
  the stop word or a participant's no in the chat, the host's removal) they stop listening and leave at once, and
  words still owed are lost. A termination signal still cuts the wait, and whatever is cut is reported missing. The
  end is stamped with when the bot left the call: a bot that left first is not counted for the wait; one that waits
  in the call is counted for it, at most 2 minutes. Until the bot reports, the meeting is shown as running, holds its
  place among the account's bots at once, and the per-minute questions to a billing service go on; the final sum
  runs to the stamp.
