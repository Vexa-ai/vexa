- **An agent can send a bot to a link of the new Teams web app.** The MCP's `parse_meeting_link` and
  `request_meeting_bot` refused `teams.cloud.microsoft` links, a host meeting-api accepts as a Teams host and the
  bot and the extension treat as Teams; they now parse them as Teams and pass the host on.
