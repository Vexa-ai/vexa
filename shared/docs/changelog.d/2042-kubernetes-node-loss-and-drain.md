- **Kubernetes: leaving a lost or drained node (#2042, #1104, #1992).** `global.systemPods.nodeLossTolerationSeconds`
  moves the chart's own pods off a lost node sooner than Kubernetes' 300 s; empty by default, and never
  applied to a bot. A component run with one replica no longer blocks `kubectl drain`: its disruption budget
  becomes `maxUnavailable: 1`. `runtime.workloadScheduling.<class>.schedulerName` hands spawned Pods to a
  scheduler you run. See [Kubernetes](/deployment-kubernetes).
