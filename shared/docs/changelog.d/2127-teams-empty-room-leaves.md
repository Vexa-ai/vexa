- **Teams bots leave an emptied meeting at the end of the silence window (#2127).** Teams keeps its audio
  stream connected after the last participant leaves, which the bot took for a broken capture: it restarted
  the capture and stayed for a second window. It now also reads the Teams participant list, and leaves at
  the end of the first window when the list shows nobody but the bot. See
  [When the bot leaves on its own](/how-to/send-a-bot#when-the-bot-leaves-on-its-own).
