- **Jitsi and mixed audio: no false speaker cut in the first ten seconds, and no pile-up of speaker-model runs.**
  When the speaker model was slower than the audio, runs piled up, and the start of a call could be cut as if the
  speaker had stopped. One run is now in flight at a time, and only the audio it was given counts as heard.
