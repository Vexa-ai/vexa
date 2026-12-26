- **The transcription service hears a WAV, MP3, FLAC or OGG file at any sample rate.** Such a file that was not at
  16 kHz went to the model at its own rate, so a 48 kHz recording came back as wrong or empty text. Vexa's own bots
  send 16 kHz and are not affected; self-hosted deployments and OpenAI-style callers that send other rates are. The
  file is now converted to 16 kHz first.
