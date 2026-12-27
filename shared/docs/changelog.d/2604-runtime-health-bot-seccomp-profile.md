- **The runtime's `/health` says which seccomp profile meeting bots are started with.** The new field
  `bot_seccomp_profile` is `configured`, `unreadable`, `not configured` or `inherited`. The status code and the other
  fields are as before. On Kubernetes the runtime cannot see whether the named file is on the node. See
  [Runtime](/core/runtime).
