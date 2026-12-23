- **Jitsi and Teams bots replace an audio capture that stands still.** The browser could leave the
  capture's audio contexts suspended, from the start or after an audio device failure. The bot then
  logged "capture started" and delivered no audio frame for the rest of the meeting, so nothing was
  transcribed. The bot now checks every two seconds that the capture runs, starts the page's audio
  again when it stopped, and replaces a capture that stands still. Each replacement is logged and
  recorded in the captured signal as `capture-stalled`, with the state of both contexts, and
  `capture-recovered` once audio is back.
