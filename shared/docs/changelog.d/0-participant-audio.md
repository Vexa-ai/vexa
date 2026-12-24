- **Each participant's live audio, sent to your server.** Ask for it per meeting with `participant_audio: true` on `POST /bots`: a
  bot in Google Meet opens a WebSocket to the address you saved and sends one stream per participant. The names are
  inferred. Zoom is refused, because a participant there cannot refuse through the bot yet, and Microsoft Teams because it has
  only a mixed sound. Off by default.
  No sound goes out before the notice stands in the meeting's chat, or while the bot cannot read the chat; no field changes that.
  A request without `chat_stop_words` or `chat_notice` is refused with `422`, because then nobody could refuse, or know. See
  [Receive each participant's live audio](/how-to/participant-audio).
  Self-hosted: it is switched off until you set `VEXA_PARTICIPANT_AUDIO=true` (Helm: `meetingApi.participantAudio`). Switch it
  on after every service and the bot image are updated, and off before you go back: an older bot refuses a launch that asks
  for this.
