- **A speech service whose model list refuses the key no longer stops bots that would transcribe.**
  With the transcription check set to read the model list, a list answered with 401, 403, 402 or 404
  was taken as a wrong key or path, and bot starts were refused although audio was transcribed. Such
  an answer is now checked once with audio: a key that transcribes refuses nothing, and audio at the
  declared interval stands in for the list from then on; a key that is revoked or cannot pay still
  refuses starts.
