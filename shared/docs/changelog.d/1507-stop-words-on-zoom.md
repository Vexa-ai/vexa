- **`chat_stop_words` is now accepted on Zoom, as an experiment.** The bot opens Zoom's chat panel, reads the lines people
  write and leaves on a stop word, as on Google Meet. Nothing is transcribed or recorded before it can read the chat, and
  a bot that cannot read it leaves with `reason: chat_not_readable`. It has not been tried in a live Zoom meeting yet.
  The bot image has
  to be updated with the meeting API: an older one refuses such a start instead of joining. Before you go back to
  the older meeting API and bot together, let queued Zoom starts run out or stop them: the older pair sends them without
  reading the chat. See
  [Send a bot](/how-to/send-a-bot#notice-and-stop-words-on-zoom).
