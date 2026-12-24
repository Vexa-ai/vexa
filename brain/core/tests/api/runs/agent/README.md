# Tests of the cloud agent

Offline, with stand-ins for the core and the broker: no database, no network, no model.

    python3 core/tests/api/run.py agent      # from brain/

`test_core_names.py` reads the real core module and the two `test_*_contract.py` files read a JSON Schema, so they need
`core/api/requirements.txt`; the others need only Python. The contract tests hold the agent to the examples of
`shared/contracts/agent-jobs.v1` and `shared/contracts/inference.v1`.
