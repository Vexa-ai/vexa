- **A bot can now write in Zoom's chat, as an experiment.** `chat_notice`, `chat_notice_first` and `POST /bots/zoom/…/chat` are
  accepted on Zoom. A line goes to everyone or is not sent. It has not been tried in a live Zoom meeting yet. Update the bot
  image with the meeting API: an older one takes the notice and does not post it. A line that could not be posted has three
  new reasons: `chat_restricted`, `not_typed` and `stop_word`. See
  [Send a bot](/how-to/send-a-bot#notice-and-stop-words-on-zoom).
- **Only a stop word written after the bot was let in stops it, on every platform.** On Jitsi a stop word written between
  the bot's admission and its first look at the chat now counts; on Google Meet a second line with the same words does too.
  See [which lines count](/how-to/send-a-bot#let-the-room-know-and-let-it-say-stop).
