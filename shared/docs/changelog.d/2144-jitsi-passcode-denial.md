- **A Jitsi room that asks for a password the bot was not given ends the bot at once, with the reason.** As with
  Zoom, the bot now ends with `passcode_required` in its reason, counted as the caller's and not as the host's
  refusal, and is not sent again. Give the password and send the bot again.
