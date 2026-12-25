- **Discord bots wait 90 s for one utterance's transcript, not 600 s.** As the browser bot does. A speech service
  that takes longer loses that utterance: a timeout is not tried again. **Before you upgrade:** if your speech
  endpoint is that slow, set `BOT_STT_TIMEOUT_SEC` on the runtime (at least 20); this also sets the browser
  bots' wait.
