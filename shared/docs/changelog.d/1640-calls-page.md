- **Calls have a page: start one in the dashboard and send its link.** People join in a browser on a computer or a phone,
  with sound, camera and a shared screen, on your deployment's own LiveKit server. Everyone is told before joining that the
  call is transcribed, and a person can refuse to be. `make calls` starts the stack with it. See [Calls](/how-to/calls).
- **Transcribe a room on a LiveKit server you already run (#1640).** Save its address and key once, then name the room in
  `POST /bots`. The operator turns it on with `CALL_OWN_SERVERS=true`. See [Your own LiveKit server](/how-to/own-livekit).
  If you update services one by one, update the credential broker before the Meeting API: with an older one an account
  cannot be erased. Update the bot image before you turn calls on: an older bot does not know that a person can refuse,
  and writes down what they say.
- **A self-hosted dashboard no longer asks a Vexa address for notices.** Only the hosted dashboard shows notices about the
  hosted service.
