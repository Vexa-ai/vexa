- **Google Meet: the bot reads and writes the chat when it is an embedded Google Chat.** A signed-in Workspace
  bot in a meeting with continuous chat gets the chat panel as a Google Chat frame; the bot used to find no
  composer (`no_composer`), read nothing and close the panel it had just opened. It now reads and sends in that
  frame, and the classic chat panel works as before.
