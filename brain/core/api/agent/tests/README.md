# Tests of the cloud agent

Offline, with stand-ins for the core and the broker: no database, no network, no model.

    PYTHONPATH=core/api python3 -m unittest discover -s core/api/agent/tests -p '*_test.py'      # from core/brain

`core_names_test.py` reads the real core module and the two `*_contract_test.py` files read a JSON Schema, so they need
`core/api/requirements.txt`; the others need only Python. The contract tests hold the agent to the examples of
`shared/contracts/agent-jobs.v1` and `shared/contracts/inference.v1`.
