- **The words being transcribed when a Discord bot stops now reach the transcript, before the meeting ends.** An
  utterance whose transcription was under way at the stop was cancelled and lost, or arrived after the meeting was
  reported completed. The stop now waits for it, within the same 25 seconds, and reports the end after it; one that
  is not transcribed by then is dropped, never sent after the end.
