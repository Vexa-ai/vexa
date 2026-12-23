- **A new user's first chat creates their workspace once, and says so when it cannot (#1769).** Two first
  requests at the same moment no longer race to create it. If it cannot be created, the chat answers `503`
  and starts no worker, instead of failing later with an unclear error. An invalid user id answers `400`.
