- **A 408 from the speech service is retried.** A speech service that answered 408 Request Timeout lost that
  window of the transcript at once, as if the request were malformed. The bot now retries it like a request that
  timed out, and reports it as a timeout when every attempt fails.
