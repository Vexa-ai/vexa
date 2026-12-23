# routing

What the gateway's routes pass on, and its own public status.

| File | Why it exists |
|---|---|
| `maintenance.py` | the operator's maintenance record: the body of `GET /status` and the `X-Vexa-Maintenance` header on every reply while one is active |
| `paths.py` | one path segment in, one out, or a 400 |

The routes themselves are still registered in `../app.py`.
