- **More background error logs of the meeting API leave out meeting content.** The saving of transcripts, the
  clean-up passes for bots that never started, that lost their tracking or that stopped answering, the clean-up
  of leftover workloads, the calendar sync, uploads, the webhook retries and the loop that runs the background
  passes now log the kind of error that occurred instead of the error's text and traceback, which could quote a
  transcript's words.
