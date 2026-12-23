# session — a bot account's signed-in browser profile

A bot can join as a signed-in account. That account is a browser profile, and the profile is a credential.
This folder is how it is made (a person signs in once), checked, fetched before a meeting and handed back
after it. The bot never reads or writes the profile store itself: every profile moves through meeting-api,
over a URL meeting-api names, with a token the bot already holds.

| File | Why it exists |
|---|---|
| `browser-session-config.ts` | What that session is asked to do, parsed and checked. |
| `browser-session.ts` | The session in which a person signs an account in, or in which a saved one is checked. |
| `restore.ts` | Fetches the profile before the browser starts, and checks it before use. |
| `writeback.ts` | Hands the changed profile back after the meeting. |
| `sign-in-evidence.ts` | Whether this bot got past sign-in: only then may its profile replace the saved one. |
