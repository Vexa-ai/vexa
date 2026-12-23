- **What a transcription backend must answer is written down.** If you point Vexa at your own
  OpenAI-compatible speech-to-text service, the contract `core/meetings/contracts/transcription.v1`
  lists every request field a meeting bot sends, every answer field it reads and what it does on each
  error, with examples. Nothing changes in what bots send or accept. See
  [Use a custom STT endpoint](/how-to/custom-stt).
