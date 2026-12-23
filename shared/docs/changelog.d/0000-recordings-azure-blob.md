- **Recordings can live in Azure Blob Storage.** Set `STORAGE_BACKEND=azure` with a container and
  either a connection string or the account URL and a workload identity (Helm: `storage.backend`,
  `storage.azure`). The S3-compatible store stays the default, and photos, chat files and saved bot
  sessions stay in it. See [Configuration](/configuration#recordings-in-azure-blob-storage).
