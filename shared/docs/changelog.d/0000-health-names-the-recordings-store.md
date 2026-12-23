- **`/health` reports the store recordings go to.** With `STORAGE_BACKEND=azure` or `gcs`, meeting-api's
  `object_storage` row was still read from the S3 keys, so a working Azure or Google store showed as
  not configured. The row now follows that store's settings and names it.
