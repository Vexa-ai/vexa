- **A bot that cannot start says so in one fixed sentence with a reference.** `POST /bots` (502), the meeting's
  `failure_reason` and `auto_join_error`, webhooks and the sign-in browser's error name the cause when it is known (for
  example, the bot image is missing). Send the reference to support if it repeats.
- **`passcode` is at most 128 characters.** A longer one, sent or read off the link, is a `422`.
- **`POST /bots` answers a 503 with a fixed sentence when the server is not set up for the request**: transcription is not
  set up or not working, signed-in bots or calls are not set up. A `CALL_*` setting that is no usable number is such a 503
  now, not a 422. The operator's log says which setting, or the `kind` and `status` of the transcription backend's answer.
- **A free text under a meeting's `data` (reasons, details, logs) is shown up to 2048 characters.** One meeting, and one list of
  meetings, shows a bounded amount of such text; what is left out reads `***`.
