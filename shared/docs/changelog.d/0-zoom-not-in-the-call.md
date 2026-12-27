- **A Zoom bot is no longer reported in the call when Zoom says that it is not.** When a meeting ended while the bot was in
  its waiting room, Zoom could show a window "Joining Meeting Timeout or Browser restriction" over a page with a Leave button:
  the bot was reported `active` and stayed there. That run now ends as `failed` / `join_failure`, with `zoom_join_failed` in its
  reason text. If the window comes up in a running call and stays for about 9 seconds, the call ends as `evicted`, like
  any other Zoom call that is over. A window that the bot does not know counts as "not in yet"; when it is
  still there at the end of the wait, the run ends as `failed` / `join_failure`, with `zoom_page_covered` in its reason text. See
  [Completion reasons](/troubleshooting/completion-reasons#a-zoom-join-that-fails-zoom_join_failed).
