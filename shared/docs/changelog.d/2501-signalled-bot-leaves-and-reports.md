- **A bot told to stop by its host process leaves the meeting and reports its end.** When the runtime stops a bot
  (a node drained, a deployment stopped), the bot now fits leaving the meeting and sending `completed` into the stop
  grace, also when the stop comes while it is already ending, with any speech it could not transcribe in time listed
  in `transcript_gaps`. When meeting-api itself answers too slowly at that moment, `completed` can still be lost. Before, a slow final transcription pass
  could run past the bot's own force-exit timer: the bot dropped out without leaving, and the meeting lost its end
  report.
