- **Deleting a recording no longer stalls the owner's live calls.** The delete locked every meeting of the
  owner, which held a running call's recording uploads, and two deletes at once could fail with a 500. It now
  locks only the meeting that holds the recording.
