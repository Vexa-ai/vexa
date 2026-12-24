- **A backlog of transcript segments no longer takes the whole Meeting API down.** When the shared segment
  queue fell behind (`PIPELINE_LAG_ALARM`, `PIPELINE_PENDING_ALARM`), every replica answered 503 on
  `/health` and `/ready` at once, left the Service and was restarted. Both numbers are now reported in
  `/health` under `pipeline.over_alarm` and fail neither probe; a replica's own stalled loop still does. A figure passing its alarm is
  logged once as a warning (`pipeline_over_alarm`), and once more when it is back under (`pipeline_alarm_cleared`).
  See [Deployment on Kubernetes](/deployment-kubernetes).
