# routing

The gateway's routes, what they pass on, and its own public status.

| File | Why it exists |
|---|---|
| [`routes/`](routes/README.md) | the routes, one module per part of the public surface |
| `maintenance.py` | the operator's maintenance record: the body of `GET /status` and the `X-Vexa-Maintenance` header on every reply while one is active |
| `paths.py` | one path segment in, one out, or a 400 |
