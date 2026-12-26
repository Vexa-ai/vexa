- **The 0.10 upgrade tool counts API keys that have no scopes.** `python -m admin_api.upgrade_from_0_10`
  now reports how many keys carry empty scopes, which this release refuses on every request. It
  gives them no scope and changes no key.
