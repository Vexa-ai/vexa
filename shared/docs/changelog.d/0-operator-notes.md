- **Bot sizes under Docker are named as not enforced.** `RUNTIME_BOT_CPU`, `RUNTIME_BOT_MEMORY_MB` and their per-platform forms
  limit bots on Kubernetes only. On Compose and Lite the runtime now lists the ones you set in its log at start; bots run as before.
- **The nginx examples keep a port in the address.** Behind a proxy on a port other than 443 the dashboard and the API now see the
  host and port that the browser used (`$http_host`). See [Deployment](/deployment).
- **The brain's edge image** is compiled with `klauspost/compress` 1.20.2.
- **The installer of the brain's packages** says that an install needs the operator's token when the brain refuses the caller.
