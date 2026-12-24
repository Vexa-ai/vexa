- **A Zoom meeting that asks for a passcode the bot was not given ends the bot at once, with the reason.** The bot was
  sent again and again to a meeting it could not enter; it now ends with `passcode_required` in its reason, counted
  as the caller's and not as the host's refusal, and is not sent again. Give the passcode, or a link with `?pwd=`,
  and send the bot again.
