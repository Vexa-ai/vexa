- **With `chat_notice_first`, who spoke and when also waits for the notice.** On Jitsi, the page's speaker signals (who
  is speaking, and when) were handed to the transcription lane, and to the captured-signal tape where that is switched
  on, before the notice was in the chat. They now pass only once it is; that somebody else is in the meeting is still
  noticed. Nothing changes for a bot started without `chat_notice_first`.
