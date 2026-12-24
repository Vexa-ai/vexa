- **The voice-note check exits 1 when the note failed.** `voice-note-e2e/client.py`, which
  [Voice notes](/how-to/voice-notes) shows for checking a deployment, exited 0 even with no transcript, waited
  forever when the server neither stopped nor closed the stream, and lost the server's refusal. It now exits 1
  unless audio was acknowledged, the note completed and it has a transcript, waits at most `--wait` seconds for
  each answer, and reports the refusal in `stream_error`.
