- **A short fault of the accounts service no longer costs a bot its settings.** At a bot's start the person's own speech
  service, language, bot name and choice about the raw copy are asked for a second time. If that fails too, the bot starts
  with the server's defaults as before, and meeting-api logs `bot_context_unavailable`.
