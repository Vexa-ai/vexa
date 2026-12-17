- **Per-user bot caps are now a switch, off by default: self-hosters set `VEXA_BOT_LIMITS=on` to keep
  enforcing them.** After upgrading, admin-api answers no cap and every user can run any number of
  bots at once, until `VEXA_BOT_LIMITS=on` is set on admin-api. With it on, `max_concurrent_bots` is
  enforced as before (HTTP 429 at the cap). The gateway no longer applies a default cap of 3 of its
  own, and meeting-api logs one `bot_cap_precheck` event per bot request with the cap it received.
