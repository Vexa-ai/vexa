- **A bot can now read and write the chat of a Microsoft Teams meeting, as an experiment.** `chat_notice`, `chat_notice_first`,
  `chat_stop_words` and `POST /bots/teams/…/chat` are accepted on Teams. With stop words, nothing is transcribed or recorded
  before the bot can read the chat, and a bot that cannot read it leaves with `reason: chat_not_readable`. A text goes out as
  one line. It has not been tried in a live Teams meeting yet. Update the bot image with the meeting API: an older one refuses a
  start with stop words, and takes a notice without posting it. Before you go back to the older meeting API and bot together, let queued Teams
  starts run out or stop them: the older pair sends them without reading the chat. See
  [Send a bot](/how-to/send-a-bot#notice-and-stop-words-on-teams).
