- **A finished meeting's recording can be transcribed again (#2089).** `POST /meetings/{meeting_id}/transcribe`
  takes `{"replace": true}`: the new transcript replaces the old one in one step once it is complete, and a
  failed or empty result changes nothing. Speaker names are carried over by time, and the replaced transcript
  is kept as one previous version that `{"restore": true}` puts back. One run per meeting at a time, five in 24 hours, owner only. The
  dashboard offers it with a confirmation. Off by default: `recording_retranscribe` beside
  `recording_transcribe` in `VEXA_FEATURES`.
- **Dashboard: transcribing a recording reports the number of segments stored,** and shows the server's reason
  when it is refused.
