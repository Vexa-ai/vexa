- **A draft the bot withdrew stays out of the stored transcript.** A withdrawal that came while the draft was being
  written to the database, or whose removal from the live store failed, let the draft come back into the stored
  transcript for good. The flush now deletes such a row, and a withdrawal that fails is taken again.
