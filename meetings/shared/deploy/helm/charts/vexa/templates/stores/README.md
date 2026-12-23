# stores

Postgres, its pooler and redis, when the chart runs them.

- `pgbouncer-deployment.yaml` — The optional connection pooler
- `pgbouncer-service.yaml` — Its address
- `postgres-job-password.yaml` — Moves an install off a published database password, once
- `postgres-service.yaml` — The address of Postgres
- `postgres-statefulset.yaml` — Postgres and its volume
- `redis-deployment.yaml` — Redis
- `redis-pvc.yaml` — The volume of redis, when it keeps one
- `redis-service.yaml` — The address of redis
