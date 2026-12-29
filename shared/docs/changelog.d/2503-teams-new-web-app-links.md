- **Teams links on the new web app host work everywhere.** A Teams meeting link on `teams.cloud.microsoft` was
  refused when a bot was requested with a link and no meeting ID, when a meeting was planned from a link, when a
  calendar event carried it, and in the dashboard's join form. All of them now accept it like a
  `teams.microsoft.com` link, and a host that only looks like it is still refused. When a whole invitation is
  pasted into the dashboard, it now sends only the Teams link and its passcode.
