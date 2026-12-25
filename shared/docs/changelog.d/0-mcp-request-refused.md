- **The MCP tool `request_meeting_bot` answers `refused` when meeting-api refuses the bot.** Before, every 409
  answered `already_exists`, even when no bot was there. `already_exists` now comes with the meeting whose bot
  runs or waits in the queue; `refused` carries meeting-api's reason. See the MCP README.
