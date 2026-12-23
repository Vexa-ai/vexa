- **A bot stopped by a dialog in front of the waiting room asks for help at once.** When Google Meet
  shows its "Gemini is taking notes" dialog, or a captcha, before the waiting room, the meeting goes
  to `needs_help` right away, with the reason (`consent_required` for the Gemini dialog) kept in its
  status history. Until now that request was refused and the meeting read "joining" until the wait ran
  out. If nobody helps, it fails as a join failure at the `joining` stage, never as "the host did not
  let the bot in". A bot waiting for help whose container dies is recorded as failed, not completed.
