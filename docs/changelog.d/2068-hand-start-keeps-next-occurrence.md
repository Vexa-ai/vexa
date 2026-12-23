- **A bot sent by hand to a recurring meeting no longer cancels the next one (#2068).** The start took the
  row of the next calendar occurrence, and calendar sync then read that occurrence as done, so no bot
  came to it. The run now carries its own time, and the occurrence is planned again.
