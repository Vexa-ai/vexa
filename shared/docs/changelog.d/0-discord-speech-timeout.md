- **Discord bots wait 90 s for one utterance's transcript, not 600 s.** As the browser bot does. A speech service
  that takes longer loses that utterance: a timeout is not tried again. **Before you upgrade:** if your speech
  endpoint is that slow, set `BOT_STT_TIMEOUT_SEC` on the runtime, between 20 and 300; this also sets the
  browser bots' wait. The runtime refuses to start with a value above 300, so a service slower than 300 s loses
  every utterance.
