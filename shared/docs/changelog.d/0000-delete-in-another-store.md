- **Deleting a recording that is in another store is refused.** After `STORAGE_BACKEND` was changed, a
  delete was sent to the new store, which does not hold the recording, and answered `deleted` while the
  objects stayed in the old one. It now answers `503`, names both stores and changes nothing: the
  recording, or the meeting that has it, stays as it was. [Configuration](/configuration#recordings-in-azure-blob-storage)
  says how to delete such a recording.
