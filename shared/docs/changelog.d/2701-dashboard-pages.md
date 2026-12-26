- **The live text of a meeting comes back whole after the connection drops.** The meeting page kept
  trying to reconnect for only about three and a half minutes, and after a reconnect the lines said
  meanwhile were missing until the meeting ended. It now keeps trying while the page is open, stops
  only when the key is refused, and loads the text again once it follows the meeting again, keeping
  what arrives meanwhile.
- **Searching a meeting's text for `?` or a bracket no longer breaks the page.** The search words are
  taken as written; a dot no longer matches any letter.
- **The audio player stops after three failed loads and says "Could not load the audio."** A broken
  or expired recording link was asked for every 1.5 seconds for as long as the page stayed open.
- **The operator's page of a user lists that user's keys and can revoke them.** It showed none, and a
  revoke came back as a failure though admin-api had done it. Keys of signed-in browsers are left out,
  no key's value is shown, and the user's page stays up when the keys cannot be listed.
- **The calendar page's upcoming meetings follow its buttons.** After a calendar was disconnected,
  its auto-join switched, a Sync now or a bot name saved, the list stayed as first loaded. A bot name
  saved while the sync fails now shows only the warning, not a success after it. A name typed and not
  saved stays in its field; the others show the stored name.
- **A meeting pasted before sign-in gets the deployment's bot name** (`DEFAULT_BOT_NAME`, or "Vexa"),
  as from the join form, in place of "Vexa - Open Source Bot".
- **The MCP page names places VS Code and Claude Code read**: VS Code's user configuration (MCP: Open
  User Configuration), with its servers under `servers`, which the downloaded VS Code file now uses,
  and Claude Code's user scope. It says the configuration holds the key and belongs in no project
  folder that is committed. Its icons show under a base path.
- **Report a Bug says whether the dashboard is hosted or self-hosted**, and names neither before the
  dashboard knows which it is.
