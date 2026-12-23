# Tests of the cloud agent

Offline, with stand-ins for the core and the broker: no database, no network, no model.

    PYTHONPATH=core/api python3 -m unittest discover -s core/api/agent/tests -p '*_test.py'      # from core/brain

`core_names_test.py` reads the real core module, so it needs `core/api/requirements.txt`; the others need only Python.
