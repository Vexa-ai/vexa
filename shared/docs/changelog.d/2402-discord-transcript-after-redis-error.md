- **A Discord meeting keeps its transcript after one failed write to Redis.** A single error while a segment was
  written ended the bot's transcript loop: nothing more was transcribed for the rest of the call, though the bot stayed
  in it. Only that one segment is lost now, and the transcript goes on.
