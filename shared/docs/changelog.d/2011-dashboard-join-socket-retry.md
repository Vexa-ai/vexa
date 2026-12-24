- **The join page stops retrying a refused live connection.** When the gateway refuses the key, or a key whose scopes
  read no meeting status, the join page says so and stops; other drops are retried with a growing, randomised wait of
  up to a minute. Before, it retried every 3 seconds for ever, with an error message each time.
