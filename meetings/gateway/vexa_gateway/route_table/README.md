# route_table

The route table: which calls the gateway serves, and what a key needs for each. Read from the
`routes.v1.json` of every service; knows nothing of callers or of forwarding.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `manifest.py` | read each domain's `routes.v1.json` and assemble the route table the gateway enforces |

The assembled table and the lookup of a request's row are still in `../app.py`.
