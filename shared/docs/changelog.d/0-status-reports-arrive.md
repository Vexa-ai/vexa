- **A running meeting is no longer shown as joining.** A bot's status report that arrives late, or at another copy of
  meeting-api, no longer moves a meeting back from `active`, so a stop lets the bot leave instead of removing it at once.
- **A bot keeps reporting that it is in the meeting until meeting-api hears it.** The bot, on every platform, tries the
  report again, at most 10 s apart, for as long as it is in the meeting, and records meanwhile. Before, it gave up after
  about 7.5 s, and the meeting stayed `joining`.
