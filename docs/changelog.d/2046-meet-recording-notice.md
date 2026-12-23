- **Google Meet: join notices are answered while the lobby text still shows (#2046).** Meet keeps "Please
  wait until a meeting host brings you into the call" on the page behind its notices, so an admitted
  bot could wait out the lobby in front of an open call. It now looks for the notice first.
- **Google Meet calls that Meet records or transcribes: a setting (#2046).** Meet asks each joiner to
  accept "This video call is being transcribed" or "recorded", and where the meeting requires consent
  that click gives it. Set `VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE=1` (Helm:
  `runtime.googleMeetAcceptRecordingNotice`) to let bots accept it on your behalf. It is off by
  default, also when the same notice mentions Gemini notes or another notetaker: the bot then asks for
  a person if it was in the waiting room first, and, if nobody answers, ends with
  `google_meet_recording_notice` as the reason instead of a lobby timeout. See
  [Configuration](/configuration).
