- **Teams bots leave a meeting everybody has left (#1377, #1673).** Teams keeps its audio stream connected
  after the last participant leaves, which the bot took for a broken capture and stayed until the four-hour
  cap. It now also reads the Teams participant list: when that shows nobody but the bot, it leaves at the end
  of the normal silence window. People still on the list hold the meeting as before. See
  [When the bot leaves on its own](/how-to/send-a-bot#when-the-bot-leaves-on-its-own).
