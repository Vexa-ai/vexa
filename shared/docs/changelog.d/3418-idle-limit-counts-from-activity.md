- **The runtime's `idleTimeoutSec` no longer stops a busy workload.** Nothing reports a workload's activity to the
  runtime, so the idle limit counted from the start and could stop a workload while it worked. It now counts only
  from a reported activity, so for now it stops no workload. `maxLifetimeSec` is unchanged. See
  [Upgrade to 0.15](/upgrade-to-0-15).
