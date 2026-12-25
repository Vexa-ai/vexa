- **The transcription service's `400` for a file it cannot read says why.** Its message was filled by ffmpeg's
  version and build lines, cut before the decoder's own error. It now holds only that error.
