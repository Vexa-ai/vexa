- **What a transcription backend must answer is written down.** If you point Vexa at your own
  OpenAI-compatible speech-to-text service, the
  [`transcription.v1`](https://github.com/Vexa-ai/vexa/tree/main/core/meetings/contracts/transcription.v1)
  contract lists every request field a meeting bot sends and every answer field it reads, with
  examples. Nothing changes in what bots send or accept.
