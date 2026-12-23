- **A bot can play your own audio in the meeting (#514).** `POST /bots/{platform}/{native_meeting_id}/speak`
  takes `audio_base64`, a WAV or raw mono 16-bit PCM of at most 60 seconds, instead of `text`. It needs
  a bot started with `"voice_agent_enabled": true` and no TTS endpoint, and waits its turn with the
  spoken lines. Not yet heard in a live meeting. See [Meetings API](/api/meetings).
