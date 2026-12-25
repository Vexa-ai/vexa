- **The Speak card works on a dashboard served under a sub-path, and a failed stop says so.** Its requests now carry
  the dashboard's base path, and when stopping the bot's speech fails the card shows an error and keeps its Stop
  button; before, the failure was silent.
