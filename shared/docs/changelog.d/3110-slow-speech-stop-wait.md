- **The last words of a call are kept when the speech service is slow.** A bot whose call ended, or that was
  stopped through the API, gave up 25 s after the stop on what the speech service still owed and reported it
  missing. It now waits while the service answers or has a request on its way, and ends 25 s after the last
  answer; a termination signal still cuts the wait, and what it cuts is reported missing. A bot of a call that
  ended may stay up about as long as the service takes to answer what is owed.
