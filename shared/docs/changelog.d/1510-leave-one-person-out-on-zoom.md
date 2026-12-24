- **On Zoom one person can ask to be left out too, where the server switches it on** (*experimental, not measured in live
  meetings yet*). `chat_leave_out_words` on `POST /bots` is a `422` on Zoom until `VEXA_ZOOM_LEAVE_OUT` is `true` (Helm:
  `meetingApi.zoomLeaveOut`). The others are transcribed only once the bot is sure which sound is theirs, so they lose
  words. Several people at one room device or on one phone line cannot be told apart. Update the bot image before you switch it on.
  Before you go back to the older meeting API and bot together, let queued starts with these words run out or stop them:
  the older bot cannot write in the Zoom chat, does not know the words, and leaves such a meeting.
  See [Send a bot](/how-to/send-a-bot#leave-one-person-out-on-zoom).
