- **A meeting's webhook delivery rows state only what was recorded.** A row shows a response time only where one was
  measured, and a send that got no HTTP answer shows its recorded outcome (such as blocked or queued) instead of a red
  "timeout". Before, every row said it took 30s.
