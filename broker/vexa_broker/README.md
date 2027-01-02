# vexa_broker

The program that asks outside services with the keys people gave it.

| Here | What it holds |
|---|---|
| `main.py` | starts it: preflight, settings, store, app (`uvicorn vexa_broker.main:app`) |
| `app.py` | the app: the one place a caller is checked, the error answers, the probes; it includes the routes |
| `assemble.py` | the request door put together from the environment |
| `broker.py` | what every route shares: the metadata, the store, the caller's check, the audit trail |
| `broker-routes.v1.json`, `routes.py` | the one route table: every route with its class and owner; the start is refused on any other route |
| `settings.py`, `config.v1.json`, `config_preflight.py` | every setting; an unusable one refuses the start |
| `models.py` | the request bodies |
| `ends.py` | how long it remembers what is over |
| `obs.py` | one line for each event: names and kinds, never values |
| [`door/`](door/README.md) | who asks |
| [`store/`](store/README.md) | where the keys rest, encrypted |
| [`outside/`](outside/README.md) | where a key may go |
| [`connections/`](connections/README.md) | what may be called, and did the person agree |
| [`hooks/`](hooks/README.md) | what a service sends by itself |
| [`calls/`](calls/README.md) | the call itself |
| [`held/`](held/README.md) | keys another service keeps here |
| [`connect/`](connect/README.md) | how a person gives a key and takes it back |
| [`google/`](google/README.md) | signing in at Google, consent at any provider, and the changes of a Google calendar |
| [`e2e/`](e2e/README.md) | end-to-end test accounts |
| [`bots/`](bots/README.md) | the saved sign-ins of meeting bots, behind a key of their own |
| [`own_caller/`](own_caller/README.md) | the routes of a deployment whose own service signs the calls |

A folder imports only from those above it in this table; `google/` stands apart and is reached from the files `tests/test_boundaries.py` lists.
[`tests/test_boundaries.py`](../tests/test_boundaries.py) holds that.

May depend on the standard library, fastapi, httpx, pydantic and cryptography. Nothing else in the repository is imported.
