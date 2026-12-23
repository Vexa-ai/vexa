- **A saved transcription endpoint can be tested before a bot is sent (off by default).** Set
  `VEXA_CHECK_SAVED_STT=true` on meeting-api and `POST /bots` answers `503` with the reason when the
  endpoint in your Settings rejects its token, cannot pay, or is not found, instead of sending a bot that
  hears nothing. An endpoint that cannot be reached never refuses a bot. Each test sends about one second
  of audio to that endpoint, at most once every 15 minutes.
