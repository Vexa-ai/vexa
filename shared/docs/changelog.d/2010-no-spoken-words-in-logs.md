- **Vexa's own log lines hold no spoken words.** A bot's lines on Teams captions, and those on text it filtered out or had already
  sent, gave the first 50 to 80 characters of what was said, or all of it. They give its length now. When a write to the database
  failed, the meetings API logged the lines of the transcript with it, and the dashboard could log part of a question to its
  assistant. Both now name only the fault. Names of speakers and times stay in a bot's log. Logs of earlier versions keep what they
  hold: delete them where your log service keeps them.
