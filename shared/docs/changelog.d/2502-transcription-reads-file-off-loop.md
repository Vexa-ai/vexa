- **A long file sent to the transcription service no longer holds up the other requests.** The service read an
  uploaded file (a WebM or M4A goes through ffmpeg, which may take minutes on a long recording) on the thread
  that answers every request, so live meetings' audio and `/health` waited until it was done. The file is now
  read on a thread of its own.
