- **A Zoom SDK bot started with no speech-to-text service now fails at once, saying why, and is not sent again.**
  Started without meeting-api and with transcription on, it used to join and transcribe nothing; it now ends with
  `validation_error` and the reason `transcription_not_configured` before it joins.
