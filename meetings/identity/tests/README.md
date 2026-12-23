# tests

The tests of Identity as a whole: how it starts, and how it answers on a real database. Tests of one
file lie next to the code, in the `tests/` subfolder of that file's own folder.

| Files | What they prove |
|---|---|
| `test_config_contract.py`, `test_signin_boot_check.py`, `test_database_address.py`, `test_boot_db_retry.py`, `test_flows_url_deprecation.py` | the service declares every variable it reads, and starts or refuses to start as declared |
| `test_stack_admin_api.py`, `test_stack_postgres.py`, `test_stack_redis.py`, `test_db_pool.py` | the main flows and the tables on a real Postgres and Valkey |
| `test_stack_adoption_panel.py` | the queries of the adoption dashboard, on a real Postgres |
| `test_upgrade_from_0_10_pg.py` | the upgrade of a 0.10 database |
| `test_signin_allow.py`, `test_admin_account.py`, `test_bootstrap_admin.py`, `test_connect.py` | sign-in and the administrator, across the rule, the routes and the stored settings |
| `test_model_settings.py`, `test_delegation_workspaces.py` | a person's models over the deployment's; what a delegation token may reach |
| `test_onboarding_event.py`, `test_onboarding_publish_async.py` | the event sent when a person finishes onboarding |
| `test_mcp_manifest_routes.py` | every tool of the settings manifest has its route |
| `test_health.py`, `test_trace_obs.py` | the liveness answer; the log line and the trace id |

`conftest.py`, one folder up, starts the Postgres and Valkey containers and skips the tests that need them
when Docker is absent.
