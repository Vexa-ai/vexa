- **Zoom: a spoken line is called done only when the microphone was seen on.** The bot never looked at Zoom's own
  microphone button, so its log said `done` even when Zoom had it off. It now reads the button before and after each line,
  switches it on when it is off, and plays nothing if it stays off. When the button cannot be read, the line plays and the
  log says `played` with what was read.
