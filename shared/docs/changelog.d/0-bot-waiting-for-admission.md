- **You hear at once that the bot waits to be let in.** A new webhook event, `bot.waiting_for_admission`, is sent
  once when the bot reaches a meeting's waiting room, with the time it got there and the latest it waits; turn it on
  in your webhook's events. The meeting's page says "The bot is at the door. Let it in from the meeting" and how long
  it has waited, until the bot is in or the meeting has ended. See [Webhooks](/webhooks).
