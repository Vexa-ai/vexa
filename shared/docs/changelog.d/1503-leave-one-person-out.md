- **On Google Meet one person can ask to be left out while the bot stays** (*experimental*). With `chat_leave_out_words`
  beside `chat_notice` on `POST /bots`, whoever writes one of the words is no longer transcribed. Sound whose speaker is
  in doubt is dropped as well, so the others lose words. Nothing is recorded in such a meeting, and
  that person's live sound (`participant_audio`) ends too. What they said before is erased by itself after the meeting. Off unless you ask for it.
  Before you go back to the older meeting API and bot together, let queued starts with these words run out or stop them:
  the older pair still posts the notice and does not know the words.
  See [Send a bot](/how-to/send-a-bot#leave-one-person-out-on-google-meet).
