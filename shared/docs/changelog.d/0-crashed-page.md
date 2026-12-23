- **A bot whose meeting page crashes ends its meeting at once.** The meeting used to stay `active`, and to count bot
  minutes, until the silence rule or the time cap ended it. It still ends as `completed`, so `meeting.completed` is
  sent and the transcript up to the crash is there; its `reason` now says that the page crashed.
