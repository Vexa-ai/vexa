- **A short Redis failure no longer costs finished phrases.** The bot keeps every finished phrase that Redis did not
  take and sends it again, also in the last seconds of a meeting. A name corrected meanwhile, or a phrase withdrawn,
  stays as it is.
- **Zoom: a bot stopped by a captcha or a sign-in wall says so at once.** It waited up to 15 minutes for a person,
  though nobody can reach a normal bot's screen.
- **A speech service that refuses `verbose_json` loses no phrase.** Requests already on their way in that form are now
  sent again in the plain one.
- The pauses a bot makes for an overloaded speech service are hot settings: `transcription.sttBreakerThreshold`,
  `sttOverloadPauseBaseMs` and `sttOverloadPauseMaxMs`.
