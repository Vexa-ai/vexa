- **API keys and browser sessions are found by a hash, and their stored values can be erased.**
  admin-api adds `api_tokens.token_hash`, fills it for existing keys when it starts, and looks every key
  up by it. Existing keys and sign-ins keep working and no answer changes. The values stay in the database
  for now, so that the previous release can still be put back. Once you will not go back, run
  `python -m admin_api.erase_key_values` in the admin-api container: it only counts by default, and
  `--apply` erases the stored values and stops new ones being stored. **That has no way back**: afterwards
  no key or session works on the previous release. Until you run it, a copy of the database still contains
  usable keys. See [Data at rest](/core/identity#data-at-rest-encryption).
