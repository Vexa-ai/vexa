- **`GET /version` on the gateway (#1136).** It answers the release the deployment runs, without a key, so
  the dashboard shows the backend's own version. Compose and Lite name it from `IMAGE_TAG`, Helm from the chart's
  `appVersion`; a deployment that names none answers `unknown`. See [Status](/api/status).
