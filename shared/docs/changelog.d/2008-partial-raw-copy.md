- **A raw copy that reached its size limit says that it is partial.** Its `observations` part ends with `tape-capped` and the time
  after which no sound, captions or speaker events were copied. The speech service's answers, the transcript and the bot's
  log in the same copy go on to the end of the meeting. The limit is `VEXA_CAPTURE_SIGNAL_MAX_BYTES`, as before. See
  [Captured-signal tapes](/configuration#captured-signal-tapes).
- **The service's log names the administrator who marked a raw copy or took the mark off**, and the clean-up looks for a new
  mark once more before it deletes a copy. In a meeting continued with another bot the service no longer marks a copy
  `words_missing` by itself.
