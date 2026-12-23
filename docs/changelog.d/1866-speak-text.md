- **A bot can speak in the meeting (#1866).** `POST /bots/{platform}/{native_meeting_id}/speak` with
  `{"text": "…"}` makes a bot started with `"voice_agent_enabled": true` say the line aloud on Google
  Meet, Microsoft Teams, Zoom or Jitsi, and `DELETE …/speak` stops it. The meeting's owner or a workspace
  owner/contributor may call it; 500 characters a request, 6 requests a minute per meeting. Set
  `TTS_SERVICE_URL` (an OpenAI-compatible endpoint), `TTS_API_TOKEN` and `TTS_VOICE` on the deployment.
  See [Meetings API](/api/meetings) and [Configuration](/configuration#bot-speech-tts).
- **Bots no longer mute their own microphone source (#1866).** The bot and Lite launchers muted both
  `tts_sink` and `virtual_mic` at rest; Google Meet shows a muted source as "Microphone problem" in
  place of the mic toggle, so a voice bot could never switch its mic on. Only `tts_sink` is muted now,
  which still keeps the bot silent and its own meeting audio out of the call (#819).
- **Stopping a line also stops its synthesis (#1866).** `DELETE …/speak` killed the playback but left
  the TTS answer open, so a CPU TTS server finished synthesizing the stopped text first and every later
  line waited behind it. The bot now closes the answer on stop.
- **The gateway keeps a 429's `Retry-After`.** The speak and chat per-meeting limits sent it; the
  gateway dropped it on the way out.
- **A speaking bot outlives a broken TTS server (#1866).** A TTS answer that breaks off no longer ends
  the bot, a server silent for 30 seconds ends only that line, and a stopped line can no longer close the
  mic on the one after it.
- **Speech on Kubernetes and over MCP (#1866).** The chart takes `runtime.tts` (server, voice, Secret of
  the credential), and `request_meeting_bot` takes `voice_agent_enabled`.
