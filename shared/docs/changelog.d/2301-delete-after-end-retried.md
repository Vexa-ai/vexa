- **A meeting deleted while its bot was in it is deleted even when its end does not finish the delete.** The
  delete ran once, when the meeting ended; if that try failed, or a stop ended the meeting with no bot to report
  it, the transcript and recordings stayed. A pass once a minute now tries every such delete again until it is done,
  starting with those that have not failed before, so one that keeps failing does not hold up the others.
