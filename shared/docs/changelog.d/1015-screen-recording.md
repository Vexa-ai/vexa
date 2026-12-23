- **Screen recording (#1015, #1130).** With `RECORD_VIDEO=true` every meeting that is recorded also
  gets its picture: the bot's display and the meeting's sound as HLS, uploaded in 15-second parts, so a
  bot that is killed still leaves a playable recording. It is served at
  `GET /recordings/{id}/hls/playlist.m3u8`, deleted with the recording, and off by default; the audio
  recording is unchanged.
