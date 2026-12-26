- **A start or end that the events API did not take is logged.** Where `VEXA_FLOWS_API_URL` is set, a meeting's
  start or completion that the events API refused or could not be reached for now writes one
  `events_api_publish_failed` warning; before, it left no trace above debug level. Deployments without an events API
  log nothing new.
