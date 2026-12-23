- **Recordings can live in Google Cloud Storage.** Set `STORAGE_BACKEND=gcs` and `GCS_BUCKET`; the
  service account meeting-api runs as is used, so no key is stored (Helm: `storage.backend`,
  `storage.gcs`). See [Configuration](/configuration#recordings-in-google-cloud-storage).
