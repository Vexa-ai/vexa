- **Jitsi: a chat line sent twice is kept twice, and the bot's own lines are not read back.** When the bot reads the
  chat from the page, it took a line with the same sender and words as an earlier one for a redraw of it and dropped
  it, and it read back lines the panel marks as its own.
- **Browser extension, Teams and Zoom: a chat line sent twice is kept twice.** The extension's chat readers dropped
  a line with the same sender and words as an earlier one. On Teams an edited message is read again.
- **Teams captions in non-Latin scripts become one caption per entry.** Captions in Cyrillic and other scripts were
  emitted once for every refinement Teams made to the same entry.
- **The bot's own Teams tile is not reported as speaking.** The periodic reassert of who is speaking left out the
  self check that the start of a turn already made.
