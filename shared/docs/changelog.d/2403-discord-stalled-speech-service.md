- **A Discord bot whose speech service stalls still ends its meeting as completed.** Each request to the speech service
  waited up to ten minutes for an answer, holding back every speaker's transcript, and at the stop the bot was removed
  before it could report the end. Each request now waits 90 seconds at most, or what `BOT_STT_TIMEOUT_SEC` sets, as in
  the browser bot; a request that is tried again gets that time again. At the stop, the last utterances get 25 seconds
  before the end is reported.
