- **The transcription Test button asks for the configured model (#1731).** Settings → Transcription →
  Test always sent `whisper-1`, so a backend that validates model ids (DeepInfra, Groq, vLLM) failed the
  test although bots would have transcribed. The test now names the model configured for that backend, or
  `TRANSCRIPTION_MODEL` for the deployment's own. See [Bring your own STT](/how-to/custom-stt).
