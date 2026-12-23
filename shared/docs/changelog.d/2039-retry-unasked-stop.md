- **A bot shut down from outside before it was admitted can count as our failure, not the user's stop
  (off by default).** Set `VEXA_RETRY_UNASKED_STOP=true` on meeting-api and a bot that ends `stopped`
  while still joining or waiting, with no stop requested, is recorded `join_failure` with
  `join_evidence.attribution: system_fault`, so a scheduled meeting may get another bot. A stop you ask
  for, and any stop after admission, read as before.
