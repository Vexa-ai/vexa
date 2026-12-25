- **On Google Meet one person can ask to be left out while the bot stays** (*experimental*). With `chat_leave_out_words`
  beside `chat_notice` on `POST /bots`, whoever writes one of the words is no longer transcribed. Sound whose speaker is
  in doubt is dropped as well, so the others lose words. Nothing is recorded in such a meeting, and
  that person's live sound (`participant_audio`) ends too. What they said before is erased by itself after the meeting. Off unless you ask for it.
  Before you go back to the older meeting API and bot together, let queued starts with these words run out or stop them:
  the older pair still posts the notice and does not know the words. Going forward, update every Meeting API replica
  before the runtime that starts the bots: an older Meeting API does not hear a newer bot say that a person asked to be
  left out, and what that person said before is then not erased. While the update runs, an older replica may also start a
  queued or restarted bot with the notice and without the words, so send no bot with `chat_leave_out_words` until every
  replica runs this version.
  See [Send a bot](/how-to/send-a-bot#leave-one-person-out-on-google-meet).
