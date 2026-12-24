- **An agent that asks for a bot already in the meeting gets that meeting back, and the reason.** On a 409, the
  MCP's `request_meeting_bot` returns the meeting only when a bot is in it or on its way in, and always returns
  meeting-api's own reason, so a refusal such as a stop that wins is not reported as a bot already there.
