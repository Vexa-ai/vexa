- **Two requests to transcribe one meeting at once are worked once.** Two requests to transcribe one meeting that
  reached two servers at the same moment could both send the recording to the speech backend and both store the
  words. The second is now refused with `409 already_running`, and a request that comes while the meeting's live
  words are still being stored gets `409 not_completed`; retry after a minute. A server that stops in the middle of
  a run holds the meeting for up to 12 minutes, and a request meanwhile gets `409 already_running`.
