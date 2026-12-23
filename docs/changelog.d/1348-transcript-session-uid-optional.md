- **`transcript.v1`: `session_uid` is optional on `SessionStart` and `Transcription` (#1348).** The bot
  never sent it there. Messages that carry it stay valid, and `SessionEnd` still requires it.
