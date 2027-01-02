# tests

Offline tests for the broker: no network, no real keys. `conftest.py` builds a broker over a
temporary state directory with four fixture role keys and an in-memory store, and `signed(...)`
signs requests with the vendored signer exactly as the real callers do. `test_config.py` and
`test_store.py` use the real encrypted store.

`own_caller/` holds the tests of the deployment `own`: its routes, who may call each, and the state of release 0.15 read and written
(`own_caller/fixtures/`: what that release had kept, with made-up accounts and values).
