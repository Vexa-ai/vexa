- **Raw copies of meetings can have an age, and depend on a notice.** `SIGNAL_TAPE_MAX_AGE_DAYS` deletes a raw copy that many
  days after it was stored, and `SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS` one marked to be kept. While `VEXA_CAPTURE_SIGNAL_NOTICE`
  holds a sentence, a bot keeps a copy only of a recorded meeting whose notice is posted before anything is heard, and adds
  the sentence to it. All three are off until you set them. Changed for everyone: no raw copy is kept of a meeting that the bot
  left because somebody wrote a stop word, or because it could not post its notice or read the chat it had to read. See
  [Captured-signal tapes](/configuration#captured-signal-tapes).
