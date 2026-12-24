- **A bot can now wait until the meeting was told.** With `chat_notice_first: true` beside `chat_notice` on `POST /bots`,
  nothing said or written before the notice is in the meeting's chat is transcribed, recorded or kept. A bot that cannot
  post it leaves, with `reason: chat_notice_not_posted`. Google Meet and Jitsi. Off unless you ask for it. See
  [Send a bot](/how-to/send-a-bot#let-the-room-know-and-let-it-say-stop).
