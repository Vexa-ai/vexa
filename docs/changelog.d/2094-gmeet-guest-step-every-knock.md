- **Google Meet: a bot that knocks again after Google refuses it presses «Continue as guest» again (#2094).**
  When Meet refused a guest bot's knock (HTTP 403) and showed the «Continue as guest» step on the
  retry, the bot waited 2 minutes and failed with «Could not locate name input». Each knock now gets its
  own press, so the retry joins instead (refs #2059, #2092).
