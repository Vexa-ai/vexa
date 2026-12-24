- **Docker Compose hands over every documented setting.** A line in `.env` for `AUTO_JOIN_LEAD_S`, `DB_POOL_SIZE`,
  `GATEWAY_RATE_LIMIT_RPS`, `REDIS_WORKLOAD_ACL` and thirteen others on the Configuration page now reaches its service. Before,
  it changed nothing. If your `.env` holds such a line, check its value before you upgrade.
