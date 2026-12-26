- **A transcription worker with a load setting of 0 does not start.** `MAX_ACTIVE_REQUESTS`,
  `MAX_CONCURRENT_TRANSCRIPTIONS`, `MAX_QUEUE_SIZE` or `TRANSCRIPTION_TIMEOUT_S` set to `0` gave a worker that
  refused every request while its `/health` answered `200`. Each must now be 1 or more, and the start names the
  setting otherwise.
