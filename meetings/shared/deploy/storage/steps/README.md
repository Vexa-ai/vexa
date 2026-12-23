# steps

One step of the storage job per file. `../storage_init.py` runs them in order.

- `__init__.py` — Marks the folder as a package
- `endpoint.py` — Which object store this deployment uses, and a client for it
- `buckets.py` — The recordings bucket exists, and a write, a read and a delete succeed
- `accounts.py` — A key pair for each service on the bundled storage, and the policy that limits it
- `sessions.py` — agent-api's session store: its own bucket and key. Belongs to agent-api, and goes with it
- `photos.py` — admin-api's key reaches people's photos and nothing else
- `user_data.py` — The bots' key reads their browser profiles and nothing else

The bundled storage holds one policy per bucket, so the photos' and the bots' grants are written together, in
`../storage_init.py`.
