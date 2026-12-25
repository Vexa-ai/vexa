- **Deferred transcriptions that wait for a slot count against the deferred tier's room.** A deferred
  request is refused at once with 503 and `Retry-After` when the deferred requests already running or
  waiting fill the tier, rather than waiting and then taking the slot kept for live meetings.
