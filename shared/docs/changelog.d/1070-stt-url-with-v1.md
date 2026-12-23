- **`TRANSCRIPTION_SERVICE_URL` may end in `/v1` (#1070).** Some providers document their base URL
  with `/v1` in it. Vexa used to append `/v1/audio/transcriptions` to that and call an address that
  does not exist; now the bot and the boot probe append only the part that is missing. See
  [Configuration](/configuration).
