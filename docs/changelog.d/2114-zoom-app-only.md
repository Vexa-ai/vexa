- **Zoom: an end-to-end encrypted meeting fails at once, with the reason (#2114).** Zoom lets no web
  client into such a meeting. The bot used to wait 30 seconds and report `join_failure`, which reads
  as worth retrying. The run now ends in seconds as `awaiting_admission_rejected` with `zoom_app_only`
  in its reason text, is not retried, and says to turn end-to-end encryption off. See
  [Completion reasons](/troubleshooting/completion-reasons#a-zoom-meeting-only-the-app-can-enter-zoom_app_only).
