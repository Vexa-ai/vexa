- **Lite: reach the admin API from another container, and run bots in a rootless one (#2117).**
  `ADMIN_API_HOST` names where admin-api listens (loopback unless you set it).
  `RUNTIME_WORKLOAD_UID_BASE` and `RUNTIME_WORKLOAD_UID_SLOTS` name the ids meeting bots run as, for a
  container that maps only 65,536 of them; the runtime refuses a range that meets the ids of people,
  shared workspaces or the image's own accounts. Defaults are unchanged.
