# ops

Deploy hooks that run in the runtime image. The service itself imports nothing from here.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `pg_password_rotate.py` | `python -m vexa_runtime.ops.pg_password_rotate`: the Helm hook that moves the bundled database off a published password |
