- **A bot killed for memory says so (#2038).** On Kubernetes a workload whose container was killed over its
  memory limit now ends with `stopReason: oom`, a value `runtime.v1` already had, instead of `failed`.
