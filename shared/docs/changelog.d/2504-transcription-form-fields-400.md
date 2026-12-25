- **The transcription service answers `400` for a form field it cannot use.** A `temperature` or
  `max_speech_duration_s` that is not a number, a `min_silence_duration_ms` that is not a whole number, or a `task`
  other than `transcribe` or `translate` was answered `500`, and the bot sent the request again up to three more
  times, taking a slot each time. It is now refused with `400` naming the field, before a slot is taken.
