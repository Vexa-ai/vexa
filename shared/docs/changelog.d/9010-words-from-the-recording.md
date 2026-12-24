- **Words that live recognition missed can be taken from the recording. Off by default.** Where the speech backend refused
  some sound or did not answer, and the meeting has a recording, `TRANSCRIPT_GAP_WORDS_INTERVAL_S` above `0` has just those
  stretches transcribed after the meeting and adds the words. It is charged to nobody. A meeting whose recording was
  transcribed on request is left as it is.
