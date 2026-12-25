- **Erase what one person said in a finished meeting.** `POST /meetings/{meeting_id}/speakers/erase` takes a person's
  lines, chat messages and name out of the transcript, and the new webhook event `transcript.speaker_erased` gives systems
  with a copy the ids to delete. The recording is not cut and still has the voice; the answer says what else stays. Such a
  meeting is not transcribed again and takes no more words. See
  [Erase what one person said](/how-to/retention#erase-what-one-person-said).
