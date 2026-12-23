# src — runtime kernel implementation

[`runtime_kernel/`](runtime_kernel/) — the Python kernel that implements `contracts/runtime.v1` and
`contracts/schedule.v1`: runs workloads through their lifecycle, emits `RuntimeEvent`s, enforces limits
and fires scheduled jobs. The backend that runs a workload — process, Docker or Kubernetes — sits behind
one port.
