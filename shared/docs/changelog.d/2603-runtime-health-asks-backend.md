- **The runtime's `/health` reports its backend down when Docker or Kubernetes does not answer.** It
  answered `ok` whenever a backend was configured, even with a dead Docker socket or an unreachable
  API server; now `checks.backend` is `false` and the status `503` until the backend answers again.
  The backend gets 3 s to answer. The chart's readiness probe reads `/health`, so on Kubernetes the
  runtime is taken out of service while the API server does not answer; its liveness and startup probes
  read the new `/live`, which leaves the backend out, so the runtime is not restarted for it.
