- **A Jitsi bot given the wrong room password ends at once, with the reason.** It waited out the whole waiting-room
  time and was then sent again; it now ends a few seconds after the room refuses the password, with
  `password_wrong` in its reason, counted as the caller's and not as the host's refusal, and is not sent again. Give
  the right password and send the bot again.
