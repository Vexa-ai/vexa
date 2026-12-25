- **Sending a bot again while the earlier one is still leaving says when to retry.** While a stopped bot was
  still leaving, a new `POST /bots` for the same meeting was answered a bare 409 "An active meeting already
  exists". It is now a 409 that says the earlier bot is still leaving, with `Retry-After: 10`, also when the
  account is at its bot limit and the start would wait in the queue; once that bot has left, the same request
  starts a bot.
