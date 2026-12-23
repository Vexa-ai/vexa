- **Self-hosted Zoom bots on your own Meeting SDK: experimental (#1772, #2112).** An operator can now
  build a private bot image from the stock one, with the SDK they downloaded from Zoom, and its bots
  join Zoom through it with the usual statuses, stored transcript and stop. It is off unless you set it
  up, runs on the Docker runtime only, and is proven against a stand-in for the SDK, not yet in a live
  meeting. The new runtime setting `RUNTIME_BOT_SECRET_FILE` mounts one operator file, read-only, into
  meeting bots. Vexa still ships no part of the SDK, and Zoom's terms, which restrict bots and
  notetakers, are yours to meet. See the [Native SDK guide](/deployment-zoom-sdk).
