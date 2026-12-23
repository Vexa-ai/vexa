- **A recording goes on after the browser's audio fails, and says so when part of it is missing.** An
  audio device or renderer error stopped the recorder without a word, and the saved recording ended
  there. The bot now starts the page's audio and the recorder again and goes on in the same recording,
  with silence for the time in between, so transcript times still match. Whatever is missing (a
  restart, a chunk that could not be uploaded, a recorder that stayed dead to the end) is on the
  recording as `incomplete: true` with `gaps` (`start_ms`, `end_ms`, `reason`).
