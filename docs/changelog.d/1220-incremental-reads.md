- **Poll only what changed (#1220, #1164).** `GET /transcripts/…?since=<instant>` returns only the segments
  that changed, with `next_since` for the next poll and the ids of withdrawn drafts;
  `GET /meetings?updated_after=<instant>` returns only meetings that changed later. Without them both answer
  as before. See [Poll only what changed](/api/meetings#poll-only-what-changed).
- **How your meetings ended (#1294, #1677).** `GET /meetings/completion-summary` counts meetings by status and
  completion reason, and every list row has `has_capture`: whether the meeting left a recording or a
  transcript.
