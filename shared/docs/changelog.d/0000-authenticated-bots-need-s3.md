- **Helm: authenticated bots need `storage.s3` on every storage backend.** With
  `storage.backend: azure` or `gcs` and `meetingApi.botAuthenticated` on, the chart rendered without
  `storage.s3`, and meeting-api had no keys to save a bot's session with. It now refuses to render and
  names the missing values.
