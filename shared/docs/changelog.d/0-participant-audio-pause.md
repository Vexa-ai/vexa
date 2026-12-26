- **Live audio per participant: when somebody joins, the sound pauses until they were told too.** The bot stops sending as soon as Google Meet shows
  that somebody joined, posts your notice again and goes on when it stands in the chat. Your server gets `sound_state` when the pause
  begins and when it ends, with the reason and the time. People who join together get one notice. Do not switch live audio on with 0.15.2 or
  0.15.3: there people who join later are not told. See [Receive each participant's live audio](/how-to/participant-audio#pauses).
- **Chat lines of a bot go out one after another.** Two lines sent at once no longer meet in the chat field. A line that takes longer than 45
  seconds counts as failed (`page_error`), and the next one goes.
