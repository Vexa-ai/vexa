- **The `/ws` guard shares the HTTP guard's bans (#1324, by [Renzo Franceschini](https://github.com/rennf93)).**
  With `GUARD_WS_ENABLED=true`, a banned address is refused on both, across replicas when
  `GUARD_ENABLE_REDIS=true`, and `GUARD_IP_WHITELIST` refuses unlisted addresses on `/ws` as it does on
  HTTP. New: `GUARD_AUTO_BAN_RATE_LIMIT` (off by default) bans addresses that keep going over the rate
  limit, and `GUARD_BLOCK_CLOUD_PROVIDERS_STRICT` forgives letter case. A wrong address or provider stops
  the start and is named, and every refused request is logged. See [Configuration](/configuration).
