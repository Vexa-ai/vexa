- **A stop word in the meeting chat now ends the capture at once.** Before, the bot went on capturing while it left, sent
  the speech it still held to be transcribed, and put the line and its writer in the transcript. Now it drops that
  speech, does not store the last seconds of the recording, and does not publish the line. The meeting still
  completes with `reason: chat_stop:<the word>`. See [Send a bot](/how-to/send-a-bot#let-the-room-know-and-let-it-say-stop).
  The bot's log no longer holds who wrote in the chat and what.
