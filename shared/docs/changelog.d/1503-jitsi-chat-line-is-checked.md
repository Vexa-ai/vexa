- **Jitsi: a chat line counts as posted only when it shows in the chat.** The bot now waits for it, up to 8 seconds, and the
  line's status then says `failed` with `not_landed`. Before, a line handed to Jitsi was called `posted` at once. Where the
  bot cannot read the chat, a line handed over still counts as posted.
