- **Many bot starts of one account at once no longer slow down everyone else's requests.** Each start that waited
  for another start of the same account held a database connection while it waited, so a burst of them could
  take the whole pool for up to 10 seconds. They now wait their turn first, and only one of them on each server
  process holds a connection; the whole wait, both parts together, is still at most 10 seconds before the 503.
