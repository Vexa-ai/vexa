- **Expired API keys leave the key list, and an operator can delete them (#1868).**
  `GET /admin/users/{id}/tokens` (the account page's key list) skips any key whose expiry has passed. The
  rows already stored can be deleted with `python -m admin_api.prune_expired_keys`: a dry run by default,
  which prints the cutoff it used and a breakdown by key name and scopes; `--apply --max N --before <that
  cutoff>` deletes at most the agreed count, only expired keys, never sign-in sessions.
