- **Voice notes, calls and bot accounts are API only.** The dashboard has no screen for them. Their pages
  moved: [Voice notes](/how-to/voice-notes), [Calls](/how-to/calls) and
  [Bot accounts](/how-to/bot-accounts).
- **The agent service and its workspaces are removed.** The routes under `/agent/*` and `/api/*`, chats,
  workspace files and templates, shared workspaces, and the agent worker images are gone, together with
  the settings that served only them. No table or column is dropped: rows an earlier version wrote stay
  in the database. Meetings, transcripts, recordings and the MCP meeting tools are unchanged. Connect
  your own agent through the [MCP server](/vexa-mcp).
- **The transcript signals service is removed.** Its image, settings and routes are gone. The live
  transcript is unchanged. See [Stream a transcript](/how-to/stream-transcript).
