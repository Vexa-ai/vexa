# bot-hot.v1/golden

Example payloads, one per shape of [`bot-hot.v1`](../README.md); `gate:schema` validates each against the
shape its file name starts with. The bot and meeting-api tests read the same files.

- `Launch.full` / `Launch.empty` — what a bot is sent: everything at once, and nothing but the marker.
- `Report.fallback` — what a bot answers when one bundle did not check out and it ran its own code.
- `Rollout.canary` — a rollout with a test-room variant; `SignedRollout.example` — the envelope it is stored in.
