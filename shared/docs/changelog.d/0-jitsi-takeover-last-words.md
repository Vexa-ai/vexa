- **Jitsi: a change of speaker no longer cuts a word in half.** When one person took over from another without a pause, the bot
  cut the sound where Jitsi's speaker signal moved, and the word there could be lost. The sound now stays whole. The finished
  text is split between the two speakers by its word times instead. One or two words at the change, and text from a speech
  service that sends no word times, stay under one name.
- **Jitsi: the first words after a change of speaker go to the right person.** Jitsi reports a new speaker up to a second and
  a half after they began. The bot now finds the pause in which the speaker changed, instead of taking a fixed time.
- **Teams and Jitsi: speech waiting for a retry is sent when the meeting ends.** A request that the speech service had refused
  could still be waiting for its next try when the bot was stopped, for up to a minute on Teams. It is now sent at once. What
  the service still has not transcribed when the bot must stop is recorded as missing from the transcript, on Teams too.
