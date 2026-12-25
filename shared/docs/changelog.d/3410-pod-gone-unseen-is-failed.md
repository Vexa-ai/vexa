- **A bot Pod that disappears without an exit is reported as failed, not completed.** When a bot's Pod was removed
  by someone else or lost with its node before the runtime saw it exit, the runtime reported exit code 0 and the
  reason `completed`. It now reports exit code 1 and the reason `failed` for such a workload. A Pod the runtime
  deletes itself to stop a bot still reports exit code 0 when its own exit was not seen. While two runtime
  instances run during a rollout, both may report one bot's end, and the one that did not see the exit reports it
  as `failed`.
