- **A bot stopped by a dialog in front of the waiting room asks for help at once.** When Google Meet
  shows its "Gemini is taking notes" dialog, or a captcha, before the waiting room, the meeting goes
  to `needs_help` right away, with the reason (`consent_required` for the Gemini dialog) kept in its
  status history. Until now that request was refused and the meeting read "joining" until the wait ran
  out. If nobody helps, it fails as a join failure at the `joining` stage, never as "the host did not
  let the bot in". A bot waiting for help whose container dies is recorded as failed, not completed.
- **A bot that reaches the waiting room late reads as waiting, not as needing help.** Google Meet's page
  can take more than 10 seconds to show the waiting room; the bot asks for help meanwhile. Once the
  waiting room shows, the meeting moves to `awaiting_admission`. If a dialog still blocks the bot there,
  it goes back to `needs_help` with its reason.
