- **Yandex Telemost meetings: send a bot to a `telemost.yandex.ru/j/<id>` link (#1735).** A new
  `telemost` platform, reached only by sending it a Telemost link (or having one on a calendar event).
  The bot joins as a guest through the web client, transcribes the call and names speakers from the
  call's own signalling and its speaking tiles. Links are recognised by the API, MCP
  `parse_meeting_link`, the Terminal and forwarded invites. See [Meetings API](/api/meetings).
- **Calendar import: a Telemost link names the room, not the auto-attached Meet (#1735).** Google
  Calendar stamps a Meet conference on every event it creates, so a daily held in Telemost would
  import as a Google Meet meeting. A Telemost link in LOCATION, URL or DESCRIPTION wins; every other
  event is read as before. See [Calendar sync](/how-to/calendar-sync).
