- **Endpoint checks no longer fail on a bot filter.** The boot check of the transcription endpoint
  and the Test buttons went out as `Python-urllib`, which some providers refuse with a 403 before
  they read the key, so a key that works was reported as rejected. They now go out as
  `vexa-config-preflight/1`.
