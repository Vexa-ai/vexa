# tests — admin-api

Most files drive the app or one of its modules in-process; each file's docstring says what it holds.
The groups, by file name:

| Files | What they cover |
|---|---|
| `test_stack_*`, `test_*_pg.py` | the schema, its migrations and the main flows against real Postgres and Redis |
| `test_validate_*`, `test_internal_validate_*` | the `/internal/validate` oracle: keys, delegation tokens, revocation, lock waits |
| `test_internal_*` | the other internal-tier routes and who may call them |
| `test_signin_*`, `test_claim_code.py`, `test_bootstrap_admin.py`, `test_admin_account.py`, `test_session_credential.py`, `test_connect.py` | sign-in, the administrator claim and sessions |
| `test_token_hash.py`, `test_token_hash_pg.py` | keys and sessions found by hash, the fill, the erase command and the way back |
| `test_admin_user_*`, `test_test_users.py`, `test_email_*` | the admin tier's user routes and address handling |
| `test_bot_*`, `test_capture_signal*`, `test_guest_prelobby_failure_policy.py` | what a bot launch is told: limits, flags, failure policy |
| `test_person_*`, `test_user_*`, `test_model_*`, `test_default_model_field.py`, `test_calendar_*`, `test_transcription_*`, `test_notification_policy.py`, `test_presence_setting.py`, `test_public_profile.py` | settings of a person and of the deployment |
| `test_workspace_*`, `test_writable_workspaces.py`, `test_delegation_workspaces.py`, `test_orgs_*` | workspace and organisation membership |
| `test_schema_sync_*`, `test_migrate_oneshot.py`, `test_upgrade_from_0_10_pg.py`, `test_boot_db_retry.py`, `test_db_pool.py`, `test_concurrent_index_pg.py`, `test_config_contract.py`, `test_health.py`, `test_trace_obs.py` | boot, schema convergence, configuration, health and tracing |

`conftest.py` starts the ephemeral Postgres and Valkey containers and skips the tests that need them
when Docker is absent.

```bash
cd meetings/identity && uv run pytest -q
```
