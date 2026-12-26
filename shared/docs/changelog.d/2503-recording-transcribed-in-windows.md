- **A recording longer than about two minutes can be transcribed again from the recording.** `POST
  /meetings/{meeting_id}/transcribe` sent the whole recording in one request, which the bundled transcription
  service ends at 120 s, so on a CPU every longer recording failed. The recording is now sent in windows of 30
  seconds, as an uploaded file is, and the words come back in the recording's own time. The whole run still has to
  finish within 630 s: on a CPU worker with the default model that is about ten minutes of sound, and less while the
  worker is busy; a longer recording is answered `unavailable`. A recording that cannot be decoded is answered as
  `no_recording`.
