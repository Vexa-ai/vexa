# Where the files are now

For someone who keeps a fork or a patch of an earlier version: the old path on the left, the new one on the right.
An old path that ends in `/` is a folder: every file below it kept its name and place inside it, or left with it.
A new path that ends in `/` beside an old file means that the file was split into that folder.

Made by `node shared/checks/release/moved-paths.mjs write`; do not edit it by hand.

## From the 0.14 line

The 0.14 line on its way to 0.15, at commit `c277d139f`: its files had their first new places then. The published `0.14` branch is older and has other paths, which this table does not follow. A file that is not here is where it was.

| Old path | New path |
|---|---|
| `.github/CLA/` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/CONTRIBUTOR_RIGHTS.md` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/ISSUE_TEMPLATE/1-report.yml` | `.github/ISSUE_TEMPLATE/` |
| `.github/ISSUE_TEMPLATE/3-prepared-issue.md` | `.github/ISSUE_TEMPLATE/` |
| `.github/contribution-rights.json` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/workflows/codeql.yml` | `.github/workflows/security.yml` |
| `.github/workflows/contribution-rights.yml` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/workflows/cve-scanning.yml` | `.github/workflows/security.yml` |
| `.github/workflows/dependency-review.yml` | `.github/workflows/security.yml` |
| `.github/workflows/docs-current.yml` | left: checks of an earlier way of working |
| `.github/workflows/image-cve-scan.yml` | `.github/workflows/security.yml` |
| `.github/workflows/latest-drift.yml` | left: checks of an earlier way of working |
| `.github/workflows/merge-card-comment.yml` | left: checks of an earlier way of working |
| `.github/workflows/merge-card-pass.yml` | left: checks of an earlier way of working |
| `.github/workflows/merge-card.yml` | left: checks of an earlier way of working |
| `.github/workflows/pr-value.yml` | left: checks of an earlier way of working |
| `.github/workflows/pr-welcome.yml` | left: checks of an earlier way of working |
| `.github/workflows/release-attest.yml` | `.github/workflows/release-publish.yml` |
| `.github/workflows/release-published-guard.yml` | `.github/workflows/release-publish.yml` |
| `.github/workflows/release-validate.yml` | `.github/workflows/release-candidate.yml` |
| `.github/workflows/terminal-layout.yml` | left: the terminal client, which left; the dashboard is the web client |
| `behavior/` | left: the agent's prompts and workspaces, which left with it |
| `brain/broker.seal.json` | left: a leftover of the Brain's earlier layout |
| `brain/broker/.dockerignore` | left: a leftover of the Brain's earlier layout |
| `brain/broker/Dockerfile` | left: a leftover of the Brain's earlier layout |
| `brain/broker/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/broker/contracts/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/broker/guard.v1.json` | `broker/guard.v1.json` |
| `brain/broker/pyproject.toml` | `broker/pyproject.toml` |
| `brain/broker/schema.seal.json` | left: a leftover of the Brain's earlier layout |
| `brain/broker/src/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/broker/src/credential_broker/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/broker/src/credential_broker/__init__.py` | `broker/vexa_broker/__init__.py` |
| `brain/broker/src/credential_broker/app.py` | `broker/vexa_broker/app.py` |
| `brain/broker/src/credential_broker/assertion.py` | left: a leftover of the Brain's earlier layout |
| `brain/broker/src/credential_broker/brain_gmail.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/src/credential_broker/broker-routes.v1.json` | left: a leftover of the Brain's earlier layout |
| `brain/broker/src/credential_broker/broker.py` | `broker/vexa_broker/broker.py` |
| `brain/broker/src/credential_broker/calendar_sync.py` | `broker/vexa_broker/google/calendar_sync.py` |
| `brain/broker/src/credential_broker/config.v1.json` | `broker/vexa_broker/config.v1.json` |
| `brain/broker/src/credential_broker/config_preflight.py` | `broker/vexa_broker/config_preflight.py` |
| `brain/broker/src/credential_broker/connection_hooks.py` | `broker/vexa_broker/hooks/connection_hooks.py` |
| `brain/broker/src/credential_broker/connection_pins.v1.json` | `broker/vexa_broker/outside/connection_pins.v1.json` |
| `brain/broker/src/credential_broker/connections.py` | `broker/vexa_broker/connections/catalog.py` |
| `brain/broker/src/credential_broker/declared_call.py` | `broker/vexa_broker/calls/declared_call.py` |
| `brain/broker/src/credential_broker/e2e_account.py` | `broker/vexa_broker/e2e/account.py` |
| `brain/broker/src/credential_broker/e2e_runner.py` | `broker/vexa_broker/e2e/runner.py` |
| `brain/broker/src/credential_broker/faults.py` | `broker/vexa_broker/outside/faults.py` |
| `brain/broker/src/credential_broker/feed.py` | `broker/vexa_broker/calls/feed.py` |
| `brain/broker/src/credential_broker/gmail_connect.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/src/credential_broker/grants.py` | `broker/vexa_broker/connections/grants.py` |
| `brain/broker/src/credential_broker/hook_facts.py` | `broker/vexa_broker/hooks/facts.py` |
| `brain/broker/src/credential_broker/hook_specs.py` | `broker/vexa_broker/connections/hook_specs.py` |
| `brain/broker/src/credential_broker/identity_token.py` | `broker/vexa_broker/door/identity_token.py` |
| `brain/broker/src/credential_broker/inference.py` | `broker/vexa_broker/calls/model.py` |
| `brain/broker/src/credential_broker/link_hosts.py` | `broker/vexa_broker/google/link_hosts.py` |
| `brain/broker/src/credential_broker/main.py` | `broker/vexa_broker/main.py` |
| `brain/broker/src/credential_broker/metadata.py` | `broker/vexa_broker/store/metadata.py` |
| `brain/broker/src/credential_broker/models.py` | `broker/vexa_broker/models.py` |
| `brain/broker/src/credential_broker/obs.py` | `broker/vexa_broker/obs.py` |
| `brain/broker/src/credential_broker/own_keys.json` | `broker/vexa_broker/outside/own_keys.json` |
| `brain/broker/src/credential_broker/own_keys.py` | `broker/vexa_broker/connect/own_key.py` |
| `brain/broker/src/credential_broker/own_oauth.py` | `broker/vexa_broker/connect/own_app.py` |
| `brain/broker/src/credential_broker/own_oauth_providers.v1.json` | `broker/vexa_broker/outside/own_oauth_providers.v1.json` |
| `brain/broker/src/credential_broker/pq_sig.py` | `broker/vexa_broker/door/pq_sig.py` |
| `brain/broker/src/credential_broker/provider_base.py` | `broker/vexa_broker/google/provider_base.py` |
| `brain/broker/src/credential_broker/providers.py` | `broker/vexa_broker/google/providers.py` |
| `brain/broker/src/credential_broker/public_call.py` | `broker/vexa_broker/calls/public.py` |
| `brain/broker/src/credential_broker/reasons.py` | `broker/vexa_broker/door/refusals.py` |
| `brain/broker/src/credential_broker/route_table.py` | `broker/vexa_broker/routes.py` |
| `brain/broker/src/credential_broker/routes_bytes.py` | `broker/vexa_broker/calls/file.py` |
| `brain/broker/src/credential_broker/routes_connections.py` | `broker/vexa_broker/connect/accounts.py` |
| `brain/broker/src/credential_broker/routes_held.py` | `broker/vexa_broker/held/door.py` |
| `brain/broker/src/credential_broker/routes_hooks.py` | `broker/vexa_broker/hooks/receive.py` |
| `brain/broker/src/credential_broker/routes_request.py` | `broker/vexa_broker/calls/request.py` |
| `brain/broker/src/credential_broker/routes_sensors.py` | `broker/vexa_broker/google/routes_sensors.py` |
| `brain/broker/src/credential_broker/routes_stream.py` | `broker/vexa_broker/calls/lines.py` |
| `brain/broker/src/credential_broker/screen.py` | `broker/vexa_broker/hooks/screen.py` |
| `brain/broker/src/credential_broker/sensor_grants.py` | `broker/vexa_broker/connections/sensor_grants.py` |
| `brain/broker/src/credential_broker/service_key.py` | `broker/vexa_broker/calls/service.py` |
| `brain/broker/src/credential_broker/settings.py` | `broker/vexa_broker/settings.py` |
| `brain/broker/src/credential_broker/sign_in.py` | `broker/vexa_broker/connect/sign_in.py` |
| `brain/broker/src/credential_broker/ssrf.py` | `broker/vexa_broker/outside/address.py` |
| `brain/broker/src/credential_broker/store.py` | left: a leftover of the Brain's earlier layout |
| `brain/broker/tests/README.md` | `broker/tests/README.md` |
| `brain/broker/tests/conftest.py` | `broker/tests/conftest.py` |
| `brain/broker/tests/declarations_unpackaged.json` | `broker/tests/declarations_unpackaged.json` |
| `brain/broker/tests/fake_gmail.py` | `broker/tests/fake_gmail.py` |
| `brain/broker/tests/stand/` | left: a leftover of the Brain's earlier layout |
| `brain/broker/tests/test_assertion.py` | `broker/tests/test_assertion.py` |
| `brain/broker/tests/test_brain_gmail_connect.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_consent.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_drafts.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_grants.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_nosend.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_reads.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_brain_gmail_request.py` | left: a way of its own to Gmail; mail is read, and a draft made, by the calls of a Connection (`broker/vexa_broker/calls/mail_form.py`) |
| `brain/broker/tests/test_bytes.py` | `broker/tests/test_bytes.py` |
| `brain/broker/tests/test_config.py` | `broker/tests/test_config.py` |
| `brain/broker/tests/test_connection_pins.py` | `broker/tests/test_connection_pins.py` |
| `brain/broker/tests/test_connection_reliability.py` | `broker/tests/test_connection_reliability.py` |
| `brain/broker/tests/test_contract_conformance.py` | `broker/tests/test_contract_conformance.py` |
| `brain/broker/tests/test_credential_account.py` | `broker/tests/test_credential_account.py` |
| `brain/broker/tests/test_credential_oauth2.py` | `broker/tests/test_credential_oauth2.py` |
| `brain/broker/tests/test_declared_connection.py` | `broker/tests/test_declared_connection.py` |
| `brain/broker/tests/test_declared_pins.py` | `broker/tests/test_declared_pins.py` |
| `brain/broker/tests/test_door_settings.py` | `broker/tests/test_door_settings.py` |
| `brain/broker/tests/test_e2e_account.py` | `broker/tests/test_e2e_account.py` |
| `brain/broker/tests/test_e2e_runner.py` | `broker/tests/test_e2e_runner.py` |
| `brain/broker/tests/test_error_reasons.py` | `broker/tests/test_error_reasons.py` |
| `brain/broker/tests/test_fixed_headers.py` | `broker/tests/test_fixed_headers.py` |
| `brain/broker/tests/test_forwarded_identity.py` | `broker/tests/test_forwarded_identity.py` |
| `brain/broker/tests/test_g45_oauth_as_data.py` | `broker/tests/test_g45_oauth_as_data.py` |
| `brain/broker/tests/test_grants.py` | `broker/tests/test_grants.py` |
| `brain/broker/tests/test_health.py` | `broker/tests/own_caller/test_health.py` |
| `brain/broker/tests/test_held.py` | `broker/tests/test_held.py` |
| `brain/broker/tests/test_hook_facts.py` | `broker/tests/test_hook_facts.py` |
| `brain/broker/tests/test_hook_list.py` | `broker/tests/test_hook_list.py` |
| `brain/broker/tests/test_hooks.py` | `broker/tests/test_hooks.py` |
| `brain/broker/tests/test_identity.py` | `broker/tests/test_identity.py` |
| `brain/broker/tests/test_keep_grammar.py` | `broker/tests/test_keep_grammar.py` |
| `brain/broker/tests/test_keep_rows.py` | `broker/tests/test_keep_rows.py` |
| `brain/broker/tests/test_link_hosts.py` | `broker/tests/test_link_hosts.py` |
| `brain/broker/tests/test_meeting_url.py` | `broker/tests/test_meeting_url.py` |
| `brain/broker/tests/test_metadata_schema_sealed.py` | left: a leftover of the Brain's earlier layout |
| `brain/broker/tests/test_oauth_engine.py` | `broker/tests/test_oauth_engine.py` |
| `brain/broker/tests/test_own_keys.py` | `broker/tests/test_own_keys.py` |
| `brain/broker/tests/test_own_oauth.py` | `broker/tests/test_own_oauth.py` |
| `brain/broker/tests/test_owner_sealed.py` | `broker/tests/test_owner_sealed.py` |
| `brain/broker/tests/test_pq_sig.py` | `broker/tests/test_pq_sig.py` |
| `brain/broker/tests/test_providers.py` | `broker/tests/test_providers.py` |
| `brain/broker/tests/test_public_call.py` | `broker/tests/test_public_call.py` |
| `brain/broker/tests/test_relay.py` | `broker/tests/test_relay.py` |
| `brain/broker/tests/test_retention.py` | `broker/tests/test_retention.py` |
| `brain/broker/tests/test_route_table.py` | `broker/tests/test_route_table.py` |
| `brain/broker/tests/test_screen.py` | `broker/tests/test_screen.py` |
| `brain/broker/tests/test_sensor_calendar.py` | `broker/tests/test_sensor_calendar.py` |
| `brain/broker/tests/test_sensor_grants.py` | `broker/tests/test_sensor_grants.py` |
| `brain/broker/tests/test_service_key.py` | `broker/tests/test_service_key.py` |
| `brain/broker/tests/test_session_audit.py` | `broker/tests/test_session_audit.py` |
| `brain/broker/tests/test_ssrf.py` | `broker/tests/test_ssrf.py` |
| `brain/broker/tests/test_store.py` | `broker/tests/test_store.py` |
| `brain/broker/tests/test_store_readiness.py` | `broker/tests/test_store_readiness.py` |
| `brain/broker/tests/test_stream.py` | `broker/tests/test_stream.py` |
| `brain/broker/tests/test_unwatched_regime.py` | `broker/tests/test_unwatched_regime.py` |
| `brain/broker/tests/test_upstream_faults.py` | `broker/tests/test_upstream_faults.py` |
| `brain/broker/uv.lock` | `broker/uv.lock` |
| `brain/contracts.seal.json` | left: a leftover of the Brain's earlier layout |
| `brain/core.seal.json` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/account_scope_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/account_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/apply.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/apply_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_check.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_mapping.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_ops.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_ops_more.py` | `brain/core/api/language/functions/lists.py` |
| `brain/core/api/automations_ops_time.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_reduce.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_steps.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_tally.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/automations_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/binding.py` | `brain/core/api/connections/service_user.py` |
| `brain/core/api/brain_tools.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/broker_assertion.py` | `brain/core/api/keys/sign.py` |
| `brain/core/api/broker_fallback_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/client.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/confirm.py` | `brain/core/api/server/confirm.py` |
| `brain/core/api/confirm_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_bytes.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_bytes_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_doors.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_hooks.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_own_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_press.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_reader_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_setup.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connections_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/connector_fence_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/create_in_offline_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/create_in_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/declared_call.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/declared_r2_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/docs_examples.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/doors.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/doors_press_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/doors_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/ends_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/fetch.py` | `brain/core/api/request/open_web.py` |
| `brain/core/api/fetch_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/findings_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/flow.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/flow_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/g10_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/g6_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/gatebatch.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/gatebatch_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/grant_sight_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/grant_trigger_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/group_tools_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/history_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/host_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/inbox.py` | `brain/core/api/tools/waiting.py` |
| `brain/core/api/landing_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/leak_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/leave_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/lifecycle_automations_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/lifecycle_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/limits.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/limits_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/listen.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/listen_dsn_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/listen_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/locks_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/map_nodes_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/map_step_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcp.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcp_examples.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcp_loop_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcp_sse_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcp_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcpauth.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/mcpauth_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/merge_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/nodes_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/obs.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/obs_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/open_elevate_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/own_delete.py` | `brain/core/api/erase/ask.py` |
| `brain/core/api/own_keys.py` | `brain/core/api/connections/shared_use.py` |
| `brain/core/api/own_keys_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/pair_signin_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/period_key_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/plant_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/press_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/provider.py` | `brain/core/api/signin/provider.py` |
| `brain/core/api/provider_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/pub_cache_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/reads.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/reads_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/render_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/request_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/require_fact_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/rights_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/root_segment_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/run_facts_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/s9_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/seedkeys.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/server.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/shapes_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_callback.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_config.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_pair.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_proof_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_redeem.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_session.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_stepup_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/signin_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/smoke.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/stand-up.sh` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states_broken.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states_items.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states_path.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states_readings.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/states_unstick.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/step12_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/step14_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/stream_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/task_bound_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/task_slice1_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/test_accounts_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/test_e2e.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/test_e2e_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/testsigner.py` | `brain/core/api/keys/token.py` |
| `brain/core/api/testsigner_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/toolfield.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/toolsession.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/toolsession_problems.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/toolsession_reads.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/txbound_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/walk_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/whoami_space_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/worker.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/worker_foreach_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/worker_typeof_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/writerules.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/api/writerules_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/bootstrap.sql` | left: a leftover of the Brain's earlier layout |
| `brain/core/build-schema.sh` | `brain/core/sql/create/create` |
| `brain/core/check/` | left: a leftover of the Brain's earlier layout |
| `brain/core/flow.md` | left: a leftover of the Brain's earlier layout |
| `brain/core/install.sh` | left: a leftover of the Brain's earlier layout |
| `brain/core/sql/01-roles.sql` | `brain/core/sql/` |
| `brain/core/sql/02-ids.sql` | `brain/core/sql/` |
| `brain/core/sql/03-tables.sql` | `brain/core/sql/` |
| `brain/core/sql/04-closure.sql` | `brain/core/sql/` |
| `brain/core/sql/05-access.sql` | `brain/core/sql/` |
| `brain/core/sql/06-rules.sql` | `brain/core/sql/` |
| `brain/core/sql/07-record.sql` | `brain/core/sql/` |
| `brain/core/sql/08-walls.sql` | `brain/core/sql/` |
| `brain/core/sql/09-gate.sql` | `brain/core/sql/work/limits.sql` |
| `brain/core/sql/10-upkeep.sql` | `brain/core/sql/` |
| `brain/core/sql/11-cgrant.sql` | `brain/core/sql/access/rights-on-collections.sql` |
| `brain/core/sql/12-search.sql` | `brain/core/sql/` |
| `brain/core/sql/13-erase.sql` | `brain/core/sql/` |
| `brain/core/sql/14-join.sql` | `brain/core/sql/` |
| `brain/core/sql/15-walk.sql` | `brain/core/sql/reading/walk.sql` |
| `brain/core/sql/16-queue.sql` | `brain/core/sql/` |
| `brain/core/sql/17-stream.sql` | `brain/core/sql/` |
| `brain/core/sql/18-durable.sql` | `brain/core/sql/` |
| `brain/core/sql/19-fact-tx.sql` | `brain/core/sql/` |
| `brain/core/sql/20-tx-bounds.sql` | `brain/core/sql/` |
| `brain/core/sql/21-b2-rules.sql` | `brain/core/sql/packages/kinds.sql` |
| `brain/core/sql/22-queue-open.sql` | `brain/core/sql/` |
| `brain/core/sql/23-own-ids.sql` | `brain/core/sql/` |
| `brain/core/sql/24-consent-join.sql` | `brain/core/sql/` |
| `brain/core/sql/25-authority.sql` | `brain/core/sql/` |
| `brain/core/sql/26-provenance.sql` | `brain/core/sql/` |
| `brain/core/sql/27-filing.sql` | `brain/core/sql/` |
| `brain/core/sql/28-verify.sql` | `brain/core/sql/health/report.sql` |
| `brain/core/sql/29-changes.sql` | `brain/core/sql/` |
| `brain/core/sql/30-cause.sql` | `brain/core/sql/` |
| `brain/core/sql/31-run-visible.sql` | `brain/core/sql/` |
| `brain/core/sql/32-public.sql` | `brain/core/sql/` |
| `brain/core/sql/33-bounded.sql` | `brain/core/sql/` |
| `brain/core/sql/34-confirm.sql` | `brain/core/sql/` |
| `brain/core/sql/35-db-cpu.sql` | `brain/core/sql/` |
| `brain/core/sql/36-sum.sql` | `brain/core/sql/` |
| `brain/core/sql/37-space-keys.sql` | `brain/core/sql/` |
| `brain/core/sql/38-own-linked.sql` | `brain/core/sql/` |
| `brain/core/sql/39-node-links.sql` | `brain/core/sql/` |
| `brain/core/sql/40-last-facts.sql` | `brain/core/sql/` |
| `brain/core/sql/41-tool-changes.sql` | `brain/core/sql/` |
| `brain/core/sql/42-tool-index.sql` | `brain/core/sql/` |
| `brain/core/sql/43-page-path.sql` | `brain/core/sql/` |
| `brain/core/sql/44-account-rights.sql` | `brain/core/sql/` |
| `brain/core/sql/45-stream-top.sql` | `brain/core/sql/` |
| `brain/core/sql/46-links.sql` | `brain/core/sql/` |
| `brain/core/sql/47-find.sql` | `brain/core/sql/` |
| `brain/core/sql/48-predicate.sql` | `brain/core/sql/` |
| `brain/core/sql/49-request.sql` | `brain/core/sql/` |
| `brain/core/sql/50-locks.sql` | `brain/core/sql/` |
| `brain/core/sql/51-key-records.sql` | `brain/core/sql/` |
| `brain/core/sql/52-shape-warn.sql` | `brain/core/sql/` |
| `brain/core/sql/53-history.sql` | `brain/core/sql/` |
| `brain/core/sql/54-worker-id.sql` | `brain/core/sql/` |
| `brain/core/sql/55-end.sql` | `brain/core/sql/` |
| `brain/core/sql/56-ended-holders.sql` | `brain/core/sql/` |
| `brain/core/sql/57-link-life.sql` | `brain/core/sql/` |
| `brain/core/sql/58-restrict.sql` | `brain/core/sql/` |
| `brain/core/sql/59-keep-landing.sql` | `brain/core/sql/` |
| `brain/core/sql/60-tool-session.sql` | `brain/core/sql/` |
| `brain/core/sql/61-tool-removal.sql` | `brain/core/sql/` |
| `brain/core/sql/62-erase-receipt.sql` | `brain/core/sql/` |
| `brain/core/sql/63-operator-group.sql` | `brain/core/sql/` |
| `brain/core/sql/64-declarations.sql` | `brain/core/sql/` |
| `brain/core/sql/65-nodes-read.sql` | `brain/core/sql/` |
| `brain/core/sql/66-job-lease.sql` | `brain/core/sql/` |
| `brain/core/sql/67-lease-guard.sql` | `brain/core/sql/` |
| `brain/core/sql/68-group-tools.sql` | `brain/core/sql/` |
| `brain/core/sql/69-find-facts.sql` | `brain/core/sql/` |
| `brain/core/sql/70-order-index.sql` | `brain/core/sql/` |
| `brain/core/sql/71-account-in.sql` | `brain/core/sql/` |
| `brain/core/sql/72-tally.sql` | `brain/core/sql/reading/count.sql` |
| `brain/core/sql/73-claim-class.sql` | `brain/core/sql/` |
| `brain/core/sql/74-release.sql` | `brain/core/sql/` |
| `brain/core/sql/75-setup-end.sql` | `brain/core/sql/` |
| `brain/core/sql/76-write-rules.sql` | `brain/core/sql/` |
| `brain/core/sql/77-setup-land.sql` | `brain/core/sql/` |
| `brain/core/sql/78-write-rule-lifts.sql` | `brain/core/sql/` |
| `brain/core/sql/79-write-rule-declared.sql` | `brain/core/sql/packages/declared.sql` |
| `brain/core/sql/80-write-rules-enforce.sql` | `brain/core/sql/` |
| `brain/core/sql/81-write-rule-yes.sql` | `brain/core/sql/` |
| `brain/core/sql/82-landing-listed.sql` | `brain/core/sql/` |
| `brain/core/sql/83-write-rule-roles.sql` | `brain/core/sql/` |
| `brain/core/sql/84-apply.sql` | `brain/core/sql/` |
| `brain/core/sql/85-write-enforce-brake.sql` | `brain/core/sql/` |
| `brain/core/sql/86-timing.sql` | `brain/core/sql/` |
| `brain/core/sql/87-node-timing.sql` | `brain/core/sql/` |
| `brain/core/sql/88-search-queue.sql` | `brain/core/sql/` |
| `brain/core/sql/89-rule-broker.sql` | `brain/core/sql/` |
| `brain/core/sql/90-search-drop.sql` | `brain/core/sql/` |
| `brain/core/sql/93-sight-gone.sql` | `brain/core/sql/` |
| `brain/core/sql/94-node-head.sql` | `brain/core/sql/` |
| `brain/core/sql/95-head-walk.sql` | `brain/core/sql/` |
| `brain/core/sql/96-audience.sql` | `brain/core/sql/` |
| `brain/core/sql/97-reserved.sql` | `brain/core/sql/` |
| `brain/core/sql/98-search-delta.sql` | `brain/core/sql/` |
| `brain/core/state.sql` | `brain/core/sql/` |
| `brain/core/tests/00_fixtures.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/01_closure.py` | `brain/core/sql/nodes/tests/nesting.py` |
| `brain/core/tests/02_rules.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/03_record.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/04_access.py` | `brain/core/sql/access/tests/who_sees.py` |
| `brain/core/tests/05_gate.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/06_upkeep.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/07_speed.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/08_hostile.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/10_derived.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/11_search.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/12_durable.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/13_queue.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/14_plan_skew.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/15_confirm.py` | `brain/core/sql/access/tests/confirmed.py` |
| `brain/core/tests/15_public.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/15_sum.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/16_space_keys.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/17_account_link.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/17_node_links.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/18_last_facts.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/18_whoami_space.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/19_tool_changes.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/20_plan_budget.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/21_page_path.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/33_bounded.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/35_account_rights.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/40_lc_f1_stranded.py` | left: tests this release does not carry |
| `brain/core/tests/41_lc_f2_landing.py` | left: tests this release does not carry |
| `brain/core/tests/42_lc_f3_records.py` | left: tests this release does not carry |
| `brain/core/tests/43_lc_f4_creator.py` | left: tests this release does not carry |
| `brain/core/tests/44_lc_f5_meter.py` | left: tests this release does not carry |
| `brain/core/tests/45_lc_f8_operator.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/46_lc_f9_hooks.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/47_lc_f11a_upgrade.py` | left: tests this release does not carry |
| `brain/core/tests/47_lc_f11b_upgrade.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/48_lc_f12a_expired.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/48_lc_f12b_expired.py` | left: tests this release does not carry |
| `brain/core/tests/49_lc_f13_by_key.py` | left: tests this release does not carry |
| `brain/core/tests/50_lc_f14_tombstone.py` | left: tests this release does not carry |
| `brain/core/tests/51_lc_f15_account_rights.py` | left: tests this release does not carry |
| `brain/core/tests/52_lc_f17_lapse.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/53_lc_f18_stream_gap.py` | left: tests this release does not carry |
| `brain/core/tests/54_links.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/55_find.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/56_predicate.py` | `brain/core/sql/reading/tests/conditions.py` |
| `brain/core/tests/57_get_pieces.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/58_request.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/59_locks.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/60_keys.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/61_shapes.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/62_history.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/63_worker_id.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/64_end_lists.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/65_ended.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/66_land_scan.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/67_key_last.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/68_keep_landing.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/69_keep_refusal.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/70_owner_sight.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/71_tool_session.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/72_tool_removal.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/73_owned_by.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/73_read_path.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/74_operator_group.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/75_declarations.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/76_declaration_diff.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/78_install_landing.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/79_job_lease.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/79_nodes_read.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/79_setup_conformance.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/80_find_sorted.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/80_lease_guard.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/81_group_tools.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/82_find_where.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/83_key_sweep.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/84_land_one_read.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/85_own_record_erase.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/86_find_facts.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/86_parallel_reads.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/87_order_index.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/88_find_eq.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/89_account_in.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/89_isolation.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/90_find_body.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/90_tally.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/91_kind_probe.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/91_tool_own.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/92_tool_repress_link.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/93_tool_door.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/95_setup_runs.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/96_operator_role.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/97_claim_order.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/98_release.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_apply_adopt.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_setup_end.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_setup_land.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_write_rule_declared.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_write_rule_lifts.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/99_write_rules.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/done_static.json` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/done_static.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/lc.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/lib.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/listen_standin.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/mcp/` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/shapes.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/states/` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_codegate_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_one_clock_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_ops_seam_a_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_ops_time_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_value_multiplied_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_value_op_tree_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_when_op_tree_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/core/tests/unit_worker_wake_test.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/__init__.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/__main__.py` | `brain/installer/pkg.py` |
| `brain/installer/pkg/access_plan.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/automations.py` | `brain/installer/to_nodes/automation.py` |
| `brain/installer/pkg/catalog.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/census.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/compare.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/compiler.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/components.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/connections.py` | `brain/installer/to_nodes/connection.py` |
| `brain/installer/pkg/contributions.py` | `brain/installer/pages/page_part.py` |
| `brain/installer/pkg/corepath.py` | `brain/installer/to_nodes/check.py` |
| `brain/installer/pkg/declarations.py` | `brain/installer/read/classes.py` |
| `brain/installer/pkg/disk.py` | `brain/installer/read/folder.py` |
| `brain/installer/pkg/fits.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/flows.py` | `brain/installer/to_nodes/flow.py` |
| `brain/installer/pkg/hot.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/identity_access.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/install.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/licence.py` | left: an unused licence check, and tests of packages this repository does not hold |
| `brain/installer/pkg/livecore.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/load.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/people_match.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/pins.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/plancache.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/prepare_fd.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/refs.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/sdk.py` | `brain/installer/words/__init__.py` |
| `brain/installer/pkg/seededread.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/source.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/templates.py` | `brain/installer/read/steps.py` |
| `brain/installer/pkg/tests/` | left: an unused licence check, and tests of packages this repository does not hold |
| `brain/installer/pkg/tools.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/unowned.json` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/view.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/viewread.py` | left: a leftover of the Brain's earlier layout |
| `brain/installer/pkg/wire.py` | left: a leftover of the Brain's earlier layout |
| `brain/schema.seal.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/checks` | `brain/shared/checks/check` |
| `brain/shared/contracts/api.v1/NOT-IN-CONTRACT.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/api.v1/README.md` | `brain/shared/contracts/api/README.md` |
| `brain/shared/contracts/api.v1/apply.keys.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/api.v1/golden/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/api.v1/mcp.schema.json` | `brain/shared/contracts/api/mcp.schema.json` |
| `brain/shared/contracts/api.v1/routes.schema.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/api.v1/writes.schema.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/automation.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/brain-edge.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/README.md` | `brain/shared/contracts/broker/README.md` |
| `brain/shared/contracts/broker.v1/broker.schema.json` | `brain/shared/contracts/broker/broker.schema.json` |
| `brain/shared/contracts/broker.v1/golden/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/accept-01-a-request-for-a-person-under-their-grant.json` | `brain/shared/contracts/broker/golden/accept-01-a-request-for-a-person-under-their-grant.json` |
| `brain/shared/contracts/broker.v1/golden/accept-02-a-request-to-a-public-connection-as-null-no-grant.json` | `brain/shared/contracts/broker/golden/accept-02-a-request-to-a-public-connection-as-null-no-grant.json` |
| `brain/shared/contracts/broker.v1/golden/accept-03-ok-with-the-service-s-answer.json` | `brain/shared/contracts/broker/golden/accept-03-ok-with-the-service-s-answer.json` |
| `brain/shared/contracts/broker.v1/golden/accept-04-refused-kept-24-h.json` | `brain/shared/contracts/broker/golden/accept-04-refused-kept-24-h.json` |
| `brain/shared/contracts/broker.v1/golden/accept-05-failed-never-kept-send-the-same-request-id-again-after-retry.json` | `brain/shared/contracts/broker/golden/accept-05-failed-never-kept-send-the-same-request-id-again-after-retry.json` |
| `brain/shared/contracts/broker.v1/golden/accept-06-a-webhook-as-the-broker-writes-it.json` | `brain/shared/contracts/broker/golden/accept-06-a-webhook-as-the-broker-writes-it.json` |
| `brain/shared/contracts/broker.v1/golden/accept-07-a-grant-this-person-this-connection-this-automation-until-a-.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/accept-08-the-person-revokes-it.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/accept-09-a-mail-connection-that-can-draft-and-never-send.json` | `brain/shared/contracts/broker/golden/accept-09-a-mail-connection-that-can-draft-and-never-send.json` |
| `brain/shared/contracts/broker.v1/golden/accept-10-a-stream-call-for-an-owner-under-their-grant.json` | `brain/shared/contracts/broker/golden/accept-10-a-stream-call-for-an-owner-under-their-grant.json` |
| `brain/shared/contracts/broker.v1/golden/accept-11-a-request-the-connections-door-makes-for-a-person.json` | `brain/shared/contracts/broker/golden/accept-11-a-request-the-connections-door-makes-for-a-person.json` |
| `brain/shared/contracts/broker.v1/golden/accept-12-a-connection-node-with-a-sign-in-block-a-stream-call-and-fields-to-keep.json` | `brain/shared/contracts/broker/golden/accept-12-a-connection-node-with-a-sign-in-block-a-stream-call-and-fields-to-keep.json` |
| `brain/shared/contracts/broker.v1/golden/accept-13-the-broker-s-own-connect-event.json` | `brain/shared/contracts/broker/golden/accept-13-the-broker-s-own-connect-event.json` |
| `brain/shared/contracts/broker.v1/golden/accept-14-a-connection-with-a-bytes-call-bound-to-another-call-s-answer.json` | `brain/shared/contracts/broker/golden/accept-14-a-connection-with-a-bytes-call-bound-to-another-call-s-answer.json` |
| `brain/shared/contracts/broker.v1/golden/accept-15-a-bytes-request-for-an-owner-under-their-grant-with-one-byte-range.json` | `brain/shared/contracts/broker/golden/accept-15-a-bytes-request-for-an-owner-under-their-grant-with-one-byte-range.json` |
| `brain/shared/contracts/broker.v1/golden/accept-16-a-bytes-request-with-no-range.json` | `brain/shared/contracts/broker/golden/accept-16-a-bytes-request-with-no-range.json` |
| `brain/shared/contracts/broker.v1/golden/accept-17-a-google-calendar-connection-whose-person-s-grant-is-made-with-t.json` | `brain/shared/contracts/broker/golden/accept-17-a-google-calendar-connection-whose-person-s-grant-is-made-with-t.json` |
| `brain/shared/contracts/broker.v1/golden/accept-18-a-gmail-connection-on-the-same-google-client-with-its-own-scopes.json` | `brain/shared/contracts/broker/golden/accept-18-a-gmail-connection-on-the-same-google-client-with-its-own-scopes.json` |
| `brain/shared/contracts/broker.v1/golden/accept-19-outlook-mail-microsoft-graph-on-the-microsoft-client-read-and-dr.json` | `brain/shared/contracts/broker/golden/accept-19-outlook-mail-microsoft-graph-on-the-microsoft-client-read-and-dr.json` |
| `brain/shared/contracts/broker.v1/golden/accept-20-outlook-calendar-on-the-same-microsoft-client-with-its-own-scope.json` | `brain/shared/contracts/broker/golden/accept-20-outlook-calendar-on-the-same-microsoft-client-with-its-own-scope.json` |
| `brain/shared/contracts/broker.v1/golden/accept-21-a-relay-request-from-the-owner-s-relay-door.json` | `brain/shared/contracts/broker/golden/accept-21-a-relay-request-from-the-owner-s-relay-door.json` |
| `brain/shared/contracts/broker.v1/golden/accept-22-a-kept-field-whose-segment-starts-with-one-dollar.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/accept-22-a-service-connection-with-a-fixed-version-header.json` | `brain/shared/contracts/broker/golden/accept-30-a-service-connection-with-a-fixed-version-header.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-01-a-person-named-without-a-grant.json` | `brain/shared/contracts/broker/golden/refuse-01-a-person-named-without-a-grant.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-02-a-url-sent-by-the-core.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-03-a-secret-sent-by-the-core.json` | `brain/shared/contracts/broker/golden/refuse-03-a-secret-sent-by-the-api.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-04-a-cookie-argument-p107.json` | `brain/shared/contracts/broker/golden/refuse-04-a-cookie-argument.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-05-a-browser-session-argument-p107.json` | `brain/shared/contracts/broker/golden/refuse-05-a-browser-session-argument.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-06-a-send-call.json` | `brain/shared/contracts/broker/golden/refuse-06-a-send-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-07-cause-at-depth-0.json` | `brain/shared/contracts/broker/golden/refuse-07-cause-at-depth-0.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-08-failed-with-an-answer-body.json` | `brain/shared/contracts/broker/golden/refuse-08-failed-with-an-answer-body.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-09-ok-with-no-answer.json` | `brain/shared/contracts/broker/golden/refuse-09-ok-with-no-answer.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-10-a-status-outside-ok-refused-failed.json` | `brain/shared/contracts/broker/golden/refuse-10-a-status-outside-ok-refused-failed.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-11-a-grant-naming-no-automation-any-automation-could-act-for-th.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-12-a-grant-carrying-a-cookie-p107.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-13-a-cookie-auth-kind-p107.json` | `brain/shared/contracts/broker/golden/refuse-13-a-cookie-auth-kind.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-14-a-session-auth-kind-p107.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-15-a-mail-send-call-declared.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-16-a-money-call-declared.json` | `brain/shared/contracts/broker/golden/refuse-16-a-money-call-declared.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-17-an-ip-literal-host.json` | `brain/shared/contracts/broker/golden/refuse-17-an-ip-literal-host.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-18-a-host-with-a-scheme-and-path.json` | `brain/shared/contracts/broker/golden/refuse-18-a-host-with-a-scheme-and-path.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-19-a-stream-call-with-no-grant.json` | `brain/shared/contracts/broker/golden/refuse-19-a-stream-call-with-no-grant.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-20-a-request-with-run-as-and-no-cause.json` | `brain/shared/contracts/broker/golden/refuse-20-a-request-with-run-as-and-no-cause.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-21-a-request-with-as-null-and-no-run-as.json` | `brain/shared/contracts/broker/golden/refuse-21-a-request-with-as-null-and-no-run-as.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-22-a-stream-call-with-no-opening-message.json` | `brain/shared/contracts/broker/golden/refuse-22-a-stream-call-with-no-opening-message.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-23-an-opening-message-on-a-call-that-is-not-a-stream-call.json` | `brain/shared/contracts/broker/golden/refuse-23-an-opening-message-on-a-call-that-is-not-a-stream-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-24-a-key-header-that-is-a-cookie-p107.json` | `brain/shared/contracts/broker/golden/refuse-24-a-key-header-that-is-a-cookie.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-25-a-sign-in-block-that-names-its-own-sign-in-address.json` | `brain/shared/contracts/broker/golden/refuse-93-a-sign-in-that-does-not-say-where.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-26-a-cap-per-day.json` | `brain/shared/contracts/broker/golden/refuse-26-a-cap-per-day.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-27-a-bytes-call-that-keeps-fields.json` | `brain/shared/contracts/broker/golden/refuse-27-a-bytes-call-that-keeps-fields.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-28-a-bytes-call-with-no-content-types.json` | `brain/shared/contracts/broker/golden/refuse-28-a-bytes-call-with-no-content-types.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-29-a-bytes-call-over-the-ceiling-of-512-mib.json` | `brain/shared/contracts/broker/golden/refuse-29-a-bytes-call-over-the-ceiling-of-512-mib.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-30-a-bytes-call-that-is-a-stream-call.json` | `brain/shared/contracts/broker/golden/refuse-30-a-bytes-call-that-is-a-stream-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-31-content-types-on-a-json-call.json` | `brain/shared/contracts/broker/golden/refuse-31-content-types-on-a-json-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-32-a-bind-on-a-json-call.json` | `brain/shared/contracts/broker/golden/refuse-32-a-bind-on-a-json-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-33-a-content-type-with-parameters.json` | `brain/shared/contracts/broker/golden/refuse-33-a-content-type-with-parameters.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-34-a-bytes-request-with-no-grant.json` | `brain/shared/contracts/broker/golden/refuse-34-a-bytes-request-with-no-grant.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-35-a-bytes-request-with-two-ranges.json` | `brain/shared/contracts/broker/golden/refuse-35-a-bytes-request-with-two-ranges.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-36-a-bytes-request-that-sends-a-url.json` | `brain/shared/contracts/broker/golden/refuse-36-a-bytes-request-that-sends-a-url.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-37-an-authorize-address-outside-the-google-client-s-allow-list.json` | `brain/shared/contracts/broker/golden/refuse-37-an-authorize-address-outside-the-google-client-s-allow-list.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-38-a-token-address-outside-the-google-client-s-allow-list.json` | `brain/shared/contracts/broker/golden/refuse-38-a-token-address-outside-the-google-client-s-allow-list.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-39-a-client-the-contract-does-not-list.json` | `brain/shared/contracts/broker/golden/refuse-39-a-client-the-contract-does-not-list.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-40-a-google-scope-outside-www-googleapis-com-auth-full-mail-access.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-41-the-gmail-send-scope.json` | `brain/shared/contracts/broker/golden/refuse-41-the-gmail-send-scope.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-42-a-credential-on-a-connection-that-is-not-a-person-s-auth-service.json` | `brain/shared/contracts/broker/golden/refuse-42-a-credential-on-a-connection-that-is-not-a-person-s-auth-service.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-43-a-credential-with-a-key-header.json` | `brain/shared/contracts/broker/golden/refuse-43-a-credential-with-a-key-header.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-44-a-credential-with-a-sign-in-block.json` | `brain/shared/contracts/broker/golden/refuse-44-a-credential-with-a-sign-in-block.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-45-a-call-of-a-credential-connection-that-declares-the-account-argu.json` | `brain/shared/contracts/broker/golden/refuse-45-a-call-of-a-credential-connection-that-declares-the-account-argu.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-46-a-call-that-sends-mail-under-another-name-path-ends-in-send.json` | `brain/shared/contracts/broker/golden/refuse-46-a-call-that-sends-mail-under-another-name-path-ends-in-send.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-47-a-call-that-sends-mail-with-a-graph-style-sendmail-segment.json` | `brain/shared/contracts/broker/golden/refuse-47-a-call-that-sends-mail-with-a-graph-style-sendmail-segment.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-48-a-credential-with-a-field-the-contract-does-not-name.json` | `brain/shared/contracts/broker/golden/refuse-48-a-credential-with-a-field-the-contract-does-not-name.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-49-the-mail-send-scope.json` | `brain/shared/contracts/broker/golden/refuse-49-the-mail-send-scope.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-50-a-microsoft-authorize-address-on-a-tenant-host-outside-the-allow.json` | `brain/shared/contracts/broker/golden/refuse-50-a-microsoft-authorize-address-on-a-tenant-host-outside-the-allow.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-51-a-microsoft-client-naming-google-s-token-address.json` | `brain/shared/contracts/broker/golden/refuse-51-a-microsoft-client-naming-google-s-token-address.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-52-a-graph-call-that-replies-sends-under-a-draft-like-name.json` | `brain/shared/contracts/broker/golden/refuse-52-a-graph-call-that-replies-sends-under-a-draft-like-name.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-53-the-gmail-modify-scope-not-in-the-google-client-s-enumerated-scopes.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-54-a-gmail-settings-scope-forwarding-and-filters.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-55-the-gmail-insert-scope.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-56-a-google-chat-scope.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-57-a-mailboxsettings-scope-outlook-forwarding-and-auto-replies.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-58-a-teams-chat-scope.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-59-a-shared-mailbox-scope.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-60-a-graph-call-that-sends-through-an-odata-action-after-a-dot-microsoft.json` | `brain/shared/contracts/broker/golden/refuse-60-a-graph-call-that-sends-through-an-odata-action-after-a-dot-microsoft.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-61-a-gmail-batch-call-a-batch-carries-other-calls-inside-it.json` | `brain/shared/contracts/broker/golden/refuse-61-a-gmail-batch-call-a-batch-carries-other-calls-inside-it.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-62-a-graph-batch-call.json` | `brain/shared/contracts/broker/golden/refuse-62-a-graph-batch-call.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-63-a-graph-batch-call-with-its-escaped-24batch.json` | `brain/shared/contracts/broker/golden/refuse-63-a-graph-batch-call-with-its-escaped-24batch.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-64-a-call-that-posts-to-a-teams-chat-s-messages.json` | `brain/shared/contracts/broker/golden/refuse-64-a-call-that-posts-to-a-teams-chat-s-messages.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-65-a-call-that-posts-to-a-teams-channel-s-messages.json` | `brain/shared/contracts/broker/golden/refuse-65-a-call-that-posts-to-a-teams-channel-s-messages.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-66-a-call-that-adds-a-gmail-forwarding-address.json` | `brain/shared/contracts/broker/golden/refuse-66-a-call-that-adds-a-gmail-forwarding-address.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-67-a-call-that-turns-on-gmail-auto-forwarding.json` | `brain/shared/contracts/broker/golden/refuse-67-a-call-that-turns-on-gmail-auto-forwarding.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-68-a-call-that-writes-an-outlook-inbox-rule.json` | `brain/shared/contracts/broker/golden/refuse-68-a-call-that-writes-an-outlook-inbox-rule.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-69-the-calendars-readwrite-scope-an-event-written-with-attendees-mails-th.json` | `brain/shared/contracts/broker/golden/refuse-69-the-calendars-readwrite-scope-an-event-written-with-attendees-mails-th.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-70-the-google-calendar-events-scope-an-event-written-with-attendees-mails.json` | `brain/shared/contracts/broker/golden/refuse-70-the-google-calendar-events-scope-an-event-written-with-attendees-mails.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-71-a-graph-event-accept-call-it-mails-the-organizer-or-attendees.json` | `brain/shared/contracts/broker/golden/refuse-71-a-graph-event-accept-call-it-mails-the-organizer-or-attendees.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-72-a-graph-event-decline-call-it-mails-the-organizer-or-attendees.json` | `brain/shared/contracts/broker/golden/refuse-72-a-graph-event-decline-call-it-mails-the-organizer-or-attendees.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-73-a-graph-event-tentativelyaccept-call-it-mails-the-organizer-or-attende.json` | `brain/shared/contracts/broker/golden/refuse-73-a-graph-event-tentativelyaccept-call-it-mails-the-organizer-or-attende.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-74-a-graph-event-cancel-call-it-mails-the-organizer-or-attendees.json` | `brain/shared/contracts/broker/golden/refuse-74-a-graph-event-cancel-call-it-mails-the-organizer-or-attendees.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-75-a-graph-event-forward-call-it-mails-the-organizer-or-attendees.json` | `brain/shared/contracts/broker/golden/refuse-75-a-graph-event-forward-call-it-mails-the-organizer-or-attendees.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-76-a-call-argument-named-sendupdates-the-service-would-mail-attendees.json` | `brain/shared/contracts/broker/golden/refuse-76-a-call-argument-named-sendupdates-the-service-would-mail-attendees.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-77-a-fixed-sendnotifications-value.json` | `brain/shared/contracts/broker/golden/refuse-77-a-fixed-sendnotifications-value.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-78-a-call-path-that-climbs-out-of-its-api-with-segments-calendar-reaching.json` | `brain/shared/contracts/broker/golden/refuse-78-a-call-path-that-climbs-out-of-its-api-with-segments-calendar-reaching.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-79-a-call-path-with-a-segment.json` | `brain/shared/contracts/broker/golden/refuse-79-a-call-path-with-a-segment.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-80-a-call-path-that-ends-in-a-segment.json` | `brain/shared/contracts/broker/golden/refuse-80-a-call-path-that-ends-in-a-segment.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-81-a-relay-request-made-for-an-automation.json` | `brain/shared/contracts/broker/golden/refuse-81-a-relay-request-made-for-an-automation.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-82-a-fixed-header-that-carries-a-key.json` | `brain/shared/contracts/broker/golden/refuse-82-a-fixed-header-that-carries-a-key.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-82-a-kept-field-with-two-dollars-at-the-start-of-a-segment.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-83-a-kept-field-with-a-dollar-inside-a-segment.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-83-fixed-headers-on-a-person-s-connection.json` | `brain/shared/contracts/broker/golden/refuse-83-fixed-headers-on-a-person-s-connection.json` |
| `brain/shared/contracts/broker.v1/golden/refuse-84-a-kept-field-that-is-a-dollar-alone.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/broker.v1/golden/refuse-85-a-kept-field-that-starts-with-a-dot.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/credential-broker.v1/README.md` | `broker/contracts/credential-broker.v1/README.md` |
| `brain/shared/contracts/credential-broker.v1/assertion.py` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/credential-broker.v1/credential-broker.schema.json` | `broker/contracts/credential-broker.v1/credential-broker.schema.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AccountReadRequest.calendar.json` | `broker/contracts/credential-broker.v1/golden/AccountReadRequest.calendar.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AccountReadRequest.gmail-search.json` | `broker/contracts/credential-broker.v1/golden/AccountReadRequest.gmail-search.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AccountReadResponse.calendar-events.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.calendar-events.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-search.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-search.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-thread-draft.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-thread-draft.json` |
| `brain/shared/contracts/credential-broker.v1/golden/ActionPreferences.narrowed.json` | `broker/contracts/credential-broker.v1/golden/ActionPreferences.narrowed.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Assertion.agent.json` | `broker/contracts/credential-broker.v1/golden/Assertion.agent.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Assertion.human.json` | `broker/contracts/credential-broker.v1/golden/Assertion.human.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AuthorizeRequest.calendar-write.json` | `broker/contracts/credential-broker.v1/golden/AuthorizeRequest.calendar-write.json` |
| `brain/shared/contracts/credential-broker.v1/golden/AuthorizeResponse.google.json` | `broker/contracts/credential-broker.v1/golden/AuthorizeResponse.google.json` |
| `brain/shared/contracts/credential-broker.v1/golden/BotAccountRequest.list.json` | `broker/contracts/credential-broker.v1/golden/BotAccountRequest.list.json` |
| `brain/shared/contracts/credential-broker.v1/golden/BotAccountRequest.put.json` | `broker/contracts/credential-broker.v1/golden/BotAccountRequest.put.json` |
| `brain/shared/contracts/credential-broker.v1/golden/BotAccountResponse.get.json` | `broker/contracts/credential-broker.v1/golden/BotAccountResponse.get.json` |
| `brain/shared/contracts/credential-broker.v1/golden/BotAccountResponse.list.json` | `broker/contracts/credential-broker.v1/golden/BotAccountResponse.list.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarChangesRequest.first.json` | `broker/contracts/credential-broker.v1/golden/CalendarChangesRequest.first.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarChangesResponse.first.json` | `broker/contracts/credential-broker.v1/golden/CalendarChangesResponse.first.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarEventRequest.cancel.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventRequest.cancel.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarEventRequest.create.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventRequest.create.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarEventResponse.created.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventResponse.created.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CalendarEventResponse.permission-required.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventResponse.permission-required.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CallbackResponse.connected.json` | `broker/contracts/credential-broker.v1/golden/CallbackResponse.connected.json` |
| `brain/shared/contracts/credential-broker.v1/golden/ConnectionList.mixed.json` | `broker/contracts/credential-broker.v1/golden/ConnectionList.mixed.json` |
| `brain/shared/contracts/credential-broker.v1/golden/ConnectionState.awaiting-user.json` | `broker/contracts/credential-broker.v1/golden/ConnectionState.awaiting-user.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CustomCallRequest.send.json` | `broker/contracts/credential-broker.v1/golden/CustomCallRequest.send.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CustomCallResponse.ok.json` | `broker/contracts/credential-broker.v1/golden/CustomCallResponse.ok.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CustomSecretRequest.human-endpoint.json` | `broker/contracts/credential-broker.v1/golden/CustomSecretRequest.human-endpoint.json` |
| `brain/shared/contracts/credential-broker.v1/golden/CustomSecretRequest.prepared-first-save.json` | `broker/contracts/credential-broker.v1/golden/CustomSecretRequest.prepared-first-save.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Error.reconnect-required.json` | `broker/contracts/credential-broker.v1/golden/Error.reconnect-required.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Error.refused.json` | `broker/contracts/credential-broker.v1/golden/Error.refused.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Error.sensor-grant-required.json` | `broker/contracts/credential-broker.v1/golden/Error.sensor-grant-required.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Error.store-unavailable.json` | `broker/contracts/credential-broker.v1/golden/Error.store-unavailable.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GitSecretRequest.get.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.get.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GitSecretRequest.migrate.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.migrate.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GitSecretRequest.put.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.put.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GitSecretResponse.found.json` | `broker/contracts/credential-broker.v1/golden/GitSecretResponse.found.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GitSecretResponse.tombstone.json` | `broker/contracts/credential-broker.v1/golden/GitSecretResponse.tombstone.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftRequest.reply.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftRequest.reply.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftRequest.thread-reply.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftRequest.thread-reply.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftResponse.created.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.created.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftResponse.permission-required.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.permission-required.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftResponse.updated.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.updated.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.person-draft.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.person-draft.json` |
| `brain/shared/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.update.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.update.json` |
| `brain/shared/contracts/credential-broker.v1/golden/Health.local.json` | `broker/contracts/credential-broker.v1/golden/Health.local.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookAccepted.ok.json` | `broker/contracts/credential-broker.v1/golden/HookAccepted.ok.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookCreateRequest.stripe.json` | `broker/contracts/credential-broker.v1/golden/HookCreateRequest.stripe.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookCreateRequest.token.json` | `broker/contracts/credential-broker.v1/golden/HookCreateRequest.token.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookCreateRequest.vexa-generated.json` | `broker/contracts/credential-broker.v1/golden/HookCreateRequest.vexa-generated.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookCreateResponse.generated.json` | `broker/contracts/credential-broker.v1/golden/HookCreateResponse.generated.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookCreateResponse.stripe.json` | `broker/contracts/credential-broker.v1/golden/HookCreateResponse.stripe.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookEventsRequest.first.json` | `broker/contracts/credential-broker.v1/golden/HookEventsRequest.first.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookEventsRequest.next.json` | `broker/contracts/credential-broker.v1/golden/HookEventsRequest.next.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookEventsResponse.empty.json` | `broker/contracts/credential-broker.v1/golden/HookEventsResponse.empty.json` |
| `brain/shared/contracts/credential-broker.v1/golden/HookEventsResponse.page.json` | `broker/contracts/credential-broker.v1/golden/HookEventsResponse.page.json` |
| `brain/shared/contracts/credential-broker.v1/golden/MailCredentialRequest.smtp.json` | `broker/contracts/credential-broker.v1/golden/MailCredentialRequest.smtp.json` |
| `brain/shared/contracts/credential-broker.v1/golden/MailCredentialResponse.found.json` | `broker/contracts/credential-broker.v1/golden/MailCredentialResponse.found.json` |
| `brain/shared/contracts/credential-broker.v1/golden/OAuthApplicationRequest.endpoint-host.json` | `broker/contracts/credential-broker.v1/golden/OAuthApplicationRequest.endpoint-host.json` |
| `brain/shared/contracts/credential-broker.v1/golden/OAuthApplicationRequest.first-save.json` | `broker/contracts/credential-broker.v1/golden/OAuthApplicationRequest.first-save.json` |
| `brain/shared/contracts/credential-broker.v1/golden/PrepareRequest.oauth.json` | `broker/contracts/credential-broker.v1/golden/PrepareRequest.oauth.json` |
| `brain/shared/contracts/credential-broker.v1/golden/PrepareRequest.telegram.json` | `broker/contracts/credential-broker.v1/golden/PrepareRequest.telegram.json` |
| `brain/shared/contracts/credential-broker.v1/golden/PrepareResponse.oauth.json` | `broker/contracts/credential-broker.v1/golden/PrepareResponse.oauth.json` |
| `brain/shared/contracts/credential-broker.v1/golden/README.md` | `broker/contracts/credential-broker.v1/golden/README.md` |
| `brain/shared/contracts/credential-broker.v1/golden/Readiness.unavailable.json` | `broker/contracts/credential-broker.v1/golden/Readiness.unavailable.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SensorGrant.active.json` | `broker/contracts/credential-broker.v1/golden/SensorGrant.active.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SensorGrantList.upgrade-and-revoked.json` | `broker/contracts/credential-broker.v1/golden/SensorGrantList.upgrade-and-revoked.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SensorGrantRequest.default.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/credential-broker.v1/golden/SetupRequest.custom-secret.json` | `broker/contracts/credential-broker.v1/golden/SetupRequest.custom-secret.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SetupRequest.gmail.json` | `broker/contracts/credential-broker.v1/golden/SetupRequest.gmail.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignalsModelKeyRequest.openrouter.json` | `broker/contracts/credential-broker.v1/golden/SignalsModelKeyRequest.openrouter.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignalsModelKeyResponse.found.json` | `broker/contracts/credential-broker.v1/golden/SignalsModelKeyResponse.found.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.agent-list.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.agent-list.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.bots-list.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.bots-list.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.git-put.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.git-put.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.human-setup.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.human-setup.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.sensors-calendar.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.sensors-calendar.json` |
| `brain/shared/contracts/credential-broker.v1/golden/SignedAssertionVector.signals-model-key.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.signals-model-key.json` |
| `brain/shared/contracts/credential-broker.v1/validate.mjs` | `broker/contracts/credential-broker.v1/validate.mjs` |
| `brain/shared/contracts/guard.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/held-connections.v1/` | `broker/contracts/held-connections.v1/` |
| `brain/shared/contracts/kind.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/limits.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/mapping.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/predicate.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/record.v1/README.md` | `brain/shared/contracts/fact/README.md` |
| `brain/shared/contracts/record.v1/golden/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/record.v1/record.schema.json` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/sql.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/toolstep.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/contracts/worker.v1/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/Dockerfile` | `brain/shared/deploy/images/Dockerfile` |
| `brain/shared/deploy/SCHEMA_PENDING` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/SCHEMA_SEQ` | `brain/core/sql/create/upgrades/ledger` |
| `brain/shared/deploy/SCHEMA_SQL` | `brain/core/sql/create/upgrades/ledger` |
| `brain/shared/deploy/bin/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/codegate` | `brain/shared/checks/own-code-only` |
| `brain/shared/deploy/bin/contractcode` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/contractgoldens` | `brain/shared/checks/examples` |
| `brain/shared/deploy/bin/coremin` | `brain/shared/checks/core-names-none` |
| `brain/shared/deploy/bin/entry` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/livepkgs.py` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/loadloop.py` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/migrate` | `brain/shared/deploy/run/start` |
| `brain/shared/deploy/bin/nightly` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/number-step` | `brain/core/sql/create/upgrades/new-step` |
| `brain/shared/deploy/bin/pkgkeys` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/quality` | `brain/shared/checks/mistakes` |
| `brain/shared/deploy/bin/redrule` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/schemadigest` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/seal` | `brain/shared/checks/sealed` |
| `brain/shared/deploy/bin/sqlguard` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/bin/verify` | `brain/shared/deploy/run/verify` |
| `brain/shared/deploy/capcheck.py` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/chart/.helmignore` | `brain/shared/deploy/helm/charts/brain/.helmignore` |
| `brain/shared/deploy/chart/Chart.yaml` | `brain/shared/deploy/helm/charts/brain/Chart.yaml` |
| `brain/shared/deploy/chart/README.md` | `brain/shared/deploy/helm/charts/brain/README.md` |
| `brain/shared/deploy/chart/templates/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/chart/templates/_helpers.tpl` | `brain/shared/deploy/helm/charts/brain/templates/_helpers.tpl` |
| `brain/shared/deploy/chart/templates/api.yaml` | `brain/shared/deploy/helm/charts/brain/templates/api.yaml` |
| `brain/shared/deploy/chart/templates/broker.yaml` | `brain/shared/deploy/helm/charts/brain/templates/broker.yaml` |
| `brain/shared/deploy/chart/templates/edge.yaml` | `brain/shared/deploy/helm/charts/brain/templates/edge.yaml` |
| `brain/shared/deploy/chart/templates/migrate.yaml` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/chart/templates/networkpolicy.yaml` | `brain/shared/deploy/helm/charts/brain/templates/networkpolicy.yaml` |
| `brain/shared/deploy/chart/templates/pooler.yaml` | `brain/shared/deploy/helm/charts/brain/templates/pooler.yaml` |
| `brain/shared/deploy/chart/templates/priority.yaml` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/chart/templates/verify.yaml` | `brain/shared/deploy/helm/charts/brain/templates/verify.yaml` |
| `brain/shared/deploy/chart/templates/worker.yaml` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/chart/values.yaml` | `brain/shared/deploy/helm/charts/brain/values.yaml` |
| `brain/shared/deploy/connstandcheck.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/edge/Dockerfile` | `brain/edge/image` |
| `brain/shared/deploy/edge/README.md` | `brain/edge/README.md` |
| `brain/shared/deploy/imagecheck.sh` | `brain/shared/deploy/proofs/imagecheck.sh` |
| `brain/shared/deploy/migrations/.keep` | `brain/core/api/__init__.py` |
| `brain/shared/deploy/migrations/10.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/100.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/101.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/102.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/103.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/104.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/105.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/106.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/107.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/108.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/109.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/11.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/110.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/111.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/112.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/113.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/114.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/115.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/12.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/13.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/14.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/15.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/16.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/17.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/18.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/19.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/2.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/20.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/21.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/22.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/23.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/24.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/25.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/26.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/27.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/28.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/29.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/3.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/30.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/31.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/32.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/33.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/34.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/35.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/36.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/37.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/38.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/39.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/4.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/40.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/41.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/42.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/43.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/44.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/45.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/46.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/47.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/48.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/49.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/5.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/50.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/51.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/52.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/53.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/54.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/55.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/56.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/57.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/58.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/59.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/6.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/60.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/61.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/62.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/63.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/64.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/65.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/66.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/67.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/68.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/69.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/7.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/70.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/71.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/71.undo.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/72.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/73.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/74.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/75.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/76.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/77.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/78.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/79.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/8.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/80.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/81.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/82.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/83.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/84.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/85.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/86.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/87.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/88.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/89.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/9.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/90.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/91.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/92.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/93.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/94.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/95.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/96.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/97.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/98.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/99.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/migrations/parked/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/nsucheck.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/ops.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/pending-step.sql` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/pitrproof.sh` | `brain/shared/deploy/run/restore` |
| `brain/shared/deploy/plantproof.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/pooler/Dockerfile` | `brain/shared/deploy/images/pooler/Dockerfile` |
| `brain/shared/deploy/pooler/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/postgres-local.yaml` | `brain/shared/deploy/proofs/postgres-local.yaml` |
| `brain/shared/deploy/presscheck.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/prove.sh` | `brain/shared/deploy/proofs/chart.sh` |
| `brain/shared/deploy/quality.txt` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/seal/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/signin/README.md` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/sql/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/stepup/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/test/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/upgradeproof.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/deploy/workercheck.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/fixtures/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/stand/fixture.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/stand/go.sh` | left: a leftover of the Brain's earlier layout |
| `brain/shared/stand/lib/` | left: a leftover of the Brain's earlier layout |
| `brain/shared/stand/stand.sh` | left: a leftover of the Brain's earlier layout |
| `clients/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `clients/claude-plugin/` | `meetings/clients/claude-plugin/` |
| `clients/terminal/.dockerignore` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/.gitignore` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/DECISIONS.md` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/Dockerfile` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/README.md` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/config.v1.json` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/docs/` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/next.config.ts` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/no-image-backend/` | `meetings/clients/dashboard/no-image-backend/` |
| `clients/terminal/osv-scanner.toml` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/package-lock.json` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/package.json` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/postcss.config.mjs` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/public/` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/scripts/` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/server.mjs` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/src/` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/tsconfig.json` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/vendor/` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/vitest.config.ts` | left: the terminal client, which left; the dashboard is the web client |
| `clients/terminal/vitest.setup.ts` | left: the terminal client, which left; the dashboard is the web client |
| `core/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/account/` | `meetings/gateway/account/` |
| `core/agent/README.md` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/README.md` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/__init__.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/blocks.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/credential-broker.v1/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/contracts/credential-broker.v1/assertion.py` | `broker/contracts/credential-broker.v1/assertion.py` |
| `core/agent/contracts/credential-broker.v1/credential-broker.schema.json` | `broker/contracts/credential-broker.v1/credential-broker.schema.json` |
| `core/agent/contracts/credential-broker.v1/golden/AccountReadRequest.calendar.json` | `broker/contracts/credential-broker.v1/golden/AccountReadRequest.calendar.json` |
| `core/agent/contracts/credential-broker.v1/golden/AccountReadRequest.gmail-search.json` | `broker/contracts/credential-broker.v1/golden/AccountReadRequest.gmail-search.json` |
| `core/agent/contracts/credential-broker.v1/golden/AccountReadResponse.calendar-events.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.calendar-events.json` |
| `core/agent/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-search.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-search.json` |
| `core/agent/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-thread-draft.json` | `broker/contracts/credential-broker.v1/golden/AccountReadResponse.gmail-thread-draft.json` |
| `core/agent/contracts/credential-broker.v1/golden/ActionPreferences.narrowed.json` | `broker/contracts/credential-broker.v1/golden/ActionPreferences.narrowed.json` |
| `core/agent/contracts/credential-broker.v1/golden/Assertion.agent.json` | `broker/contracts/credential-broker.v1/golden/Assertion.agent.json` |
| `core/agent/contracts/credential-broker.v1/golden/Assertion.human.json` | `broker/contracts/credential-broker.v1/golden/Assertion.human.json` |
| `core/agent/contracts/credential-broker.v1/golden/AuthorizeRequest.calendar-write.json` | `broker/contracts/credential-broker.v1/golden/AuthorizeRequest.calendar-write.json` |
| `core/agent/contracts/credential-broker.v1/golden/AuthorizeResponse.google.json` | `broker/contracts/credential-broker.v1/golden/AuthorizeResponse.google.json` |
| `core/agent/contracts/credential-broker.v1/golden/BotAccountRequest.list.json` | `broker/contracts/credential-broker.v1/golden/BotAccountRequest.list.json` |
| `core/agent/contracts/credential-broker.v1/golden/BotAccountRequest.put.json` | `broker/contracts/credential-broker.v1/golden/BotAccountRequest.put.json` |
| `core/agent/contracts/credential-broker.v1/golden/BotAccountRequest.writeback.json` | `broker/contracts/credential-broker.v1/golden/BotAccountRequest.writeback.json` |
| `core/agent/contracts/credential-broker.v1/golden/BotAccountResponse.get.json` | `broker/contracts/credential-broker.v1/golden/BotAccountResponse.get.json` |
| `core/agent/contracts/credential-broker.v1/golden/BotAccountResponse.list.json` | `broker/contracts/credential-broker.v1/golden/BotAccountResponse.list.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarChangesRequest.first.json` | `broker/contracts/credential-broker.v1/golden/CalendarChangesRequest.first.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarChangesResponse.first.json` | `broker/contracts/credential-broker.v1/golden/CalendarChangesResponse.first.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarEventRequest.cancel.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventRequest.cancel.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarEventRequest.create.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventRequest.create.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarEventResponse.created.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventResponse.created.json` |
| `core/agent/contracts/credential-broker.v1/golden/CalendarEventResponse.permission-required.json` | `broker/contracts/credential-broker.v1/golden/CalendarEventResponse.permission-required.json` |
| `core/agent/contracts/credential-broker.v1/golden/CallbackResponse.connected.json` | `broker/contracts/credential-broker.v1/golden/CallbackResponse.connected.json` |
| `core/agent/contracts/credential-broker.v1/golden/ConnectionList.mixed.json` | `broker/contracts/credential-broker.v1/golden/ConnectionList.mixed.json` |
| `core/agent/contracts/credential-broker.v1/golden/ConnectionState.awaiting-user.json` | `broker/contracts/credential-broker.v1/golden/ConnectionState.awaiting-user.json` |
| `core/agent/contracts/credential-broker.v1/golden/CustomCallRequest.send.json` | `broker/contracts/credential-broker.v1/golden/CustomCallRequest.send.json` |
| `core/agent/contracts/credential-broker.v1/golden/CustomCallResponse.ok.json` | `broker/contracts/credential-broker.v1/golden/CustomCallResponse.ok.json` |
| `core/agent/contracts/credential-broker.v1/golden/CustomSecretRequest.human-endpoint.json` | `broker/contracts/credential-broker.v1/golden/CustomSecretRequest.human-endpoint.json` |
| `core/agent/contracts/credential-broker.v1/golden/CustomSecretRequest.prepared-first-save.json` | `broker/contracts/credential-broker.v1/golden/CustomSecretRequest.prepared-first-save.json` |
| `core/agent/contracts/credential-broker.v1/golden/DefaultCredentialRequest.set.json` | `broker/contracts/credential-broker.v1/golden/DefaultCredentialRequest.set.json` |
| `core/agent/contracts/credential-broker.v1/golden/Error.reconnect-required.json` | `broker/contracts/credential-broker.v1/golden/Error.reconnect-required.json` |
| `core/agent/contracts/credential-broker.v1/golden/Error.refused.json` | `broker/contracts/credential-broker.v1/golden/Error.refused.json` |
| `core/agent/contracts/credential-broker.v1/golden/Error.sensor-grant-required.json` | `broker/contracts/credential-broker.v1/golden/Error.sensor-grant-required.json` |
| `core/agent/contracts/credential-broker.v1/golden/Error.store-unavailable.json` | `broker/contracts/credential-broker.v1/golden/Error.store-unavailable.json` |
| `core/agent/contracts/credential-broker.v1/golden/GitSecretRequest.get.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.get.json` |
| `core/agent/contracts/credential-broker.v1/golden/GitSecretRequest.migrate.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.migrate.json` |
| `core/agent/contracts/credential-broker.v1/golden/GitSecretRequest.put.json` | `broker/contracts/credential-broker.v1/golden/GitSecretRequest.put.json` |
| `core/agent/contracts/credential-broker.v1/golden/GitSecretResponse.found.json` | `broker/contracts/credential-broker.v1/golden/GitSecretResponse.found.json` |
| `core/agent/contracts/credential-broker.v1/golden/GitSecretResponse.tombstone.json` | `broker/contracts/credential-broker.v1/golden/GitSecretResponse.tombstone.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftRequest.reply.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftRequest.reply.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftRequest.thread-reply.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftRequest.thread-reply.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftResponse.created.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.created.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftResponse.permission-required.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.permission-required.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftResponse.updated.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftResponse.updated.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.person-draft.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.person-draft.json` |
| `core/agent/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.update.json` | `broker/contracts/credential-broker.v1/golden/GmailDraftUpdateRequest.update.json` |
| `core/agent/contracts/credential-broker.v1/golden/Health.local.json` | `broker/contracts/credential-broker.v1/golden/Health.local.json` |
| `core/agent/contracts/credential-broker.v1/golden/MailCredentialRequest.smtp.json` | `broker/contracts/credential-broker.v1/golden/MailCredentialRequest.smtp.json` |
| `core/agent/contracts/credential-broker.v1/golden/MailCredentialResponse.found.json` | `broker/contracts/credential-broker.v1/golden/MailCredentialResponse.found.json` |
| `core/agent/contracts/credential-broker.v1/golden/OAuthApplicationRequest.endpoint-host.json` | `broker/contracts/credential-broker.v1/golden/OAuthApplicationRequest.endpoint-host.json` |
| `core/agent/contracts/credential-broker.v1/golden/OAuthApplicationRequest.first-save.json` | `broker/contracts/credential-broker.v1/golden/OAuthApplicationRequest.first-save.json` |
| `core/agent/contracts/credential-broker.v1/golden/PrepareRequest.oauth.json` | `broker/contracts/credential-broker.v1/golden/PrepareRequest.oauth.json` |
| `core/agent/contracts/credential-broker.v1/golden/PrepareRequest.telegram.json` | `broker/contracts/credential-broker.v1/golden/PrepareRequest.telegram.json` |
| `core/agent/contracts/credential-broker.v1/golden/PrepareResponse.oauth.json` | `broker/contracts/credential-broker.v1/golden/PrepareResponse.oauth.json` |
| `core/agent/contracts/credential-broker.v1/golden/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/contracts/credential-broker.v1/golden/Readiness.unavailable.json` | `broker/contracts/credential-broker.v1/golden/Readiness.unavailable.json` |
| `core/agent/contracts/credential-broker.v1/golden/SensorGrant.active.json` | `broker/contracts/credential-broker.v1/golden/SensorGrant.active.json` |
| `core/agent/contracts/credential-broker.v1/golden/SensorGrantList.upgrade-and-revoked.json` | `broker/contracts/credential-broker.v1/golden/SensorGrantList.upgrade-and-revoked.json` |
| `core/agent/contracts/credential-broker.v1/golden/SensorGrantRequest.default.json` | `broker/contracts/credential-broker.v1/golden/SensorGrantRequest.default.json` |
| `core/agent/contracts/credential-broker.v1/golden/SetupRequest.custom-secret.json` | `broker/contracts/credential-broker.v1/golden/SetupRequest.custom-secret.json` |
| `core/agent/contracts/credential-broker.v1/golden/SetupRequest.gmail.json` | `broker/contracts/credential-broker.v1/golden/SetupRequest.gmail.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignalsModelKeyRequest.openrouter.json` | `broker/contracts/credential-broker.v1/golden/SignalsModelKeyRequest.openrouter.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignalsModelKeyResponse.found.json` | `broker/contracts/credential-broker.v1/golden/SignalsModelKeyResponse.found.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.agent-list.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.agent-list.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.bots-list.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.bots-list.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.git-put.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.git-put.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.human-setup.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.human-setup.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.sensors-calendar.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.sensors-calendar.json` |
| `core/agent/contracts/credential-broker.v1/golden/SignedAssertionVector.signals-model-key.json` | `broker/contracts/credential-broker.v1/golden/SignedAssertionVector.signals-model-key.json` |
| `core/agent/contracts/credential-broker.v1/validate.mjs` | `broker/contracts/credential-broker.v1/validate.mjs` |
| `core/agent/contracts/desktop.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/event.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/home-card.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/home-customer.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/invoke.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/loader.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/models.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/proactive-card.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/routine.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/task.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/tool.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/contracts/unit.v1/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/control_plane/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/eval/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/llm/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/mcp.tools.v1.json` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/mcp.tools.v1.openapi.json` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/pyproject.toml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/routes.v1.json` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/services/README.md` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/services/agent-api/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/services/credential-broker/.dockerignore` | left: what nothing in 1.0 calls: Gmail drafts, calendar changes, Git, mail and signal keys kept for services that left |
| `core/agent/services/credential-broker/Dockerfile` | `broker/Dockerfile` |
| `core/agent/services/credential-broker/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/services/credential-broker/pyproject.toml` | `broker/pyproject.toml` |
| `core/agent/services/credential-broker/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/services/credential-broker/src/credential_broker/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/services/credential-broker/src/credential_broker/__init__.py` | `broker/vexa_broker/__init__.py` |
| `core/agent/services/credential-broker/src/credential_broker/action_policy.py` | `broker/vexa_broker/own_caller/action_policy.py` |
| `core/agent/services/credential-broker/src/credential_broker/app.py` | `broker/vexa_broker/app.py` |
| `core/agent/services/credential-broker/src/credential_broker/assertion.py` | `broker/vexa_broker/door/assertion.py` |
| `core/agent/services/credential-broker/src/credential_broker/broker.py` | `broker/vexa_broker/broker.py` |
| `core/agent/services/credential-broker/src/credential_broker/calendar_changes.py` | `broker/vexa_broker/own_caller/calendar_events.py` |
| `core/agent/services/credential-broker/src/credential_broker/calendar_sync.py` | `broker/vexa_broker/google/calendar_sync.py` |
| `core/agent/services/credential-broker/src/credential_broker/config.v1.json` | `broker/vexa_broker/config.v1.json` |
| `core/agent/services/credential-broker/src/credential_broker/config_preflight.py` | `meetings/shared/library/vexa_shared/settings_check/` |
| `core/agent/services/credential-broker/src/credential_broker/connection_setup.py` | left: what nothing in 1.0 calls: Gmail drafts, calendar changes, Git, mail and signal keys kept for services that left |
| `core/agent/services/credential-broker/src/credential_broker/faults.py` | `broker/vexa_broker/outside/faults.py` |
| `core/agent/services/credential-broker/src/credential_broker/identity_token.py` | `broker/vexa_broker/door/identity_token.py` |
| `core/agent/services/credential-broker/src/credential_broker/import_git_legacy.py` | `broker/vexa_broker/own_caller/import_git_legacy.py` |
| `core/agent/services/credential-broker/src/credential_broker/mail_secret.py` | `broker/vexa_broker/own_caller/mail_secret.py` |
| `core/agent/services/credential-broker/src/credential_broker/main.py` | `broker/vexa_broker/main.py` |
| `core/agent/services/credential-broker/src/credential_broker/metadata.py` | `broker/vexa_broker/store/metadata.py` |
| `core/agent/services/credential-broker/src/credential_broker/models.py` | `broker/vexa_broker/own_caller/models.py` |
| `core/agent/services/credential-broker/src/credential_broker/obs.py` | `broker/vexa_broker/obs.py` |
| `core/agent/services/credential-broker/src/credential_broker/provider_base.py` | `broker/vexa_broker/google/provider_base.py` |
| `core/agent/services/credential-broker/src/credential_broker/providers.py` | `broker/vexa_broker/google/providers.py` |
| `core/agent/services/credential-broker/src/credential_broker/reasons.py` | `broker/vexa_broker/door/refusals.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_bots.py` | `broker/vexa_broker/bots/accounts.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_connections.py` | `broker/vexa_broker/connect/accounts.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_defaults.py` | `broker/vexa_broker/bots/defaults.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_git.py` | `broker/vexa_broker/own_caller/routes_git.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_mail.py` | `broker/vexa_broker/own_caller/routes_mail.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_sensors.py` | `broker/vexa_broker/google/routes_sensors.py` |
| `core/agent/services/credential-broker/src/credential_broker/routes_signals.py` | left: what nothing in 1.0 calls: Gmail drafts, calendar changes, Git, mail and signal keys kept for services that left |
| `core/agent/services/credential-broker/src/credential_broker/secret_service.py` | `broker/vexa_broker/own_caller/secret_service.py` |
| `core/agent/services/credential-broker/src/credential_broker/sensor_grants.py` | `broker/vexa_broker/connections/sensor_grants.py` |
| `core/agent/services/credential-broker/src/credential_broker/service_oauth.py` | `broker/vexa_broker/own_caller/service_oauth.py` |
| `core/agent/services/credential-broker/src/credential_broker/settings.py` | `broker/vexa_broker/settings.py` |
| `core/agent/services/credential-broker/src/credential_broker/setup_schema.py` | `broker/vexa_broker/own_caller/setup_schema.py` |
| `core/agent/services/credential-broker/src/credential_broker/signals_key.py` | left: what nothing in 1.0 calls: Gmail drafts, calendar changes, Git, mail and signal keys kept for services that left |
| `core/agent/services/credential-broker/src/credential_broker/ssrf.py` | `broker/vexa_broker/outside/address.py` |
| `core/agent/services/credential-broker/src/credential_broker/store.py` | `broker/vexa_broker/store/encrypted_file.py` |
| `core/agent/services/credential-broker/tests/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/services/credential-broker/tests/conftest.py` | `broker/tests/own_caller/conftest.py` |
| `core/agent/services/credential-broker/tests/test_access_git_legacy_import.py` | `broker/tests/own_caller/test_access_git_legacy_import.py` |
| `core/agent/services/credential-broker/tests/test_account_reads.py` | `broker/tests/own_caller/test_account_reads.py` |
| `core/agent/services/credential-broker/tests/test_assertion.py` | `broker/tests/own_caller/test_assertion.py` |
| `core/agent/services/credential-broker/tests/test_bot_accounts.py` | `broker/tests/own_caller/test_bot_accounts.py` |
| `core/agent/services/credential-broker/tests/test_calendar_changes.py` | `broker/tests/own_caller/test_calendar_changes.py` |
| `core/agent/services/credential-broker/tests/test_config.py` | `broker/tests/own_caller/test_config.py` |
| `core/agent/services/credential-broker/tests/test_connection_reliability.py` | `broker/tests/own_caller/test_connection_reliability.py` |
| `core/agent/services/credential-broker/tests/test_connection_setup.py` | `broker/tests/own_caller/test_connection_setup.py` |
| `core/agent/services/credential-broker/tests/test_contract_conformance.py` | `broker/tests/own_caller/test_contract_conformance.py` |
| `core/agent/services/credential-broker/tests/test_default_credential.py` | `broker/tests/own_caller/test_default_credential.py` |
| `core/agent/services/credential-broker/tests/test_draft_visibility.py` | `broker/tests/own_caller/test_draft_visibility.py` |
| `core/agent/services/credential-broker/tests/test_drafts.py` | `broker/tests/own_caller/test_drafts.py` |
| `core/agent/services/credential-broker/tests/test_endpoint_host_confirmation.py` | `broker/tests/own_caller/test_endpoint_host_confirmation.py` |
| `core/agent/services/credential-broker/tests/test_error_reasons.py` | `broker/tests/own_caller/test_error_reasons.py` |
| `core/agent/services/credential-broker/tests/test_forwarded_identity.py` | `broker/tests/own_caller/test_forwarded_identity.py` |
| `core/agent/services/credential-broker/tests/test_git_identity.py` | `broker/tests/own_caller/test_git_identity.py` |
| `core/agent/services/credential-broker/tests/test_git_legacy_import.py` | `broker/tests/own_caller/test_git_legacy_import.py` |
| `core/agent/services/credential-broker/tests/test_git_storage.py` | `broker/tests/own_caller/test_git_storage.py` |
| `core/agent/services/credential-broker/tests/test_health.py` | `broker/tests/test_health.py` |
| `core/agent/services/credential-broker/tests/test_identity.py` | `broker/tests/own_caller/test_identity.py` |
| `core/agent/services/credential-broker/tests/test_mail_credential.py` | `broker/tests/own_caller/test_mail_credential.py` |
| `core/agent/services/credential-broker/tests/test_meeting_url.py` | `broker/tests/own_caller/test_meeting_url.py` |
| `core/agent/services/credential-broker/tests/test_metadata_schema_sealed.py` | `broker/tests/test_metadata_schema_sealed.py` |
| `core/agent/services/credential-broker/tests/test_owner_sealed.py` | `broker/tests/own_caller/test_owner_sealed.py` |
| `core/agent/services/credential-broker/tests/test_pending_setups.py` | `broker/tests/own_caller/test_pending_setups.py` |
| `core/agent/services/credential-broker/tests/test_prefix_scheme.py` | `broker/tests/own_caller/test_prefix_scheme.py` |
| `core/agent/services/credential-broker/tests/test_providers.py` | `broker/tests/own_caller/test_providers.py` |
| `core/agent/services/credential-broker/tests/test_retention.py` | `broker/tests/own_caller/test_retention.py` |
| `core/agent/services/credential-broker/tests/test_secret_service.py` | `broker/tests/own_caller/test_secret_service.py` |
| `core/agent/services/credential-broker/tests/test_sensor_calendar.py` | `broker/tests/own_caller/test_sensor_calendar.py` |
| `core/agent/services/credential-broker/tests/test_sensor_grants.py` | `broker/tests/own_caller/test_sensor_grants.py` |
| `core/agent/services/credential-broker/tests/test_service_oauth.py` | `broker/tests/own_caller/test_service_oauth.py` |
| `core/agent/services/credential-broker/tests/test_session_audit.py` | `broker/tests/own_caller/test_session_audit.py` |
| `core/agent/services/credential-broker/tests/test_setup_schema_contract.py` | `broker/tests/own_caller/test_setup_schema_contract.py` |
| `core/agent/services/credential-broker/tests/test_signals_model_key.py` | left: what nothing in 1.0 calls: Gmail drafts, calendar changes, Git, mail and signal keys kept for services that left |
| `core/agent/services/credential-broker/tests/test_store.py` | `broker/tests/test_store.py` |
| `core/agent/services/credential-broker/tests/test_store_readiness.py` | `broker/tests/own_caller/test_store_readiness.py` |
| `core/agent/services/credential-broker/tests/test_unwatched_regime.py` | `broker/tests/own_caller/test_unwatched_regime.py` |
| `core/agent/services/credential-broker/tests/test_upstream_faults.py` | `broker/tests/own_caller/test_upstream_faults.py` |
| `core/agent/services/credential-broker/tests/test_web_url.py` | `broker/tests/own_caller/test_web_url.py` |
| `core/agent/services/credential-broker/uv.lock` | `broker/uv.lock` |
| `core/agent/shared/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/tests/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/tools-seed/README.md` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/uv.lock` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/agent/worker/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/crm/` | left: the CRM, which left the repository |
| `core/flows/.gitignore` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Dockerfile` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Dockerfile.README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/HANDOFF.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Makefile` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/contracts/README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/contracts/event.v2/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/contracts/flows.v1/` | `meetings/shared/contracts/flows.v1/` |
| `core/flows/eval/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/mcp.tools.v1.json` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/pyproject.toml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/schema.sql` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/scripts/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/src/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/tests/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/uv.lock` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/witness/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/seam/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/seam/meeting-status-ws/` | `meetings/gateway/tests/meeting-status-ws/` |
| `core/signals/` | left: the transcript signals service, which left |
| `core/workspaces/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `deploy/README.md` | `meetings/shared/deploy/README.md` |
| `deploy/dogfood/` | left: a private test installation, not part of the product |
| `deploy/production/` | left: a recipe of an earlier flows image |
| `meetings/bot/mock/mock.test.ts` | `meetings/bot/mock/tests/mock.test.ts` |
| `meetings/bot/modules/buffer/src/local-agreement.test.ts` | `meetings/bot/modules/buffer/src/tests/local-agreement.test.ts` |
| `meetings/bot/modules/capture-codec/src/capture-v1-golden.test.ts` | `meetings/bot/modules/capture-codec/src/tests/capture-v1-golden.test.ts` |
| `meetings/bot/modules/capture-codec/src/recording-chunk.test.ts` | `meetings/bot/modules/capture-codec/src/tests/recording-chunk.test.ts` |
| `meetings/bot/modules/gmeet-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/gmeet-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/gmeet-capture/src/fixtures/` | `meetings/bot/modules/gmeet-capture/src/chat/tests/fixtures/` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-capture-v1.ts` | `meetings/bot/modules/gmeet-capture/src/capture.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-capture.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/capture.test.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-capture.ts` | `meetings/bot/modules/gmeet-capture/src/audio.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-channel-binder.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/naming.test.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-channel-binder.ts` | `meetings/bot/modules/gmeet-capture/src/naming.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-chat-locales.test.ts` | `meetings/bot/modules/gmeet-capture/src/chat/tests/locales.test.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-chat.test.ts` | `meetings/bot/modules/gmeet-capture/src/chat/tests/reader.test.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-chat.ts` | `meetings/bot/modules/gmeet-capture/src/chat/reader.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-speakers.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/speakers.test.ts` |
| `meetings/bot/modules/gmeet-capture/src/gmeet-speakers.ts` | `meetings/bot/modules/gmeet-capture/src/speakers.ts` |
| `meetings/bot/modules/gmeet-capture/src/pcm-capture.ts` | `meetings/bot/modules/gmeet-capture/src/pcm-worklet.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/capture-timeline.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/capture-timeline.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/confirm-loop.golden.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/confirm-loop.golden.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/count-channelswitch.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/count-channelswitch.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/counting-repeats.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/counting-repeats.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/fault-surfacing.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/fault-surfacing.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/gmeet-compatible-buffer.parity.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/gmeet-compatible-buffer.parity.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/gmeet-pipeline.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/gmeet-pipeline.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/hallucination-filter.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/tests/filter.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/hallucination-filter.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/filter.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/hard-cap-cut.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/hard-cap-cut.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/harvest-hallucinations.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/tests/harvest.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/harvest-hallucinations.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/harvest.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/input-gap-clock.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/input-gap-clock.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/language-window.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/language-window.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/never-lose.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/never-lose.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/noise-gate.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/noise-gate.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/pipeline-conformance.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/pipeline-conformance.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/pipeline-realstt.live.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/pipeline-realstt.live.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/reconfirm.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/reconfirm.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/silence-gate.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/silence-gate.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/slow-stt.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/slow-stt.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/speaker-streams.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/manager.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/stt-hol.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/stt-hol.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/stt-overload.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/stt-overload.test.ts` |
| `meetings/bot/modules/gmeet-pipeline/src/turn-close-flush.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/turn-close-flush.test.ts` |
| `meetings/bot/modules/jitsi-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/jitsi-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/jitsi-capture/src/jitsi-capture.test.ts` | `meetings/bot/modules/jitsi-capture/src/tests/` |
| `meetings/bot/modules/jitsi-capture/src/jitsi-chat.ts` | `meetings/bot/modules/jitsi-capture/src/chat/reader.ts` |
| `meetings/bot/modules/jitsi-capture/src/jitsi-speakers.ts` | `meetings/bot/modules/jitsi-capture/src/speakers.ts` |
| `meetings/bot/modules/join/Dockerfile.debug` | `meetings/bot/modules/join/debug/Dockerfile` |
| `meetings/bot/modules/join/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/join/scripts/debug-join.ts` | `meetings/bot/modules/join/debug/join.ts` |
| `meetings/bot/modules/join/scripts/debug-rate.sh` | `meetings/bot/modules/join/debug/rate.sh` |
| `meetings/bot/modules/join/scripts/docker-entrypoint.sh` | `meetings/bot/modules/join/debug/entrypoint.sh` |
| `meetings/bot/modules/join/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/join/src/__tests__/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/join/src/__tests__/defaultBotName.test.ts` | `meetings/bot/modules/join/src/tests/default-bot-name.test.ts` |
| `meetings/bot/modules/join/src/__tests__/localePin.test.ts` | `meetings/bot/modules/join/src/tests/locale-pin.test.ts` |
| `meetings/bot/modules/join/src/__tests__/sandboxFlags.test.ts` | `meetings/bot/modules/join/src/tests/browser-args.test.ts` |
| `meetings/bot/modules/join/src/__tests__/unknownPlatform.test.ts` | `meetings/bot/modules/join/src/tests/platforms.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/admission.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/admission.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/english-pin.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/english-pin.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/guest-name.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/guest-name.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/guest-step.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/guest-lobby.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/humanized/humanized.test.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/tests/humanized.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/humanized/humanizedInteraction.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/interactor.ts` |
| `meetings/bot/modules/join/src/googlemeet/humanized/mocapEngine.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/mocap-engine.ts` |
| `meetings/bot/modules/join/src/googlemeet/humanized/x11Input.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/x11-input.ts` |
| `meetings/bot/modules/join/src/googlemeet/join-cta.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/lobby-cta-scan.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/leave.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/leave.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/refusal.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/refusal.test.ts` |
| `meetings/bot/modules/join/src/googlemeet/selectors.ts` | `meetings/bot/modules/join/src/googlemeet/selectors/` |
| `meetings/bot/modules/join/src/googlemeet/session.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/signed-in-lobby.test.ts` |
| `meetings/bot/modules/join/src/jitsi/admission.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/admission.test.ts` |
| `meetings/bot/modules/join/src/jitsi/join.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/url.test.ts` |
| `meetings/bot/modules/join/src/jitsi/password.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/password.test.ts` |
| `meetings/bot/modules/join/src/msteams/admission.test.ts` | `meetings/bot/modules/join/src/msteams/tests/admission.test.ts` |
| `meetings/bot/modules/join/src/msteams/auth-redirect.test.ts` | `meetings/bot/modules/join/src/msteams/tests/auth-redirect.test.ts` |
| `meetings/bot/modules/join/src/msteams/join-passcode.test.ts` | `meetings/bot/modules/join/src/msteams/tests/join-passcode.test.ts` |
| `meetings/bot/modules/join/src/msteams/leave.test.ts` | `meetings/bot/modules/join/src/msteams/tests/leave.test.ts` |
| `meetings/bot/modules/join/src/msteams/modals.test.ts` | `meetings/bot/modules/join/src/msteams/tests/modals.test.ts` |
| `meetings/bot/modules/join/src/msteams/prejoin-blocked.test.ts` | `meetings/bot/modules/join/src/msteams/tests/prejoin-blocked.test.ts` |
| `meetings/bot/modules/join/src/msteams/removal.test.ts` | `meetings/bot/modules/join/src/msteams/tests/removal.test.ts` |
| `meetings/bot/modules/join/src/policy.test.ts` | `meetings/bot/modules/join/src/tests/policy.test.ts` |
| `meetings/bot/modules/join/src/shared/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/join/src/shared/selector-validity.test.ts` | `meetings/bot/modules/join/src/shared/tests/selector-validity.test.ts` |
| `meetings/bot/modules/join/src/shared/ui-locale.test.ts` | `meetings/bot/modules/join/src/shared/tests/ui-locale.test.ts` |
| `meetings/bot/modules/join/src/shared/url-redaction.test.ts` | `meetings/bot/modules/join/src/shared/tests/url-redaction.test.ts` |
| `meetings/bot/modules/join/src/zoom-sdk/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/join/src/zoom-sdk/index.ts` | `meetings/bot/modules/join/src/zoom-sdk/session.ts` |
| `meetings/bot/modules/join/src/zoom-sdk/join.test.ts` | `meetings/bot/modules/join/src/zoom-sdk/tests/session.test.ts` |
| `meetings/bot/modules/join/src/zoom/__fixtures__/` | `meetings/bot/modules/join/src/zoom/tests/fixtures/` |
| `meetings/bot/modules/join/src/zoom/admission.test.ts` | `meetings/bot/modules/join/src/zoom/tests/admission.test.ts` |
| `meetings/bot/modules/join/src/zoom/incoming-video.test.ts` | `meetings/bot/modules/join/src/zoom/tests/incoming-video.test.ts` |
| `meetings/bot/modules/join/src/zoom/join.test.ts` | `meetings/bot/modules/join/src/zoom/tests/url.test.ts` |
| `meetings/bot/modules/join/src/zoom/prejoin.test.ts` | `meetings/bot/modules/join/src/zoom/tests/prejoin-state.test.ts` |
| `meetings/bot/modules/join/src/zoom/session-diagnostic.test.ts` | `meetings/bot/modules/join/src/zoom/tests/session-diagnostic.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/capture-clock.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/capture-clock.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/csrc-poll.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/csrc-poll.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/mixed-audio.ts` | `meetings/bot/modules/mixed-capture-core/src/audio.ts` |
| `meetings/bot/modules/mixed-capture-core/src/mixed-capture-core.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/audio.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/quiet-receiver.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/quiet-receiver.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/teams-codec-guard.test.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/tests/codec-guard.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/teams-codec-guard.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/codec-guard.ts` |
| `meetings/bot/modules/mixed-capture-core/src/teams-main-audio.test.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/tests/main-audio.test.ts` |
| `meetings/bot/modules/mixed-capture-core/src/teams-main-audio.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/main-audio.ts` |
| `meetings/bot/modules/mixed-capture-core/src/webrtc-audio-hook.ts` | `meetings/bot/modules/mixed-capture-core/src/remote-audio-hook.ts` |
| `meetings/bot/modules/mixed-capture-core/src/webrtc-dedup.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/remote-audio-hook.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/chunked-transcriber.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/chunked-transcriber.ts` |
| `meetings/bot/modules/mixed-pipeline/src/claim-contested.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/claim-contested.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/claim.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/claim.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/clean-audio-replay.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/clean-audio-replay.ts` |
| `meetings/bot/modules/mixed-pipeline/src/cluster-name-binder.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/cluster-name-binder.ts` |
| `meetings/bot/modules/mixed-pipeline/src/concurrency.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/concurrency.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/confirm-loop.golden.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/confirm-loop.golden.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/csrc-spine.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/tests/csrc-spine.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/deaf-lane.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/deaf-lane.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/ending-context.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/ending-context.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/flicker.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/flicker.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/gap-reclaim.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/gap-reclaim.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/hallucination-gate.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hallucination-gate.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/hallucination-gate.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/hallucination-gate.ts` |
| `meetings/bot/modules/mixed-pipeline/src/hallucinations-are-subset.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hallucinations-are-subset.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/hallucinations/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/mixed-pipeline/src/hallucinations/mixed.txt` | `meetings/bot/modules/mixed-pipeline/src/transcriber/hallucinations/mixed.txt` |
| `meetings/bot/modules/mixed-pipeline/src/hint-evidence.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/hint-evidence.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/hint-outcome.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hint-outcome.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/missing-window.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/missing-window.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/naming.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/naming.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/never-lose-tail.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/never-lose-tail.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/onnx-threads.test.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/tests/onnx-threads.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/onnx-threads.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/onnx-threads.ts` |
| `meetings/bot/modules/mixed-pipeline/src/pending-stability.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/pending-stability.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/priority.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/priority.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/pyannote-segmenter.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/pyannote-segmenter.ts` |
| `meetings/bot/modules/mixed-pipeline/src/reattribute.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/reattribute.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/short-ui-switch.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/short-ui-switch.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/source-name-correlator.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/source-name-correlator.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/source-name-correlator.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/source-name-correlator.ts` |
| `meetings/bot/modules/mixed-pipeline/src/tape-replay.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/tape-replay.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-contested-word-marker.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/contested-words.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-contested-word-marker.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/contested-words.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-csrc-channelizer.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/channelizer.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-csrc-channelizer.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/channelizer.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-csrc-gmeet-pipeline.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/pipeline.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-csrc-gmeet-pipeline.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/pipeline.ts` |
| `meetings/bot/modules/mixed-pipeline/src/teams-stt-outage.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/stt-outage.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/text-only-stt.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/text-only-stt.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/track-namer.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/track-namer.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/track-namer.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/track-namer.ts` |
| `meetings/bot/modules/mixed-pipeline/src/turn-source.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/tests/turn-source.smoke.test.ts` |
| `meetings/bot/modules/mixed-pipeline/src/turn-source.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/turn-source.ts` |
| `meetings/bot/modules/mixed-pipeline/src/virtual-clock.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/virtual-clock.ts` |
| `meetings/bot/modules/mixed-pipeline/src/virtual-time-equivalence.test.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/tests/virtual-time-equivalence.test.ts` |
| `meetings/bot/modules/no-image-backend/src/index.test.cjs` | `meetings/bot/modules/no-image-backend/src/tests/index.test.cjs` |
| `meetings/bot/modules/record-chunker/src/chunker.smoke.test.ts` | `meetings/bot/modules/record-chunker/src/tests/chunker.smoke.test.ts` |
| `meetings/bot/modules/record-chunker/src/init-segment.smoke.test.ts` | `meetings/bot/modules/record-chunker/src/tests/init-segment.smoke.test.ts` |
| `meetings/bot/modules/record-chunker/src/late-stream.smoke.test.ts` | `meetings/bot/modules/record-chunker/src/tests/late-stream.smoke.test.ts` |
| `meetings/bot/modules/recording/src/assemble.smoke.test.ts` | `meetings/bot/modules/recording/src/tests/assemble.smoke.test.ts` |
| `meetings/bot/modules/recording/src/audio-pipeline.ts` | `meetings/bot/modules/recording/src/acquire/` |
| `meetings/bot/modules/recording/src/golden-lifecycle.test.ts` | `meetings/bot/modules/recording/src/tests/golden-lifecycle.test.ts` |
| `meetings/bot/modules/recording/src/golden.test.ts` | `meetings/bot/modules/recording/src/tests/golden.test.ts` |
| `meetings/bot/modules/recording/src/init-segment.test.ts` | `meetings/bot/modules/recording/src/tests/init-segment.test.ts` |
| `meetings/bot/modules/recording/src/recording.ts` | `meetings/bot/modules/recording/src/deliver/recording-service.ts` |
| `meetings/bot/modules/recording/src/video-recording.ts` | `meetings/bot/modules/recording/src/acquire/` |
| `meetings/bot/modules/remote-browser/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/remote-browser/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/remote-browser/src/auth.smoke.test.ts` | `meetings/bot/modules/remote-browser/src/tests/auth.smoke.test.ts` |
| `meetings/bot/modules/remote-browser/src/browser-launch.test.ts` | `meetings/bot/modules/remote-browser/src/tests/browser-launch.test.ts` |
| `meetings/bot/modules/remote-browser/src/login.test.ts` | `meetings/bot/modules/remote-browser/src/tests/login.test.ts` |
| `meetings/bot/modules/remote-browser/src/navigation.test.ts` | `meetings/bot/modules/remote-browser/src/tests/navigation.test.ts` |
| `meetings/bot/modules/remote-browser/src/sandbox.test.ts` | `meetings/bot/modules/remote-browser/src/tests/sandbox.test.ts` |
| `meetings/bot/modules/remote-browser/src/session-store.test.ts` | `meetings/bot/modules/remote-browser/src/session/tests/profile.test.ts` |
| `meetings/bot/modules/remote-browser/src/session-store.ts` | `meetings/bot/modules/remote-browser/src/session/profile.ts` |
| `meetings/bot/modules/teams-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/teams-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/teams-capture/src/fixtures/` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/fixtures/` |
| `meetings/bot/modules/teams-capture/src/msteams-captions.ts` | `meetings/bot/modules/teams-capture/src/captions/reader.ts` |
| `meetings/bot/modules/teams-capture/src/msteams-speakers.ts` | `meetings/bot/modules/teams-capture/src/speakers/watcher.ts` |
| `meetings/bot/modules/teams-capture/src/producer-dom-trace.test.ts` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/tests/replay.test.ts` |
| `meetings/bot/modules/teams-capture/src/producer-dom-trace.ts` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/schema.ts` |
| `meetings/bot/modules/teams-capture/src/roster-panel.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/roster-panel.test.ts` |
| `meetings/bot/modules/teams-capture/src/teams-captions.test.ts` | `meetings/bot/modules/teams-capture/src/tests/` |
| `meetings/bot/modules/teams-capture/src/teams-capture.test.ts` | `meetings/bot/modules/teams-capture/src/tests/` |
| `meetings/bot/modules/teams-capture/src/teams-chat.ts` | `meetings/bot/modules/teams-capture/src/chat/` |
| `meetings/bot/modules/teams-capture/src/teams-name-drift.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-drift.test.ts` |
| `meetings/bot/modules/teams-capture/src/teams-name-hygiene.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-guard.test.ts` |
| `meetings/bot/modules/teams-capture/src/teams-name-unresolved.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-unresolved.test.ts` |
| `meetings/bot/modules/teams-capture/src/teams-speaker-indicators.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/indicators.test.ts` |
| `meetings/bot/modules/whisper/src/body-size.test.ts` | `meetings/bot/modules/whisper/src/tests/body-size.test.ts` |
| `meetings/bot/modules/whisper/src/confidence-filter.test.ts` | `meetings/bot/modules/whisper/src/tests/confidence-filter.test.ts` |
| `meetings/bot/modules/whisper/src/confidence.test.ts` | `meetings/bot/modules/whisper/src/tests/confidence.test.ts` |
| `meetings/bot/modules/whisper/src/contract.test.ts` | `meetings/bot/modules/whisper/src/tests/contract.test.ts` |
| `meetings/bot/modules/whisper/src/errors.test.ts` | `meetings/bot/modules/whisper/src/tests/errors.test.ts` |
| `meetings/bot/modules/whisper/src/model.test.ts` | `meetings/bot/modules/whisper/src/tests/model.test.ts` |
| `meetings/bot/modules/whisper/src/overload.test.ts` | `meetings/bot/modules/whisper/src/tests/overload.test.ts` |
| `meetings/bot/modules/whisper/src/silent-segment.test.ts` | `meetings/bot/modules/whisper/src/tests/silent-segment.test.ts` |
| `meetings/bot/modules/whisper/src/timeout-sizing.test.ts` | `meetings/bot/modules/whisper/src/tests/timeout-sizing.test.ts` |
| `meetings/bot/modules/whisper/src/timeout.test.ts` | `meetings/bot/modules/whisper/src/tests/timeout.test.ts` |
| `meetings/bot/modules/whisper/src/url-guard.test.ts` | `meetings/bot/modules/whisper/src/tests/url-guard.test.ts` |
| `meetings/bot/modules/zoom-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/zoom-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/zoom-capture/src/track-name-resolver.golden.test.ts` | `meetings/bot/modules/zoom-capture/src/tests/naming.golden.test.ts` |
| `meetings/bot/modules/zoom-capture/src/track-name-resolver.ts` | `meetings/bot/modules/zoom-capture/src/naming.ts` |
| `meetings/bot/modules/zoom-capture/src/zoom-capture.test.ts` | `meetings/bot/modules/zoom-capture/src/tests/speakers.test.ts` |
| `meetings/bot/modules/zoom-capture/src/zoom-chat.ts` | `meetings/bot/modules/zoom-capture/src/chat/reader.ts` |
| `meetings/bot/modules/zoom-capture/src/zoom-speakers.ts` | `meetings/bot/modules/zoom-capture/src/speakers.ts` |
| `meetings/bot/modules/zoom-sdk-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/zoom-sdk-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/bot/modules/zoom-sdk-capture/src/capture.test.ts` | `meetings/bot/modules/zoom-sdk-capture/src/tests/capture.test.ts` |
| `meetings/bot/runtime/README.md` | `meetings/bot/side_processes/README.md` |
| `meetings/bot/runtime/native-meeting/README.md` | `meetings/bot/side_processes/native-meeting/README.md` |
| `meetings/bot/runtime/native-meeting/audio-pipeline.mjs` | `meetings/bot/side_processes/native-meeting/audio-pipeline.mjs` |
| `meetings/bot/runtime/native-meeting/capture-probe.mjs` | `meetings/bot/side_processes/native-meeting/probes/capture-probe.mjs` |
| `meetings/bot/runtime/native-meeting/capture-protocol.cjs` | `meetings/bot/side_processes/native-meeting/capture-protocol.cjs` |
| `meetings/bot/runtime/native-meeting/join-probe.mjs` | `meetings/bot/side_processes/native-meeting/probes/join-probe.mjs` |
| `meetings/bot/runtime/native-meeting/native/` | `meetings/bot/side_processes/native-meeting/native/` |
| `meetings/bot/runtime/native-meeting/protocol.cjs` | `meetings/bot/side_processes/native-meeting/protocol.cjs` |
| `meetings/bot/runtime/native-meeting/session.mjs` | `meetings/bot/side_processes/native-meeting/session.mjs` |
| `meetings/bot/runtime/native-meeting/test/` | `meetings/bot/side_processes/native-meeting/test/` |
| `meetings/bot/runtime/native-meeting/transcription-probe.mjs` | `meetings/bot/side_processes/native-meeting/probes/transcription-probe.mjs` |
| `meetings/bot/runtime/native-meeting/worker.cjs` | `meetings/bot/side_processes/native-meeting/worker.cjs` |
| `meetings/bot/src/act-dispatch.test.ts` | `meetings/bot/src/orchestrator/tests/act-dispatch.test.ts` |
| `meetings/bot/src/act-dispatch.ts` | `meetings/bot/src/orchestrator/act-dispatch.ts` |
| `meetings/bot/src/adapters/acts-redis.test.ts` | `meetings/bot/src/adapters/tests/acts-redis.test.ts` |
| `meetings/bot/src/adapters/lifecycle-http.test.ts` | `meetings/bot/src/adapters/tests/lifecycle-http.test.ts` |
| `meetings/bot/src/adapters/livekit-room.test.ts` | `meetings/bot/src/adapters/tests/livekit-room.test.ts` |
| `meetings/bot/src/adapters/redis-lazy-connect.test.ts` | `meetings/bot/src/adapters/tests/redis-lazy-connect.test.ts` |
| `meetings/bot/src/adapters/redis-terminal.test.ts` | `meetings/bot/src/adapters/tests/redis-session-end.test.ts` |
| `meetings/bot/src/adapters/redis-terminal.ts` | `meetings/bot/src/adapters/redis-session-end.ts` |
| `meetings/bot/src/adapters/transcript-redis.test.ts` | `meetings/bot/src/adapters/tests/transcript-redis.test.ts` |
| `meetings/bot/src/adapters/voice-note-redis.test.ts` | `meetings/bot/src/adapters/tests/voice-note-redis.test.ts` |
| `meetings/bot/src/aloneness.test.ts` | `meetings/bot/src/orchestrator/aloneness/tests/monitor.test.ts` |
| `meetings/bot/src/aloneness.ts` | `meetings/bot/src/orchestrator/aloneness/monitor.ts` |
| `meetings/bot/src/bot-hot-cli.test.ts` | `meetings/bot/src/hot/tests/bot-hot-cli.test.ts` |
| `meetings/bot/src/browser-session.test.ts` | `meetings/bot/src/session/tests/browser-session.test.ts` |
| `meetings/bot/src/browser-session.ts` | `meetings/bot/src/session/browser-session.ts` |
| `meetings/bot/src/call.test.ts` | `meetings/bot/src/orchestrator/call/tests/session.test.ts` |
| `meetings/bot/src/call.ts` | `meetings/bot/src/orchestrator/call/session.ts` |
| `meetings/bot/src/capture-bridge.boundary.test.ts` | `meetings/bot/src/capture/tests/bridge.boundary.test.ts` |
| `meetings/bot/src/capture-bridge.ts` | `meetings/bot/src/capture/bridge.ts` |
| `meetings/bot/src/capture-loader.test.ts` | `meetings/bot/src/capture/tests/capture-loader.test.ts` |
| `meetings/bot/src/capture-loader.ts` | `meetings/bot/src/capture/capture-loader.ts` |
| `meetings/bot/src/config.test.ts` | `meetings/bot/src/config/tests/config.test.ts` |
| `meetings/bot/src/config.ts` | `meetings/bot/src/config/config.ts` |
| `meetings/bot/src/contracts.ts` | `meetings/bot/src/config/contracts.ts` |
| `meetings/bot/src/csrc-capture.boundary.test.ts` | `meetings/bot/src/capture/page/tests/transport-sensor.boundary.test.ts` |
| `meetings/bot/src/csrc-wiring.test.ts` | `meetings/bot/src/capture/tests/transport-edges.test.ts` |
| `meetings/bot/src/entrypoint.test.ts` | `meetings/bot/src/tests/entrypoint.test.ts` |
| `meetings/bot/src/fixtures/` | `meetings/bot/src/capture/tests/fixtures/` |
| `meetings/bot/src/gmeet-chat-wiring.test.ts` | `meetings/bot/src/capture/tests/gmeet-chat.test.ts` |
| `meetings/bot/src/hot-confirm.test.ts` | `meetings/bot/src/hot/tests/confirm.test.ts` |
| `meetings/bot/src/hot-confirm.ts` | `meetings/bot/src/hot/confirm.ts` |
| `meetings/bot/src/hot-env.test.ts` | `meetings/bot/src/hot/tests/env.test.ts` |
| `meetings/bot/src/hot-env.ts` | `meetings/bot/src/hot/env.ts` |
| `meetings/bot/src/hot-report.test.ts` | `meetings/bot/src/hot/tests/report.test.ts` |
| `meetings/bot/src/hot-report.ts` | `meetings/bot/src/hot/report.ts` |
| `meetings/bot/src/join-driver.test.ts` | `meetings/bot/src/join/tests/driver.test.ts` |
| `meetings/bot/src/join-driver.ts` | `meetings/bot/src/join/driver.ts` |
| `meetings/bot/src/join-evidence.test.ts` | `meetings/bot/src/join/tests/evidence.test.ts` |
| `meetings/bot/src/join-evidence.ts` | `meetings/bot/src/join/evidence.ts` |
| `meetings/bot/src/join-loader.test.ts` | `meetings/bot/src/join/tests/loader.test.ts` |
| `meetings/bot/src/join-loader.ts` | `meetings/bot/src/join/loader.ts` |
| `meetings/bot/src/join-screenshot.test.ts` | `meetings/bot/src/join/tests/screenshot.test.ts` |
| `meetings/bot/src/join-screenshot.ts` | `meetings/bot/src/join/screenshot.ts` |
| `meetings/bot/src/live-pipeline.test.ts` | `meetings/bot/src/transcription/tests/live-pipeline.test.ts` |
| `meetings/bot/src/meeting-navigation.boundary.test.ts` | `meetings/bot/src/join/tests/navigation-guard.boundary.test.ts` |
| `meetings/bot/src/meeting-navigation.test.ts` | `meetings/bot/src/join/tests/navigation.test.ts` |
| `meetings/bot/src/meeting-navigation.ts` | `meetings/bot/src/join/navigation.ts` |
| `meetings/bot/src/navigation.boundary.test.ts` | `meetings/bot/src/join/tests/signed-in-navigation.boundary.test.ts` |
| `meetings/bot/src/orchestrator.test.ts` | `meetings/bot/src/orchestrator/tests/orchestrator.test.ts` |
| `meetings/bot/src/orchestrator.ts` | `meetings/bot/src/orchestrator/orchestrator.ts` |
| `meetings/bot/src/pipeline.test.ts` | `meetings/bot/src/transcription/tests/bot-pipeline.test.ts` |
| `meetings/bot/src/pipeline.ts` | `meetings/bot/src/transcription/bot-pipeline.ts` |
| `meetings/bot/src/ports.ts` | `meetings/bot/src/orchestrator/ports.ts` |
| `meetings/bot/src/recording.test.ts` | `meetings/bot/src/recording/tests/chunk-sink.test.ts` |
| `meetings/bot/src/recording.ts` | `meetings/bot/src/recording/chunk-sink.ts` |
| `meetings/bot/src/replay.test.ts` | `meetings/bot/src/transcription/tests/replay.test.ts` |
| `meetings/bot/src/session-restore.test.ts` | `meetings/bot/src/session/tests/restore.test.ts` |
| `meetings/bot/src/session-restore.ts` | `meetings/bot/src/session/restore.ts` |
| `meetings/bot/src/session-writeback.test.ts` | `meetings/bot/src/session/tests/writeback.test.ts` |
| `meetings/bot/src/session-writeback.ts` | `meetings/bot/src/session/writeback.ts` |
| `meetings/bot/src/signal-upload.test.ts` | `meetings/bot/src/telemetry/tests/upload.test.ts` |
| `meetings/bot/src/signal-upload.ts` | `meetings/bot/src/telemetry/upload.ts` |
| `meetings/bot/src/signals.test.ts` | `meetings/bot/src/orchestrator/tests/signals.test.ts` |
| `meetings/bot/src/signals.ts` | `meetings/bot/src/orchestrator/signals.ts` |
| `meetings/bot/src/signed-bundle.ts` | `meetings/bot/src/hot/signed-bundle.ts` |
| `meetings/bot/src/speaker-hints.test.ts` | `meetings/bot/src/capture/tests/speaker-hints.test.ts` |
| `meetings/bot/src/stress.test.ts` | `meetings/bot/src/orchestrator/tests/stress.test.ts` |
| `meetings/bot/src/stt-faults.test.ts` | `meetings/bot/src/transcription/tests/stt-faults.test.ts` |
| `meetings/bot/src/stt-faults.ts` | `meetings/bot/src/transcription/stt-faults.ts` |
| `meetings/bot/src/teams-caption-wiring.test.ts` | `meetings/bot/src/capture/tests/teams-captions.test.ts` |
| `meetings/bot/src/teams-codec-guard.boundary.test.ts` | `meetings/bot/src/capture/page/tests/teams-codec-guard.boundary.test.ts` |
| `meetings/bot/src/teams-speaker-animation.boundary.test.ts` | `meetings/bot/src/capture/page/tests/teams-signals.boundary.test.ts` |
| `meetings/bot/src/teardown-sidecars.test.ts` | `meetings/bot/src/telemetry/tests/teardown-sidecars.test.ts` |
| `meetings/bot/src/telemetry-recorder.test.ts` | `meetings/bot/src/telemetry/tests/recorder.test.ts` |
| `meetings/bot/src/telemetry.test.ts` | `meetings/bot/src/telemetry/tests/telemetry.test.ts` |
| `meetings/bot/src/telemetry.ts` | `meetings/bot/src/telemetry/recorder.ts` |
| `meetings/bot/src/test-doubles.ts` | `meetings/bot/src/orchestrator/tests/test-doubles.ts` |
| `meetings/bot/src/transcript-gaps.test.ts` | `meetings/bot/src/transcription/tests/transcript-gaps.test.ts` |
| `meetings/bot/src/transcript-gaps.ts` | `meetings/bot/src/transcription/transcript-gaps.ts` |
| `meetings/bot/src/transcription-language.test.ts` | `meetings/bot/src/transcription/tests/language.test.ts` |
| `meetings/bot/src/transcription-language.ts` | `meetings/bot/src/transcription/language.ts` |
| `meetings/bot/src/tts-playback.ts` | `meetings/bot/src/recording/tts-playback.ts` |
| `meetings/bot/src/voice-note.test.ts` | `meetings/bot/src/recording/tests/voice-note.test.ts` |
| `meetings/bot/src/voice-note.ts` | `meetings/bot/src/recording/voice-note.ts` |
| `meetings/bot/src/zoom-speaker-wiring.test.ts` | `meetings/bot/src/capture/tests/zoom-speakers.test.ts` |
| `meetings/clients/dashboard/RETIRING.md` | left: a note on a retired dashboard; it is the web client again |
| `meetings/clients/dashboard/osv-scanner.toml` | left: a note on a retired dashboard; it is the web client again |
| `meetings/clients/dashboard/public/icons/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/clients/dashboard/public/icons/icons8-chatgpt-100.png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/public/icons/icons8-google-meet-96.png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/public/icons/icons8-mcp-96 (1).png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/public/icons/icons8-perplexity-ai-100.png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/public/icons/icons8-teams-96.png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/public/icons/icons8-zoom-96.png` | left: pictures of the platforms; the dashboard draws them from its set of icons |
| `meetings/clients/dashboard/src/app/agent/page.tsx` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/src/app/api/agent/[...path]/route.ts` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/src/app/api/calendar/` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/app/api/zoom/` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/app/auth/google-calendar/callback/page.tsx` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/app/auth/zoom/callback/page.tsx` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/app/docs/` | left: pages about the API inside the dashboard; the documentation site has them |
| `meetings/clients/dashboard/src/app/workspace/page.tsx` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/src/components/agent/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/src/components/docs/api-endpoint-doc.tsx` | left: pages about the API inside the dashboard; the documentation site has them |
| `meetings/clients/dashboard/src/components/meetings/browser-session-view.tsx` | left: a view of a bot's browser at an address nothing serves |
| `meetings/clients/dashboard/src/components/ui/tabs.tsx` | left: a part of the dashboard that nothing used |
| `meetings/clients/dashboard/src/components/workspace/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/src/lib/docs/code-generator.ts` | left: pages about the API inside the dashboard; the documentation site has them |
| `meetings/clients/dashboard/src/lib/zoom-oauth-client.ts` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/lib/zoom-pending-request.ts` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/dashboard/src/stores/agent-store.ts` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/dashboard/tests/test_zoom_pending_request.test.ts` | left: the dashboard's separate sign-in to Zoom and Google Calendar, which left |
| `meetings/clients/mcp/.dockerignore` | `meetings/clients/mcp/Dockerfile.dockerignore` |
| `meetings/clients/mcp/routes.v1.json` | `meetings/clients/mcp/vexa_mcp/routes.v1.json` |
| `meetings/clients/mcp/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/clients/mcp/src/vexa_mcp/README.md` | `meetings/clients/mcp/vexa_mcp/README.md` |
| `meetings/clients/mcp/src/vexa_mcp/__init__.py` | `meetings/clients/mcp/vexa_mcp/__init__.py` |
| `meetings/clients/mcp/src/vexa_mcp/__main__.py` | `meetings/clients/mcp/vexa_mcp/__main__.py` |
| `meetings/clients/mcp/src/vexa_mcp/app.py` | `meetings/clients/mcp/vexa_mcp/app.py` |
| `meetings/clients/mcp/src/vexa_mcp/arguments.py` | `meetings/clients/mcp/vexa_mcp/arguments.py` |
| `meetings/clients/mcp/src/vexa_mcp/bind.py` | `meetings/clients/mcp/vexa_mcp/bind.py` |
| `meetings/clients/mcp/src/vexa_mcp/config.v1.json` | `meetings/clients/mcp/vexa_mcp/config.v1.json` |
| `meetings/clients/mcp/src/vexa_mcp/config_preflight.py` | `meetings/shared/library/vexa_shared/settings_check/` |
| `meetings/clients/mcp/src/vexa_mcp/discover.py` | `meetings/clients/mcp/vexa_mcp/discover.py` |
| `meetings/clients/mcp/src/vexa_mcp/features.py` | `meetings/clients/mcp/vexa_mcp/features.py` |
| `meetings/clients/mcp/src/vexa_mcp/identity.py` | `meetings/clients/mcp/vexa_mcp/identity.py` |
| `meetings/clients/mcp/src/vexa_mcp/late.py` | `meetings/clients/mcp/vexa_mcp/late.py` |
| `meetings/clients/mcp/src/vexa_mcp/link_parser.py` | `meetings/clients/mcp/vexa_mcp/link_parser.py` |
| `meetings/clients/mcp/src/vexa_mcp/manifest.py` | `meetings/clients/mcp/vexa_mcp/manifest.py` |
| `meetings/clients/mcp/src/vexa_mcp/notices.py` | `meetings/clients/mcp/vexa_mcp/notices.py` |
| `meetings/clients/mcp/src/vexa_mcp/obs.py` | `meetings/clients/mcp/vexa_mcp/obs.py` |
| `meetings/clients/mcp/src/vexa_mcp/paths.py` | `meetings/clients/mcp/vexa_mcp/paths.py` |
| `meetings/clients/mcp/src/vexa_mcp/prompts.py` | `meetings/clients/mcp/vexa_mcp/prompts.py` |
| `meetings/clients/mcp/src/vexa_mcp/reentry.py` | `meetings/clients/mcp/vexa_mcp/reentry.py` |
| `meetings/clients/mcp/src/vexa_mcp/register.py` | `meetings/clients/mcp/vexa_mcp/register.py` |
| `meetings/clients/mcp/src/vexa_mcp/streamable_http.py` | `meetings/clients/mcp/vexa_mcp/streamable_http.py` |
| `meetings/clients/mcp/src/vexa_mcp/taint.py` | left: the privacy label of the agent's tools |
| `meetings/clients/mcp/src/vexa_mcp/tickets.py` | `meetings/clients/mcp/vexa_mcp/tickets.py` |
| `meetings/clients/mcp/src/vexa_mcp/tool_errors.py` | `meetings/clients/mcp/vexa_mcp/tool_errors.py` |
| `meetings/clients/mcp/src/vexa_mcp/visibility.py` | `meetings/clients/mcp/vexa_mcp/visibility.py` |
| `meetings/clients/mcp/tests/test_assembled_surface_agent.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/clients/mcp/tests/test_crm_optional.py` | left: the CRM, which left the repository |
| `meetings/clients/mcp/tests/test_privacy_report.py` | left: the privacy label of the agent's tools |
| `meetings/clients/python/eval/` | left: the part of the Python client that spoke to the agent |
| `meetings/clients/python/vexa_slim/harvest.py` | left: the part of the Python client that spoke to the agent |
| `meetings/clients/python/vexa_slim/models.py` | left: the part of the Python client that spoke to the agent |
| `meetings/clients/python/vexa_slim/play.py` | left: the part of the Python client that spoke to the agent |
| `meetings/clients/python/vexa_slim/sse.py` | left: the part of the Python client that spoke to the agent |
| `meetings/clients/python/vexa_slim/web.py` | left: the part of the Python client that spoke to the agent |
| `meetings/desktop/src/access.test.ts` | `meetings/desktop/src/tests/access.test.ts` |
| `meetings/desktop/src/desktop-e2e.live.test.ts` | `meetings/desktop/src/tests/desktop-e2e.live.test.ts` |
| `meetings/desktop/src/health.test.ts` | `meetings/desktop/src/tests/health.test.ts` |
| `meetings/desktop/src/recording-e2e.test.ts` | `meetings/desktop/src/tests/recording-e2e.test.ts` |
| `meetings/desktop/src/recording-sink.test.ts` | `meetings/desktop/src/tests/recording-sink.test.ts` |
| `meetings/desktop/src/transcript-store.test.ts` | `meetings/desktop/src/tests/transcript-store.test.ts` |
| `meetings/gateway/routes.v1.json` | `meetings/gateway/vexa_gateway/routes.v1.json` |
| `meetings/gateway/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/gateway/src/gateway/README.md` | `meetings/gateway/vexa_gateway/README.md` |
| `meetings/gateway/src/gateway/__init__.py` | `meetings/gateway/vexa_gateway/__init__.py` |
| `meetings/gateway/src/gateway/__main__.py` | `meetings/gateway/vexa_gateway/__main__.py` |
| `meetings/gateway/src/gateway/adapters.py` | `meetings/gateway/vexa_gateway/adapters.py` |
| `meetings/gateway/src/gateway/agent_admission.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/gateway/src/gateway/app.py` | `meetings/gateway/vexa_gateway/app.py` |
| `meetings/gateway/src/gateway/body_limit.py` | `meetings/gateway/vexa_gateway/admission/body_limit.py` |
| `meetings/gateway/src/gateway/changed.py` | `meetings/gateway/vexa_gateway/admission/removed_forms.py` |
| `meetings/gateway/src/gateway/config.v1.json` | `meetings/gateway/vexa_gateway/config.v1.json` |
| `meetings/gateway/src/gateway/config_preflight.py` | `meetings/gateway/vexa_gateway/declared_settings.py` |
| `meetings/gateway/src/gateway/delegation.py` | `meetings/gateway/vexa_gateway/admission/delegation.py` |
| `meetings/gateway/src/gateway/edge_guard.py` | `meetings/gateway/vexa_gateway/admission/address_guard.py` |
| `meetings/gateway/src/gateway/identity_token.py` | `meetings/gateway/vexa_gateway/admission/identity_token.py` |
| `meetings/gateway/src/gateway/log_scrub.py` | `meetings/gateway/vexa_gateway/logs/scrub.py` |
| `meetings/gateway/src/gateway/meeting_link.py` | `meetings/gateway/vexa_gateway/service_door/meeting_link.py` |
| `meetings/gateway/src/gateway/multiplex.py` | `meetings/gateway/vexa_gateway/forward/multiplex.py` |
| `meetings/gateway/src/gateway/obs.py` | `meetings/gateway/vexa_gateway/logs/__init__.py` |
| `meetings/gateway/src/gateway/paths.py` | `meetings/gateway/vexa_gateway/routing/paths.py` |
| `meetings/gateway/src/gateway/ports.py` | `meetings/gateway/vexa_gateway/ports.py` |
| `meetings/gateway/src/gateway/ratelimit.py` | `meetings/gateway/vexa_gateway/admission/ratelimit.py` |
| `meetings/gateway/src/gateway/routes_manifest.py` | `meetings/gateway/vexa_gateway/route_table/manifest.py` |
| `meetings/gateway/src/gateway/service_door.py` | `meetings/gateway/vexa_gateway/service_door/app.py` |
| `meetings/gateway/src/gateway/subject_ticket.py` | `meetings/gateway/vexa_gateway/service_door/subject_ticket.py` |
| `meetings/gateway/src/gateway/taint.py` | left: the privacy label of the agent's tools |
| `meetings/gateway/src/gateway/vnc_relay.py` | `meetings/gateway/vexa_gateway/forward/vnc_relay.py` |
| `meetings/gateway/src/gateway/voice_relay.py` | `meetings/gateway/vexa_gateway/forward/voice_relay.py` |
| `meetings/gateway/src/gateway/ws_auth.py` | `meetings/gateway/vexa_gateway/admission/ws_auth.py` |
| `meetings/gateway/tests/conformance/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/gateway/tests/conformance/src/gateway_conformance/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/gateway/tests/conformance/src/gateway_conformance/__init__.py` | `meetings/gateway/tests/conformance/__init__.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/contracts.py` | `meetings/gateway/tests/conformance/contracts.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/downstream_obs.py` | `meetings/gateway/tests/conformance/downstream_obs.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/fake_meeting_api.py` | `meetings/gateway/tests/conformance/fake_meeting_api.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/gateway_app.py` | `meetings/gateway/tests/conformance/gateway_app.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/obs.py` | `meetings/gateway/tests/conformance/obs.py` |
| `meetings/gateway/tests/conformance/src/gateway_conformance/ws_harness.py` | `meetings/gateway/tests/conformance/ws_harness.py` |
| `meetings/gateway/tests/conformance/tests/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/gateway/tests/conformance/tests/test_api_surface.py` | `meetings/gateway/tests/conformance/test_api_surface.py` |
| `meetings/gateway/tests/conformance/tests/test_contract_conformance.py` | `meetings/gateway/tests/conformance/test_contract_conformance.py` |
| `meetings/gateway/tests/conformance/tests/test_delegated_meeting_reads.py` | `meetings/gateway/tests/conformance/test_delegated_meeting_reads.py` |
| `meetings/gateway/tests/conformance/tests/test_gateway_seam.py` | `meetings/gateway/tests/conformance/test_gateway_seam.py` |
| `meetings/gateway/tests/conformance/tests/test_health.py` | `meetings/gateway/tests/conformance/test_health.py` |
| `meetings/gateway/tests/conformance/tests/test_tracing.py` | `meetings/gateway/tests/conformance/test_tracing.py` |
| `meetings/gateway/tests/conformance/tests/test_ws_bot_only_key.py` | `meetings/gateway/tests/conformance/test_ws_bot_only_key.py` |
| `meetings/gateway/tests/conformance/tests/test_ws_protocol.py` | `meetings/gateway/tests/conformance/test_ws_protocol.py` |
| `meetings/gateway/tests/test_account_edge.py` | `meetings/gateway/vexa_gateway/routing/tests/test_account_edge.py` |
| `meetings/gateway/tests/test_agent_proxy.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/gateway/tests/test_agent_tier_admission.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/gateway/tests/test_body_limit.py` | `meetings/gateway/vexa_gateway/admission/tests/test_body_limit.py` |
| `meetings/gateway/tests/test_bot_accounts.py` | `meetings/gateway/vexa_gateway/forward/tests/test_bot_accounts.py` |
| `meetings/gateway/tests/test_bundle_stream.py` | `meetings/gateway/vexa_gateway/forward/tests/test_bundle_stream.py` |
| `meetings/gateway/tests/test_catch_all_paths.py` | `meetings/gateway/vexa_gateway/routing/tests/test_catch_all_paths.py` |
| `meetings/gateway/tests/test_connect_edge.py` | `meetings/gateway/vexa_gateway/routing/tests/test_connect_edge.py` |
| `meetings/gateway/tests/test_crm_edge.py` | left: the CRM, which left the repository |
| `meetings/gateway/tests/test_delegated_mcp.py` | `meetings/gateway/vexa_gateway/routing/tests/test_delegated_mcp.py` |
| `meetings/gateway/tests/test_denial_passthrough.py` | `meetings/gateway/vexa_gateway/forward/tests/test_denial_passthrough.py` |
| `meetings/gateway/tests/test_edge_guard.py` | `meetings/gateway/vexa_gateway/admission/tests/test_address_guard.py` |
| `meetings/gateway/tests/test_guard_log_redaction.py` | `meetings/gateway/vexa_gateway/admission/tests/test_guard_log_redaction.py` |
| `meetings/gateway/tests/test_health.py` | `meetings/gateway/vexa_gateway/routing/tests/test_health.py` |
| `meetings/gateway/tests/test_identity_signing.py` | `meetings/gateway/vexa_gateway/admission/tests/test_identity_signing.py` |
| `meetings/gateway/tests/test_identity_token.py` | `meetings/gateway/vexa_gateway/admission/tests/test_identity_token.py` |
| `meetings/gateway/tests/test_identity_vectors.py` | `meetings/gateway/vexa_gateway/admission/tests/test_identity_vectors.py` |
| `meetings/gateway/tests/test_log_scrub.py` | `meetings/gateway/vexa_gateway/logs/tests/test_log_scrub.py` |
| `meetings/gateway/tests/test_mcp_proxy.py` | `meetings/gateway/vexa_gateway/routing/tests/test_mcp_proxy.py` |
| `meetings/gateway/tests/test_meeting_paths.py` | `meetings/gateway/vexa_gateway/routing/tests/test_meeting_paths.py` |
| `meetings/gateway/tests/test_multiplex.py` | `meetings/gateway/vexa_gateway/forward/tests/test_multiplex.py` |
| `meetings/gateway/tests/test_multiplex_reauthorize.py` | `meetings/gateway/vexa_gateway/forward/tests/test_multiplex_reauthorize.py` |
| `meetings/gateway/tests/test_multiplex_signals.py` | left: the transcript signals service, which left |
| `meetings/gateway/tests/test_privacy_mark.py` | left: the privacy label of the agent's tools |
| `meetings/gateway/tests/test_ratelimit.py` | `meetings/gateway/vexa_gateway/admission/tests/test_ratelimit.py` |
| `meetings/gateway/tests/test_removed_config.py` | `meetings/gateway/vexa_gateway/admission/tests/test_removed_forms.py` |
| `meetings/gateway/tests/test_route_manifests.py` | `meetings/gateway/vexa_gateway/route_table/tests/test_route_manifests.py` |
| `meetings/gateway/tests/test_route_policy.py` | `meetings/gateway/vexa_gateway/route_table/tests/test_route_policy.py` |
| `meetings/gateway/tests/test_service_door.py` | `meetings/gateway/vexa_gateway/service_door/tests/test_service_door.py` |
| `meetings/gateway/tests/test_session_trace.py` | `meetings/gateway/vexa_gateway/logs/tests/test_session_trace.py` |
| `meetings/gateway/tests/test_shared_routes_edge.py` | `meetings/gateway/vexa_gateway/routing/tests/test_shared_routes_edge.py` |
| `meetings/gateway/tests/test_subject_ticket_door.py` | `meetings/gateway/vexa_gateway/service_door/tests/test_subject_ticket_door.py` |
| `meetings/gateway/tests/test_upstream_fault_names_hop.py` | `meetings/gateway/vexa_gateway/forward/tests/test_upstream_fault_names_hop.py` |
| `meetings/gateway/tests/test_upstream_restart_retry.py` | `meetings/gateway/vexa_gateway/forward/tests/test_upstream_restart_retry.py` |
| `meetings/gateway/tests/test_vnc_query_key_refused.py` | `meetings/gateway/vexa_gateway/forward/tests/test_vnc_query_key_refused.py` |
| `meetings/gateway/tests/test_voice_relay.py` | `meetings/gateway/vexa_gateway/forward/tests/test_voice_relay.py` |
| `meetings/gateway/tests/test_ws_key_subprotocol.py` | `meetings/gateway/vexa_gateway/forward/tests/test_ws_key_subprotocol.py` |
| `meetings/identity/.dockerignore` | `meetings/identity/Dockerfile.dockerignore` |
| `meetings/identity/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/identity/src/admin_api/README.md` | `meetings/identity/vexa_identity/README.md` |
| `meetings/identity/src/admin_api/__init__.py` | `meetings/identity/vexa_identity/__init__.py` |
| `meetings/identity/src/admin_api/__main__.py` | `meetings/identity/vexa_identity/__main__.py` |
| `meetings/identity/src/admin_api/app/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/identity/src/admin_api/app/__init__.py` | `meetings/identity/vexa_identity/__init__.py` |
| `meetings/identity/src/admin_api/app/admin_account.py` | `meetings/identity/vexa_identity/signin/admin_account.py` |
| `meetings/identity/src/admin_api/app/bot_admission.py` | `meetings/identity/vexa_identity/bot_limits/limits.py` |
| `meetings/identity/src/admin_api/app/bot_limits.py` | `meetings/identity/vexa_identity/bot_limits/raise_.py` |
| `meetings/identity/src/admin_api/app/calendars.py` | `meetings/identity/vexa_identity/person/calendars.py` |
| `meetings/identity/src/admin_api/app/claim_code.py` | `meetings/identity/vexa_identity/signin/claim_code.py` |
| `meetings/identity/src/admin_api/app/connect.py` | `meetings/identity/vexa_identity/signin/connect.py` |
| `meetings/identity/src/admin_api/app/db.py` | `meetings/identity/vexa_identity/db.py` |
| `meetings/identity/src/admin_api/app/delegation_revocation.py` | `meetings/identity/vexa_identity/validation/delegation_revocation.py` |
| `meetings/identity/src/admin_api/app/events.py` | `meetings/identity/vexa_identity/events.py` |
| `meetings/identity/src/admin_api/app/idp_tokens.py` | `meetings/identity/vexa_identity/signin/idp_tokens.py` |
| `meetings/identity/src/admin_api/app/internal_tier.py` | `meetings/identity/vexa_identity/callers/internal_secret.py` |
| `meetings/identity/src/admin_api/app/main.py` | `meetings/identity/vexa_identity/app.py` |
| `meetings/identity/src/admin_api/app/notification_policy.py` | `meetings/identity/vexa_identity/person/notification_policy.py` |
| `meetings/identity/src/admin_api/app/orgs.py` | `meetings/identity/vexa_identity/membership/orgs.py` |
| `meetings/identity/src/admin_api/app/person_doors.py` | `meetings/identity/vexa_identity/person/settings_doors.py` |
| `meetings/identity/src/admin_api/app/person_photo_doors.py` | `meetings/identity/vexa_identity/person/photo/doors.py` |
| `meetings/identity/src/admin_api/app/person_photos.py` | `meetings/identity/vexa_identity/person/photo/photos.py` |
| `meetings/identity/src/admin_api/app/person_settings.py` | `meetings/identity/vexa_identity/person/settings.py` |
| `meetings/identity/src/admin_api/app/photo_storage.py` | `meetings/identity/vexa_identity/person/photo/storage.py` |
| `meetings/identity/src/admin_api/app/platform_settings.py` | `meetings/identity/vexa_identity/deployment_settings/settings.py` |
| `meetings/identity/src/admin_api/app/principals.py` | `meetings/identity/vexa_identity/membership/principals.py` |
| `meetings/identity/src/admin_api/app/profile_doors.py` | `meetings/identity/vexa_identity/person/profile/doors.py` |
| `meetings/identity/src/admin_api/app/provider_subjects.py` | `meetings/identity/vexa_identity/signin/provider_subjects.py` |
| `meetings/identity/src/admin_api/app/public_profile.py` | `meetings/identity/vexa_identity/person/profile/profile.py` |
| `meetings/identity/src/admin_api/app/sessions.py` | `meetings/identity/vexa_identity/accounts/sessions.py` |
| `meetings/identity/src/admin_api/app/signin_allow.py` | `meetings/identity/vexa_identity/signin/admission.py` |
| `meetings/identity/src/admin_api/app/signin_links.py` | `meetings/identity/vexa_identity/signin/links.py` |
| `meetings/identity/src/admin_api/app/signin_wire.py` | `meetings/identity/vexa_identity/signin/wire.py` |
| `meetings/identity/src/admin_api/app/ssrf.py` | `meetings/shared/library/vexa_shared/outbound_url/` |
| `meetings/identity/src/admin_api/app/transcription_language.py` | `meetings/identity/vexa_identity/person/transcription_prefs.py` |
| `meetings/identity/src/admin_api/app/transcription_probe.py` | `meetings/identity/vexa_identity/person/transcription_probe.py` |
| `meetings/identity/src/admin_api/app/validate.py` | `meetings/identity/vexa_identity/validation/doors.py` |
| `meetings/identity/src/admin_api/app/workspace_regime.py` | `meetings/identity/vexa_identity/person/workspace_regime.py` |
| `meetings/identity/src/admin_api/app/workspace_registry.py` | `meetings/identity/vexa_identity/membership/workspace_registry.py` |
| `meetings/identity/src/admin_api/config.v1.json` | `meetings/identity/vexa_identity/config.v1.json` |
| `meetings/identity/src/admin_api/config_preflight.py` | `meetings/identity/vexa_identity/declared_settings.py` |
| `meetings/identity/src/admin_api/delegation.py` | `meetings/identity/vexa_identity/delegation.py` |
| `meetings/identity/src/admin_api/erase_key_values.py` | `meetings/identity/vexa_identity/erase_key_values.py` |
| `meetings/identity/src/admin_api/mcp.tools.v1.json` | `meetings/identity/vexa_identity/mcp.tools.v1.json` |
| `meetings/identity/src/admin_api/mcp.tools.v1.openapi.json` | `meetings/identity/vexa_identity/mcp.tools.v1.openapi.json` |
| `meetings/identity/src/admin_api/migrate.py` | `meetings/identity/vexa_identity/migrate.py` |
| `meetings/identity/src/admin_api/obs.py` | `meetings/identity/vexa_identity/logs.py` |
| `meetings/identity/src/admin_api/schema/` | `meetings/identity/vexa_identity/schema/` |
| `meetings/identity/src/admin_api/token_hash.py` | `meetings/identity/vexa_identity/people/key_hash.py` |
| `meetings/identity/src/admin_api/token_scope.py` | `meetings/identity/vexa_identity/token_scope.py` |
| `meetings/identity/tests/conftest.py` | `meetings/identity/conftest.py` |
| `meetings/identity/tests/photo_samples.py` | `meetings/identity/doubles/photo_samples.py` |
| `meetings/identity/tests/test_admin_user_delete.py` | `meetings/identity/vexa_identity/accounts/tests/test_admin_user_delete.py` |
| `meetings/identity/tests/test_admin_user_masking.py` | `meetings/identity/vexa_identity/accounts/tests/test_admin_user_masking.py` |
| `meetings/identity/tests/test_admin_user_secrets.py` | `meetings/identity/vexa_identity/accounts/tests/test_admin_user_secrets.py` |
| `meetings/identity/tests/test_bot_admission.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_bot_admission.py` |
| `meetings/identity/tests/test_bot_cap_raise.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_bot_cap_raise.py` |
| `meetings/identity/tests/test_bot_limits_switch.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_bot_limits_switch.py` |
| `meetings/identity/tests/test_calendar_config.py` | `meetings/identity/vexa_identity/person/tests/test_calendar_config.py` |
| `meetings/identity/tests/test_calendar_enterprise.py` | `meetings/identity/vexa_identity/person/tests/test_calendar_enterprise.py` |
| `meetings/identity/tests/test_calendar_internal_connections.py` | `meetings/identity/vexa_identity/person/tests/test_calendar_internal_connections.py` |
| `meetings/identity/tests/test_capture_signal.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_capture_signal.py` |
| `meetings/identity/tests/test_capture_signal_default.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_capture_signal_default.py` |
| `meetings/identity/tests/test_claim_code.py` | `meetings/identity/vexa_identity/signin/tests/test_claim_code.py` |
| `meetings/identity/tests/test_concurrent_index_pg.py` | `meetings/identity/vexa_identity/schema/tests/test_concurrent_index_pg.py` |
| `meetings/identity/tests/test_default_model_field.py` | `meetings/identity/vexa_identity/deployment_settings/tests/test_default_model_field.py` |
| `meetings/identity/tests/test_email_case_folding.py` | `meetings/identity/vexa_identity/accounts/tests/test_email_case_folding.py` |
| `meetings/identity/tests/test_email_lookup_plan.py` | `meetings/identity/vexa_identity/accounts/tests/test_email_lookup_plan.py` |
| `meetings/identity/tests/test_guest_prelobby_failure_policy.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_guest_prelobby_failure_policy.py` |
| `meetings/identity/tests/test_internal_api_key_state.py` | `meetings/identity/vexa_identity/accounts/tests/test_internal_api_key_state.py` |
| `meetings/identity/tests/test_internal_flows_doors.py` | `meetings/identity/vexa_identity/person/tests/test_internal_flows_doors.py` |
| `meetings/identity/tests/test_internal_ownership_doors.py` | `meetings/identity/vexa_identity/callers/tests/test_internal_ownership_doors.py` |
| `meetings/identity/tests/test_internal_user_by_email.py` | `meetings/identity/vexa_identity/accounts/tests/test_internal_user_by_email.py` |
| `meetings/identity/tests/test_internal_user_email.py` | `meetings/identity/vexa_identity/accounts/tests/test_internal_user_email.py` |
| `meetings/identity/tests/test_internal_validate_delegation.py` | `meetings/identity/vexa_identity/validation/tests/test_internal_validate_delegation.py` |
| `meetings/identity/tests/test_internal_validate_revocation.py` | `meetings/identity/vexa_identity/validation/tests/test_internal_validate_revocation.py` |
| `meetings/identity/tests/test_internal_validate_wire.py` | `meetings/identity/vexa_identity/validation/tests/test_internal_validate_wire.py` |
| `meetings/identity/tests/test_migrate_oneshot.py` | `meetings/identity/vexa_identity/schema/tests/test_migrate_oneshot.py` |
| `meetings/identity/tests/test_model_config_owner.py` | `meetings/identity/vexa_identity/deployment_settings/tests/test_model_config_owner.py` |
| `meetings/identity/tests/test_notification_policy.py` | `meetings/identity/vexa_identity/person/tests/test_notification_policy.py` |
| `meetings/identity/tests/test_orgs_isolation_pg.py` | left: a test of doors that only the CRM asked |
| `meetings/identity/tests/test_orgs_migration_pg.py` | `meetings/identity/vexa_identity/membership/tests/test_orgs_migration_pg.py` |
| `meetings/identity/tests/test_person_photo_doors.py` | `meetings/identity/vexa_identity/person/photo/tests/test_person_photo_doors.py` |
| `meetings/identity/tests/test_person_photos.py` | `meetings/identity/vexa_identity/person/photo/tests/test_person_photos.py` |
| `meetings/identity/tests/test_person_settings.py` | `meetings/identity/vexa_identity/person/tests/test_person_settings.py` |
| `meetings/identity/tests/test_person_settings_doors.py` | `meetings/identity/vexa_identity/person/tests/test_person_settings_doors.py` |
| `meetings/identity/tests/test_platform_settings_door.py` | `meetings/identity/vexa_identity/deployment_settings/tests/test_platform_settings_door.py` |
| `meetings/identity/tests/test_presence_setting.py` | `meetings/identity/vexa_identity/person/tests/test_presence_setting.py` |
| `meetings/identity/tests/test_provider_subjects.py` | `meetings/identity/vexa_identity/signin/tests/test_provider_subjects.py` |
| `meetings/identity/tests/test_public_profile.py` | `meetings/identity/vexa_identity/person/profile/tests/test_public_profile.py` |
| `meetings/identity/tests/test_rate_take.py` | `meetings/identity/vexa_identity/signin/tests/test_rate_take.py` |
| `meetings/identity/tests/test_saved_url_guard.py` | `meetings/identity/vexa_identity/person/tests/test_saved_url_guard.py` |
| `meetings/identity/tests/test_schema_sync_fail_closed.py` | `meetings/identity/vexa_identity/schema/tests/test_schema_sync_fail_closed.py` |
| `meetings/identity/tests/test_schema_sync_lock_timeout_pg.py` | `meetings/identity/vexa_identity/schema/tests/test_schema_sync_lock_timeout_pg.py` |
| `meetings/identity/tests/test_session_credential.py` | `meetings/identity/vexa_identity/accounts/tests/test_session_credential.py` |
| `meetings/identity/tests/test_sign_in_expiry_backfill_pg.py` | `meetings/identity/vexa_identity/schema/tests/test_sign_in_expiry_backfill_pg.py` |
| `meetings/identity/tests/test_signin_links.py` | `meetings/identity/vexa_identity/signin/tests/test_signin_links.py` |
| `meetings/identity/tests/test_signin_photo_id_token.py` | `meetings/identity/vexa_identity/person/photo/tests/test_signin_photo_id_token.py` |
| `meetings/identity/tests/test_stack_adoption_panel.py` | left: the adoption panel for Grafana, which read tables of products that left |
| `meetings/identity/tests/test_test_users.py` | `meetings/identity/vexa_identity/accounts/tests/test_test_users.py` |
| `meetings/identity/tests/test_token_hash.py` | `meetings/identity/vexa_identity/people/tests/test_token_hash.py` |
| `meetings/identity/tests/test_token_hash_pg.py` | `meetings/identity/vexa_identity/schema/tests/test_token_hash_pg.py` |
| `meetings/identity/tests/test_token_scope_backfill_pg.py` | `meetings/identity/vexa_identity/schema/tests/test_token_scope_backfill_pg.py` |
| `meetings/identity/tests/test_transcription_language.py` | `meetings/identity/vexa_identity/person/tests/test_transcription_language.py` |
| `meetings/identity/tests/test_transcription_save_probe.py` | `meetings/identity/vexa_identity/person/tests/test_transcription_save_probe.py` |
| `meetings/identity/tests/test_user_settings_delegated.py` | `meetings/identity/vexa_identity/person/tests/test_user_settings_delegated.py` |
| `meetings/identity/tests/test_user_settings_door.py` | `meetings/identity/vexa_identity/person/tests/test_user_settings_door.py` |
| `meetings/identity/tests/test_user_webhook_response.py` | `meetings/identity/vexa_identity/person/tests/test_user_webhook_response.py` |
| `meetings/identity/tests/test_validate_brain_connect_admin.py` | `meetings/identity/vexa_identity/validation/tests/test_validate_brain_connect_admin.py` |
| `meetings/identity/tests/test_validate_contract.py` | `meetings/identity/vexa_identity/validation/tests/test_validate_contract.py` |
| `meetings/identity/tests/test_validate_email_verified.py` | `meetings/identity/vexa_identity/validation/tests/test_validate_email_verified.py` |
| `meetings/identity/tests/test_validate_lock_wait_pg.py` | `meetings/identity/vexa_identity/validation/tests/test_validate_lock_wait_pg.py` |
| `meetings/identity/tests/test_validate_never_waits_on_writes.py` | `meetings/identity/vexa_identity/validation/tests/test_validate_never_waits_on_writes.py` |
| `meetings/identity/tests/test_workspace_principal.py` | `meetings/identity/vexa_identity/membership/tests/test_workspace_principal.py` |
| `meetings/identity/tests/test_workspace_registry_pg.py` | `meetings/identity/vexa_identity/membership/tests/test_workspace_registry_pg.py` |
| `meetings/identity/tests/test_writable_workspaces.py` | `meetings/identity/vexa_identity/validation/tests/test_writable_workspaces.py` |
| `meetings/meeting-api/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/meeting-api/src/meeting_api/README.md` | `meetings/meeting-api/vexa_meeting_api/README.md` |
| `meetings/meeting-api/src/meeting_api/__init__.py` | `meetings/meeting-api/vexa_meeting_api/__init__.py` |
| `meetings/meeting-api/src/meeting_api/__main__.py` | `meetings/meeting-api/vexa_meeting_api/__main__.py` |
| `meetings/meeting-api/src/meeting_api/app.py` | `meetings/meeting-api/vexa_meeting_api/app.py` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/README.md` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/broker.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/broker_assertion.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/broker_assertion.py` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/feature.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/feature.py` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/policy.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/relay.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/router.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/router.py` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/service.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/` |
| `meetings/meeting-api/src/meeting_api/bot_accounts/sessions.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/` |
| `meetings/meeting-api/src/meeting_api/bot_hot/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/hot/README.md` |
| `meetings/meeting-api/src/meeting_api/bot_hot/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bot_hot/autostop.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/autostop/` |
| `meetings/meeting-api/src/meeting_api/bot_hot/port.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/ports.py` |
| `meetings/meeting-api/src/meeting_api/bot_hot/store.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/README.md` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/adapters.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/admission.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/admission.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/admission_queue.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/admission_queue.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/auth_session.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auth_session.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/auto_join.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/sweep.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/auto_join_block.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/block_list.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/booking.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/booking.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/env_flags.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/env_flags.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/fakes.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/fakes/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/invocation.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/invocation.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/language_catalog.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/language_catalog.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/meeting_host.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/meeting_host.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/ports.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/ports/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/room_memory.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/room_memory.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/router.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/router.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/service.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/transcription_language.py` | `meetings/meeting-api/vexa_meeting_api/bots/transcription_language.py` |
| `meetings/meeting-api/src/meeting_api/bot_spawn/workload_redis.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/workload_redis.py` |
| `meetings/meeting-api/src/meeting_api/bundle/README.md` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/README.md` |
| `meetings/meeting-api/src/meeting_api/bundle/__init__.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/__init__.py` |
| `meetings/meeting-api/src/meeting_api/bundle/codec.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/` |
| `meetings/meeting-api/src/meeting_api/bundle/meeting-bundle.schema.json` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/meeting-bundle.schema.json` |
| `meetings/meeting-api/src/meeting_api/bundle/router.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/router.py` |
| `meetings/meeting-api/src/meeting_api/bundle/service.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/` |
| `meetings/meeting-api/src/meeting_api/calendar_sync/README.md` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/README.md` |
| `meetings/meeting-api/src/meeting_api/calendar_sync/__init__.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/__init__.py` |
| `meetings/meeting-api/src/meeting_api/calendar_sync/adapters.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/fetch.py` |
| `meetings/meeting-api/src/meeting_api/calendar_sync/runner.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/runner.py` |
| `meetings/meeting-api/src/meeting_api/calendar_sync/service.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/` |
| `meetings/meeting-api/src/meeting_api/calls/README.md` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/README.md` |
| `meetings/meeting-api/src/meeting_api/calls/__init__.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/__init__.py` |
| `meetings/meeting-api/src/meeting_api/calls/livekit.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/livekit_tokens.py` |
| `meetings/meeting-api/src/meeting_api/calls/spawn.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/` |
| `meetings/meeting-api/src/meeting_api/chat_delivery.py` | `meetings/meeting-api/vexa_meeting_api/outputs/chat/delivery.py` |
| `meetings/meeting-api/src/meeting_api/collector/README.md` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/README.md` |
| `meetings/meeting-api/src/meeting_api/collector/__init__.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/__init__.py` |
| `meetings/meeting-api/src/meeting_api/collector/adapters.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/` |
| `meetings/meeting-api/src/meeting_api/collector/app.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/app.py` |
| `meetings/meeting-api/src/meeting_api/collector/chat.py` | `meetings/meeting-api/vexa_meeting_api/outputs/chat/segments.py` |
| `meetings/meeting-api/src/meeting_api/collector/db_writer.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/db_writer.py` |
| `meetings/meeting-api/src/meeting_api/collector/erased_feed_sweep.py` | `meetings/meeting-api/vexa_meeting_api/maintenance/erased_feed_sweep.py` |
| `meetings/meeting-api/src/meeting_api/collector/fakes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/fakes.py` |
| `meetings/meeting-api/src/meeting_api/collector/gaps.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/gaps.py` |
| `meetings/meeting-api/src/meeting_api/collector/ingest.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/ingest.py` |
| `meetings/meeting-api/src/meeting_api/collector/link_events.py` | `meetings/meeting-api/vexa_meeting_api/outputs/link/events.py` |
| `meetings/meeting-api/src/meeting_api/collector/meeting_link.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/meeting_link.py` |
| `meetings/meeting-api/src/meeting_api/collector/models.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/models.py` |
| `meetings/meeting-api/src/meeting_api/collector/obs.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/obs.py` |
| `meetings/meeting-api/src/meeting_api/collector/ports.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/ports.py` |
| `meetings/meeting-api/src/meeting_api/collector/projection.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/projection.py` |
| `meetings/meeting-api/src/meeting_api/collector/reader_directory.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/reader_directory.py` |
| `meetings/meeting-api/src/meeting_api/collector/room_plan.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/room_plan.py` |
| `meetings/meeting-api/src/meeting_api/collector/segment_entry.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/segment_entry.py` |
| `meetings/meeting-api/src/meeting_api/collector/share_access.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/access_list.py` |
| `meetings/meeting-api/src/meeting_api/collector/transcript_import.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/import_.py` |
| `meetings/meeting-api/src/meeting_api/config.v1.json` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/config.v1.json` |
| `meetings/meeting-api/src/meeting_api/config_preflight.py` | `meetings/shared/library/vexa_shared/settings_check/` |
| `meetings/meeting-api/src/meeting_api/db.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/db.py` |
| `meetings/meeting-api/src/meeting_api/events.py` | `meetings/meeting-api/vexa_meeting_api/events/bus.py` |
| `meetings/meeting-api/src/meeting_api/identity_token.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/identity_token.py` |
| `meetings/meeting-api/src/meeting_api/join_screenshots/` | `meetings/meeting-api/vexa_meeting_api/outputs/join_screenshots/` |
| `meetings/meeting-api/src/meeting_api/lifecycle/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/README.md` |
| `meetings/meeting-api/src/meeting_api/lifecycle/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/__init__.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/chat_router.py` | `meetings/meeting-api/vexa_meeting_api/outputs/chat/router.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/join_evidence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/evidence.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/machine.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/` |
| `meetings/meeting-api/src/meeting_api/lifecycle/meet_respawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/meet_respawn/decision.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/mount.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/router.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/occurrence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/occurrence.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/provenance.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/provenance.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/receiver.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/receiver.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/reconcile.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/reconcile/` |
| `meetings/meeting-api/src/meeting_api/lifecycle/reconfigure_router.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/reconfigure.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/retry.py` | left: an unused job schedule and an unused retry of joins |
| `meetings/meeting-api/src/meeting_api/lifecycle/stop.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/user_stop.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/stop_router.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/router.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/system_status.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/system_status.py` |
| `meetings/meeting-api/src/meeting_api/lifecycle/webhook.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/status_webhook.py` |
| `meetings/meeting-api/src/meeting_api/meeting_token.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/meeting_token.py` |
| `meetings/meeting-api/src/meeting_api/meeting_url_redaction.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/meeting_url.py` |
| `meetings/meeting-api/src/meeting_api/metrics.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/metrics.py` |
| `meetings/meeting-api/src/meeting_api/obs.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/logs.py` |
| `meetings/meeting-api/src/meeting_api/privacy_label.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/privacy_label.py` |
| `meetings/meeting-api/src/meeting_api/recording_codec.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/codec.py` |
| `meetings/meeting-api/src/meeting_api/recordings/README.md` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/README.md` |
| `meetings/meeting-api/src/meeting_api/recordings/__init__.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/__init__.py` |
| `meetings/meeting-api/src/meeting_api/recordings/adapters.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/` |
| `meetings/meeting-api/src/meeting_api/recordings/deletion.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/deletion.py` |
| `meetings/meeting-api/src/meeting_api/recordings/fakes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/fakes.py` |
| `meetings/meeting-api/src/meeting_api/recordings/jsonb.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/record.py` |
| `meetings/meeting-api/src/meeting_api/recordings/media_metadata.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/media_metadata.py` |
| `meetings/meeting-api/src/meeting_api/recordings/ports.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/ports.py` |
| `meetings/meeting-api/src/meeting_api/recordings/router.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/router.py` |
| `meetings/meeting-api/src/meeting_api/recordings/service.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/` |
| `meetings/meeting-api/src/meeting_api/recordings/shared_access.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/shared_access.py` |
| `meetings/meeting-api/src/meeting_api/recordings/signal_janitor.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/signal_tape_budget.py` |
| `meetings/meeting-api/src/meeting_api/regime.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/regime.py` |
| `meetings/meeting-api/src/meeting_api/release_version.py` | `meetings/meeting-api/vexa_meeting_api/release_version.py` |
| `meetings/meeting-api/src/meeting_api/removed_config.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/removed_config.py` |
| `meetings/meeting-api/src/meeting_api/route_scopes.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/route_scopes.py` |
| `meetings/meeting-api/src/meeting_api/runtime_fault.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/runtime_fault.py` |
| `meetings/meeting-api/src/meeting_api/runtime_signature.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/replay_guard.py` |
| `meetings/meeting-api/src/meeting_api/scheduling/` | left: an unused job schedule and an unused retry of joins |
| `meetings/meeting-api/src/meeting_api/scrub_host_tokens.py` | `meetings/meeting-api/vexa_meeting_api/maintenance/scrub_host_tokens.py` |
| `meetings/meeting-api/src/meeting_api/service_authority/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/authority/README.md` |
| `meetings/meeting-api/src/meeting_api/service_authority/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/__init__.py` |
| `meetings/meeting-api/src/meeting_api/service_authority/adapters.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/` |
| `meetings/meeting-api/src/meeting_api/service_authority/models.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/` |
| `meetings/meeting-api/src/meeting_api/service_authority/ports.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/ports.py` |
| `meetings/meeting-api/src/meeting_api/service_authority/sweep.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/sweep.py` |
| `meetings/meeting-api/src/meeting_api/session_profile/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/README.md` |
| `meetings/meeting-api/src/meeting_api/session_profile/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/__init__.py` |
| `meetings/meeting-api/src/meeting_api/session_profile/profile.py` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/profile.py` |
| `meetings/meeting-api/src/meeting_api/session_profile/router.py` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/router.py` |
| `meetings/meeting-api/src/meeting_api/session_profile/session-profile.v1.schema.json` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/session-profile.v1.schema.json` |
| `meetings/meeting-api/src/meeting_api/session_profile/writer.py` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/storage_s3.py` |
| `meetings/meeting-api/src/meeting_api/sessions/` | `meetings/meeting-api/vexa_meeting_api/meeting/tables/` |
| `meetings/meeting-api/src/meeting_api/signed_hot/` | `meetings/meeting-api/vexa_meeting_api/bots/hot/signed/` |
| `meetings/meeting-api/src/meeting_api/speech_fault.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/speech_fault.py` |
| `meetings/meeting-api/src/meeting_api/statuses.py` | `meetings/meeting-api/vexa_meeting_api/meeting/tables/statuses.py` |
| `meetings/meeting-api/src/meeting_api/subject_ticket.py` | `meetings/meeting-api/vexa_meeting_api/events/subject_ticket.py` |
| `meetings/meeting-api/src/meeting_api/sweeps/` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/` |
| `meetings/meeting-api/src/meeting_api/text_mask.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/text_mask.py` |
| `meetings/meeting-api/src/meeting_api/voice_notes/` | `meetings/meeting-api/vexa_meeting_api/outputs/voice_notes/` |
| `meetings/meeting-api/src/meeting_api/webhooks/README.md` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/README.md` |
| `meetings/meeting-api/src/meeting_api/webhooks/__init__.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/__init__.py` |
| `meetings/meeting-api/src/meeting_api/webhooks/delivery.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/` |
| `meetings/meeting-api/src/meeting_api/webhooks/ledger.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/ledger.py` |
| `meetings/meeting-api/src/meeting_api/webhooks/retry.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/` |
| `meetings/meeting-api/src/meeting_api/webhooks/ssrf.py` | `meetings/shared/library/vexa_shared/outbound_url/` |
| `meetings/meeting-api/src/meeting_api/webhooks/system.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/sink.py` |
| `meetings/meeting-api/src/meeting_api/workspace_write.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/workspace_write.py` |
| `meetings/meeting-api/tests/_segment_auth.py` | `meetings/meeting-api/doubles/signed_entry.py` |
| `meetings/meeting-api/tests/bundle_goldens.py` | `meetings/meeting-api/doubles/bundle_goldens.py` |
| `meetings/meeting-api/tests/collector_contracts.py` | `meetings/meeting-api/doubles/public_api_contract.py` |
| `meetings/meeting-api/tests/conftest.py` | `meetings/meeting-api/doubles/pytest_fixtures.py` |
| `meetings/meeting-api/tests/fixtures/` | `meetings/meeting-api/doubles/fixtures/` |
| `meetings/meeting-api/tests/signed_hot.vectors.json` | `meetings/meeting-api/doubles/signed_hot.vectors.json` |
| `meetings/meeting-api/tests/test_absolute_times.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_absolute_times.py` |
| `meetings/meeting-api/tests/test_admission_queue.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_admission_queue.py` |
| `meetings/meeting-api/tests/test_api_agility.py` | `meetings/meeting-api/tests/test_public_api_hostile_input.py` |
| `meetings/meeting-api/tests/test_artifact_deletion_contract.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_deletion_stamp.py` |
| `meetings/meeting-api/tests/test_auth_session_boot.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_auth_session_storage.py` |
| `meetings/meeting-api/tests/test_authenticated_spawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_signed_in_spawn.py` |
| `meetings/meeting-api/tests/test_auto_join_block.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/tests/test_block_list.py` |
| `meetings/meeting-api/tests/test_auto_join_occurrence_matrix.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_occurrence.py` |
| `meetings/meeting-api/tests/test_auto_join_recording_parity.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/tests/test_records_like_manual.py` |
| `meetings/meeting-api/tests/test_auto_join_sweep.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/tests/test_sweep.py` |
| `meetings/meeting-api/tests/test_billing_treatment.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/tests/test_billing_treatment.py` |
| `meetings/meeting-api/tests/test_bot_accounts.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/tests/test_bot_accounts.py` |
| `meetings/meeting-api/tests/test_bot_accounts_feature.py` | `meetings/meeting-api/vexa_meeting_api/bots/bot_accounts/tests/test_feature_switch.py` |
| `meetings/meeting-api/tests/test_bot_admission.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_admission.py` |
| `meetings/meeting-api/tests/test_bot_booking.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_booking.py` |
| `meetings/meeting-api/tests/test_bot_credentials.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_bot_holds_one_credential.py` |
| `meetings/meeting-api/tests/test_bot_hot.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/tests/test_bot_hot.py` |
| `meetings/meeting-api/tests/test_bot_hot_confirm.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/tests/test_launch_confirm.py` |
| `meetings/meeting-api/tests/test_bot_hot_postgres.py` | `meetings/meeting-api/tests/postgres/test_bot_hot_reads.py` |
| `meetings/meeting-api/tests/test_bot_redis_users.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_workload_redis.py` |
| `meetings/meeting-api/tests/test_bot_spawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_request_bot.py` |
| `meetings/meeting-api/tests/test_bot_storage_key_reuse.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_bot_storage_keys.py` |
| `meetings/meeting-api/tests/test_calendar_feed_allow.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_internal_feed_allow.py` |
| `meetings/meeting-api/tests/test_calendar_sync.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_sync.py` |
| `meetings/meeting-api/tests/test_calendar_sync_edges.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_sync_routes.py` |
| `meetings/meeting-api/tests/test_call_livekit_token.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/tests/test_livekit_token.py` |
| `meetings/meeting-api/tests/test_call_room_ends_with_meeting.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/tests/test_room_ends_with_meeting.py` |
| `meetings/meeting-api/tests/test_call_spawn.py` | `meetings/meeting-api/vexa_meeting_api/meeting/calls/tests/test_call_spawn.py` |
| `meetings/meeting-api/tests/test_callbacks_fail_closed.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_fail_closed.py` |
| `meetings/meeting-api/tests/test_capture_signal_default.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_capture_signal_default.py` |
| `meetings/meeting-api/tests/test_chat_delivery.py` | `meetings/meeting-api/vexa_meeting_api/outputs/chat/tests/test_delivery.py` |
| `meetings/meeting-api/tests/test_collector_api.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_read_routes.py` |
| `meetings/meeting-api/tests/test_collector_health.py` | `meetings/meeting-api/tests/test_health_liveness.py` |
| `meetings/meeting-api/tests/test_completed_artifact_deletion.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_delete_completed.py` |
| `meetings/meeting-api/tests/test_config_contract.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_config_declaration.py` |
| `meetings/meeting-api/tests/test_continue_meeting.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_continue_meeting.py` |
| `meetings/meeting-api/tests/test_contract_conformance.py` | `meetings/meeting-api/tests/test_public_api_contract.py` |
| `meetings/meeting-api/tests/test_db_pool.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_db_pool.py` |
| `meetings/meeting-api/tests/test_db_writer.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_db_writer.py` |
| `meetings/meeting-api/tests/test_delete_booting.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_delete_while_booting.py` |
| `meetings/meeting-api/tests/test_delete_while_finishing.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_delete_while_finishing.py` |
| `meetings/meeting-api/tests/test_env_flags.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_env_flags.py` |
| `meetings/meeting-api/tests/test_erased_feed_sweep.py` | `meetings/meeting-api/vexa_meeting_api/maintenance/tests/test_erased_feed_sweep.py` |
| `meetings/meeting-api/tests/test_eval_segment_bus.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_fixture_publisher_signs.py` |
| `meetings/meeting-api/tests/test_feed_contract.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_live_feed_contract.py` |
| `meetings/meeting-api/tests/test_flows_publish.py` | `meetings/meeting-api/tests/test_meeting_events_published.py` |
| `meetings/meeting-api/tests/test_fts_boot_index_flag.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_search_index_flag.py` |
| `meetings/meeting-api/tests/test_fts_index_guard_pg.py` | `meetings/meeting-api/tests/postgres/test_search_index_single_flight.py` |
| `meetings/meeting-api/tests/test_guest_prelobby_policy.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/meet_respawn/tests/test_guest_prelobby_policy.py` |
| `meetings/meeting-api/tests/test_identity_guard.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_identity_guard.py` |
| `meetings/meeting-api/tests/test_identity_vocabulary.py` | `meetings/meeting-api/tests/test_no_retired_identity_names.py` |
| `meetings/meeting-api/tests/test_ingest.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_ingest.py` |
| `meetings/meeting-api/tests/test_ingest_after_delete.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_ingest_after_delete.py` |
| `meetings/meeting-api/tests/test_join_evidence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/tests/test_classify.py` |
| `meetings/meeting-api/tests/test_join_evidence_node_screenshot.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/tests/test_evidence_location.py` |
| `meetings/meeting-api/tests/test_join_platform_response.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/tests/test_platform_response.py` |
| `meetings/meeting-api/tests/test_join_retry.py` | left: an unused job schedule and an unused retry of joins |
| `meetings/meeting-api/tests/test_join_screenshots.py` | `meetings/meeting-api/vexa_meeting_api/outputs/join_screenshots/tests/test_upload.py` |
| `meetings/meeting-api/tests/test_language_catalog.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_language_catalog.py` |
| `meetings/meeting-api/tests/test_lifecycle_cascade.py` | `meetings/meeting-api/tests/test_meeting_end_to_end.py` |
| `meetings/meeting-api/tests/test_lifecycle_diagnostics.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_end_reasons.py` |
| `meetings/meeting-api/tests/test_lifecycle_durable.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_durable_status.py` |
| `meetings/meeting-api/tests/test_lifecycle_fixtures.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_three_scenarios.py` |
| `meetings/meeting-api/tests/test_lifecycle_http.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_receiver.py` |
| `meetings/meeting-api/tests/test_lifecycle_machine.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_status.py` |
| `meetings/meeting-api/tests/test_lifecycle_newest_bot.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_newest_bot_only.py` |
| `meetings/meeting-api/tests/test_lifecycle_seam.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_hostile_events.py` |
| `meetings/meeting-api/tests/test_link_events.py` | `meetings/meeting-api/vexa_meeting_api/outputs/link/tests/test_events.py` |
| `meetings/meeting-api/tests/test_list_event_order.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_list_order.py` |
| `meetings/meeting-api/tests/test_listen_calls_postgres.py` | `meetings/meeting-api/tests/postgres/test_listen_calls.py` |
| `meetings/meeting-api/tests/test_live_bot_verbs_unattended.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_live_bot_verbs_unattended.py` |
| `meetings/meeting-api/tests/test_main_auto_join_wiring.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_auto_join_loop.py` |
| `meetings/meeting-api/tests/test_main_ensure_fts_index_wiring.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_search_index_loop.py` |
| `meetings/meeting-api/tests/test_max_bots.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_max_bots.py` |
| `meetings/meeting-api/tests/test_mcp_manifest_routes.py` | `meetings/meeting-api/tests/test_tool_manifest_routes.py` |
| `meetings/meeting-api/tests/test_media_metadata.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_media_metadata.py` |
| `meetings/meeting-api/tests/test_meet_guest_prelobby_failure.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/meet_respawn/tests/test_guest_prelobby_failure.py` |
| `meetings/meeting-api/tests/test_meet_respawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/meet_respawn/tests/test_respawn.py` |
| `meetings/meeting-api/tests/test_meeting_annotate.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_annotate.py` |
| `meetings/meeting-api/tests/test_meeting_bundle.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/tests/test_export_import.py` |
| `meetings/meeting-api/tests/test_meeting_bundle_contract.py` | `meetings/meeting-api/vexa_meeting_api/outputs/bundle/tests/test_bundle_contract.py` |
| `meetings/meeting-api/tests/test_meeting_bundle_postgres.py` | `meetings/meeting-api/tests/postgres/test_bundle_export_import.py` |
| `meetings/meeting-api/tests/test_meeting_by_db_id.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_address_by_id.py` |
| `meetings/meeting-api/tests/test_meeting_chat.py` | `meetings/meeting-api/vexa_meeting_api/outputs/chat/tests/test_chat.py` |
| `meetings/meeting-api/tests/test_meeting_deleted_hook.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/tests/test_meeting_deleted.py` |
| `meetings/meeting-api/tests/test_meeting_docs.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_docs.py` |
| `meetings/meeting-api/tests/test_meeting_fact_tickets.py` | `meetings/meeting-api/vexa_meeting_api/events/tests/test_tickets.py` |
| `meetings/meeting-api/tests/test_meeting_host_egress.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_meeting_host.py` |
| `meetings/meeting-api/tests/test_meeting_intent.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_intent.py` |
| `meetings/meeting-api/tests/test_meeting_link.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_meeting_link.py` |
| `meetings/meeting-api/tests/test_meeting_participants.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_participants.py` |
| `meetings/meeting-api/tests/test_meeting_share_access.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_access_list.py` |
| `meetings/meeting-api/tests/test_meeting_token.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_meeting_token.py` |
| `meetings/meeting-api/tests/test_meeting_url_secrets.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/tests/test_meeting_url.py` |
| `meetings/meeting-api/tests/test_meeting_workspace_bind.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_workspace.py` |
| `meetings/meeting-api/tests/test_metrics.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_metrics.py` |
| `meetings/meeting-api/tests/test_native_feed.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_live_feed_single_writer.py` |
| `meetings/meeting-api/tests/test_native_id_api_v1.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_address_by_room.py` |
| `meetings/meeting-api/tests/test_outbound_url_vectors.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_outbound_url_vectors.py` |
| `meetings/meeting-api/tests/test_person_bot_name.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_default_bot_name.py` |
| `meetings/meeting-api/tests/test_pipeline_health.py` | `meetings/meeting-api/tests/test_health_pipeline.py` |
| `meetings/meeting-api/tests/test_planned_meetings.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_planned.py` |
| `meetings/meeting-api/tests/test_planned_upgrade.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_claim_planned.py` |
| `meetings/meeting-api/tests/test_privacy_label.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_privacy_label.py` |
| `meetings/meeting-api/tests/test_reclaim_seam.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_reclaim.py` |
| `meetings/meeting-api/tests/test_recording_capture_clock.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_capture_clock.py` |
| `meetings/meeting-api/tests/test_recording_chunk_after_erase.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_chunk_after_meeting_delete.py` |
| `meetings/meeting-api/tests/test_recording_chunk_during_recording_delete.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_chunk_during_recording_delete.py` |
| `meetings/meeting-api/tests/test_recording_golden.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_master_golden.py` |
| `meetings/meeting-api/tests/test_recording_media_allowlist.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_media_allowlist.py` |
| `meetings/meeting-api/tests/test_recordings.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_upload_finalize.py` |
| `meetings/meeting-api/tests/test_recordings_download.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_download.py` |
| `meetings/meeting-api/tests/test_recordings_list_page.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_list_page.py` |
| `meetings/meeting-api/tests/test_recordings_range.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_range.py` |
| `meetings/meeting-api/tests/test_redis_client_hardening.py` | `meetings/meeting-api/tests/test_source_redis_clients.py` |
| `meetings/meeting-api/tests/test_redis_degraded_startup.py` | `meetings/meeting-api/tests/test_starts_without_redis.py` |
| `meetings/meeting-api/tests/test_redis_workload_acl_boot.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_workload_redis_setting.py` |
| `meetings/meeting-api/tests/test_regime.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_regime.py` |
| `meetings/meeting-api/tests/test_removed_config.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_removed_config.py` |
| `meetings/meeting-api/tests/test_requested_rows_loop.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_unstarted_rows_loop.py` |
| `meetings/meeting-api/tests/test_requested_rows_postgres.py` | `meetings/meeting-api/tests/postgres/test_unstarted_requests.py` |
| `meetings/meeting-api/tests/test_response_secret_projection.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_projection_by_reader.py` |
| `meetings/meeting-api/tests/test_robustness_seam.py` | `meetings/meeting-api/tests/test_faults_and_races.py` |
| `meetings/meeting-api/tests/test_room_history_postgres.py` | `meetings/meeting-api/tests/postgres/test_room_history.py` |
| `meetings/meeting-api/tests/test_room_meeting_owner.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_room_meeting_owner.py` |
| `meetings/meeting-api/tests/test_room_memory.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_room_memory.py` |
| `meetings/meeting-api/tests/test_route_scopes.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_route_scopes.py` |
| `meetings/meeting-api/tests/test_routes_reach_the_edge.py` | `meetings/meeting-api/tests/test_routes_listed_for_gateway.py` |
| `meetings/meeting-api/tests/test_rows_at_the_edge.py` | `meetings/meeting-api/tests/test_stored_rows_as_shown.py` |
| `meetings/meeting-api/tests/test_runtime_callback_signature.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_runtime_signature.py` |
| `meetings/meeting-api/tests/test_runtime_destroy_terminal_e2e.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_workload_destroyed.py` |
| `meetings/meeting-api/tests/test_runtime_fault.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/tests/test_runtime_fault.py` |
| `meetings/meeting-api/tests/test_scheduling.py` | left: an unused job schedule and an unused retry of joins |
| `meetings/meeting-api/tests/test_scrub_host_tokens_postgres.py` | `meetings/meeting-api/tests/postgres/test_scrub_host_tokens.py` |
| `meetings/meeting-api/tests/test_seat_count_postgres.py` | `meetings/meeting-api/tests/postgres/test_seat_count.py` |
| `meetings/meeting-api/tests/test_segment_entry_auth.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_segment_entry_signed.py` |
| `meetings/meeting-api/tests/test_segment_entry_malformed.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_segment_entry_malformed.py` |
| `meetings/meeting-api/tests/test_segment_unsigned_refused.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_segment_entry_unsigned.py` |
| `meetings/meeting-api/tests/test_service_authority.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/tests/test_authority.py` |
| `meetings/meeting-api/tests/test_service_denial_passthrough.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/tests/test_denial_message.py` |
| `meetings/meeting-api/tests/test_service_provenance.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_provenance.py` |
| `meetings/meeting-api/tests/test_session_profile.py` | `meetings/meeting-api/vexa_meeting_api/bots/session_profile/tests/test_write_back.py` |
| `meetings/meeting-api/tests/test_shared_transcript_read.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_shared_transcript_read.py` |
| `meetings/meeting-api/tests/test_signal_tapes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_signal_tapes.py` |
| `meetings/meeting-api/tests/test_signed_hot.py` | `meetings/meeting-api/vexa_meeting_api/bots/hot/signed/tests/test_signed_hot.py` |
| `meetings/meeting-api/tests/test_signed_in_profile.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_signed_in_profile.py` |
| `meetings/meeting-api/tests/test_single_flight.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_single_flight.py` |
| `meetings/meeting-api/tests/test_slim_meetings_list.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_list_page.py` |
| `meetings/meeting-api/tests/test_speech_fault.py` | `meetings/meeting-api/vexa_meeting_api/doors/outbound/tests/test_speech_fault.py` |
| `meetings/meeting-api/tests/test_start_in_a_stale_room_postgres.py` | `meetings/meeting-api/tests/postgres/test_start_in_stale_room.py` |
| `meetings/meeting-api/tests/test_stop_is_stop.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/tests/test_stop_is_final.py` |
| `meetings/meeting-api/tests/test_stop_route.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/tests/test_stop_route.py` |
| `meetings/meeting-api/tests/test_stream_retention.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_stream_retention.py` |
| `meetings/meeting-api/tests/test_stress_seam.py` | `meetings/meeting-api/tests/test_heavy_load.py` |
| `meetings/meeting-api/tests/test_system_webhook.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/tests/test_system_webhook.py` |
| `meetings/meeting-api/tests/test_system_webhook_pre_active.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/tests/test_from_request_on.py` |
| `meetings/meeting-api/tests/test_system_webhook_targets.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/tests/test_targets.py` |
| `meetings/meeting-api/tests/test_transcript_access_single_source.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_one_access_rule.py` |
| `meetings/meeting-api/tests/test_transcript_gaps.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_transcript_gaps.py` |
| `meetings/meeting-api/tests/test_transcript_import.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_import.py` |
| `meetings/meeting-api/tests/test_transcript_merge.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_read_merge.py` |
| `meetings/meeting-api/tests/test_transcript_owner_scope.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_owner_scope.py` |
| `meetings/meeting-api/tests/test_transcript_search.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_search.py` |
| `meetings/meeting-api/tests/test_transcript_share.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_share_link.py` |
| `meetings/meeting-api/tests/test_transcription_language.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_transcription_language.py` |
| `meetings/meeting-api/tests/test_tx_scope.py` | `meetings/meeting-api/tests/test_source_transaction_scope.py` |
| `meetings/meeting-api/tests/test_voice_note.py` | `meetings/meeting-api/vexa_meeting_api/outputs/voice_notes/tests/test_voice_note.py` |
| `meetings/meeting-api/tests/test_voice_note_limits.py` | `meetings/meeting-api/vexa_meeting_api/outputs/voice_notes/tests/test_limits.py` |
| `meetings/meeting-api/tests/test_voice_note_recorder.py` | `meetings/meeting-api/vexa_meeting_api/outputs/voice_notes/tests/test_recorder.py` |
| `meetings/meeting-api/tests/test_wait_for_signal.py` | `meetings/meeting-api/vexa_meeting_api/outputs/link/tests/test_wait_for_signal.py` |
| `meetings/meeting-api/tests/test_webhook_delivery.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_delivery.py` |
| `meetings/meeting-api/tests/test_webhook_identity.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_status_webhook_identity.py` |
| `meetings/meeting-api/tests/test_webhook_ledger.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_ledger.py` |
| `meetings/meeting-api/tests/test_webhook_one_guard.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_guard_on_every_delivery.py` |
| `meetings/meeting-api/tests/test_webhook_seam.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_retry_backoff.py` |
| `meetings/meeting-api/tests/test_webhook_signing.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_signing.py` |
| `meetings/meeting-api/tests/test_webhook_ssrf.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_ssrf.py` |
| `meetings/meeting-api/tests/test_webhook_wiring.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_customer_webhook.py` |
| `meetings/meeting-api/tests/test_workspace_bind_requires_write.py` | `meetings/meeting-api/vexa_meeting_api/doors/inbound/tests/test_workspace_write.py` |
| `meetings/meeting-api/tests/test_xtenant_isolation.py` | `meetings/meeting-api/tests/test_no_cross_account_reads.py` |
| `meetings/meeting-api/tests/webhook_wire_scenario.py` | `meetings/meeting-api/doubles/webhook_wire_scenario.py` |
| `meetings/runtime/.dockerignore` | `.dockerignore` |
| `meetings/runtime/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/runtime/src/runtime_kernel/README.md` | `meetings/runtime/vexa_runtime/README.md` |
| `meetings/runtime/src/runtime_kernel/__init__.py` | `meetings/runtime/vexa_runtime/__init__.py` |
| `meetings/runtime/src/runtime_kernel/__main__.py` | `meetings/runtime/vexa_runtime/__main__.py` |
| `meetings/runtime/src/runtime_kernel/api.py` | `meetings/runtime/vexa_runtime/app.py` |
| `meetings/runtime/src/runtime_kernel/backend.py` | `meetings/runtime/vexa_runtime/backends/port.py` |
| `meetings/runtime/src/runtime_kernel/callbacks.py` | `meetings/runtime/vexa_runtime/workload/events.py` |
| `meetings/runtime/src/runtime_kernel/caller_auth.py` | `meetings/runtime/vexa_runtime/service/caller_auth.py` |
| `meetings/runtime/src/runtime_kernel/clock.py` | `meetings/runtime/vexa_runtime/workload/clock.py` |
| `meetings/runtime/src/runtime_kernel/config.v1.json` | `meetings/runtime/vexa_runtime/service/config.v1.json` |
| `meetings/runtime/src/runtime_kernel/config_preflight.py` | `meetings/runtime/vexa_runtime/service/declared_settings.py` |
| `meetings/runtime/src/runtime_kernel/docker_backend.py` | `meetings/runtime/vexa_runtime/backends/docker/backend.py` |
| `meetings/runtime/src/runtime_kernel/enforcement.py` | `meetings/runtime/vexa_runtime/workload/limits.py` |
| `meetings/runtime/src/runtime_kernel/isolation.py` | `meetings/runtime/vexa_runtime/backends/process/identity.py` |
| `meetings/runtime/src/runtime_kernel/k8s_backend.py` | `meetings/runtime/vexa_runtime/backends/k8s/backend.py` |
| `meetings/runtime/src/runtime_kernel/kernel.py` | `meetings/runtime/vexa_runtime/workload/runtime.py` |
| `meetings/runtime/src/runtime_kernel/metrics.py` | `meetings/runtime/vexa_runtime/service/metrics.py` |
| `meetings/runtime/src/runtime_kernel/models.py` | `meetings/runtime/vexa_runtime/spec/shapes.py` |
| `meetings/runtime/src/runtime_kernel/mounts.py` | `meetings/runtime/vexa_runtime/spec/mounts.py` |
| `meetings/runtime/src/runtime_kernel/obs.py` | `meetings/runtime/vexa_runtime/service/logs.py` |
| `meetings/runtime/src/runtime_kernel/pg_password_rotate.py` | `meetings/runtime/vexa_runtime/ops/pg_password_rotate.py` |
| `meetings/runtime/src/runtime_kernel/pod_scheduling.py` | `meetings/runtime/vexa_runtime/backends/k8s/placement.py` |
| `meetings/runtime/src/runtime_kernel/process_backend.py` | `meetings/runtime/vexa_runtime/backends/process/backend.py` |
| `meetings/runtime/src/runtime_kernel/profiles.py` | `meetings/runtime/vexa_runtime/profiles/deployment.py` |
| `meetings/runtime/src/runtime_kernel/release_version.py` | `meetings/runtime/vexa_runtime/version.py` |
| `meetings/runtime/src/runtime_kernel/scheduler.py` | `meetings/runtime/vexa_runtime/scheduler/scheduler.py` |
| `meetings/runtime/src/runtime_kernel/seccomp-userns.LICENSE.txt` | `meetings/runtime/vexa_runtime/backends/process/seccomp-userns.LICENSE.txt` |
| `meetings/runtime/src/runtime_kernel/seccomp-userns.json` | `meetings/runtime/vexa_runtime/backends/process/seccomp-userns.json` |
| `meetings/runtime/src/runtime_kernel/store.py` | `meetings/runtime/vexa_runtime/workload/store.py` |
| `meetings/runtime/src/runtime_kernel/userns.py` | `meetings/runtime/vexa_runtime/backends/process/userns.py` |
| `meetings/runtime/src/runtime_kernel/workload_env.py` | `meetings/runtime/vexa_runtime/spec/env.py` |
| `meetings/runtime/tests/test_worker_image.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/runtime/tests/test_worker_naming.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/checks/eval/src/counting_replay.py` | left: notes and one-off measurements that nothing reads |
| `meetings/shared/checks/eval/voice-note-e2e/browser.mjs` | left: notes and one-off measurements that nothing reads |
| `meetings/shared/contracts/ws.v1/golden/HomeComposed.new.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/HomeItem.prepared.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/MeetingSignals.batch.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/Notification.bot-joined.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/Notification.chat-shared.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/Notification.workspace-invited.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/NotificationRead.all.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/NotificationUpdate.accepted.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/Rail.added.json` | left: messages of the terminal's home page and of transcript signals, which left |
| `meetings/shared/contracts/ws.v1/golden/SubscribeRequest.signals.json` | `meetings/shared/contracts/ws.v1/golden/SubscribeRequest.streams.json` |
| `meetings/shared/deploy/bank-profile/README.md` | `meetings/shared/deploy/helm/tests/hardened-cluster/README.md` |
| `meetings/shared/deploy/bank-profile/manifests/README.md` | `meetings/shared/deploy/helm/tests/hardened-cluster/manifests/README.md` |
| `meetings/shared/deploy/bank-profile/manifests/bank-ext.yaml` | `meetings/shared/deploy/helm/tests/hardened-cluster/manifests/outside-services.yaml` |
| `meetings/shared/deploy/bank-profile/manifests/platform.yaml` | `meetings/shared/deploy/helm/tests/hardened-cluster/manifests/platform.yaml` |
| `meetings/shared/deploy/bank-profile/run.sh` | `meetings/shared/deploy/helm/tests/hardened-cluster/run.sh` |
| `meetings/shared/deploy/bank-profile/stub/README.md` | `meetings/shared/deploy/helm/tests/hardened-cluster/stub/README.md` |
| `meetings/shared/deploy/bank-profile/stub/journey.py` | `meetings/shared/deploy/helm/tests/hardened-cluster/stub/journey.py` |
| `meetings/shared/deploy/bank-profile/stub/stub.py` | `meetings/shared/deploy/helm/tests/hardened-cluster/stub/server.py` |
| `meetings/shared/deploy/bank-profile/values-bank.yaml` | `meetings/shared/deploy/helm/tests/hardened-cluster/values.yaml` |
| `meetings/shared/deploy/bin/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/shared/deploy/bin/claude-creds-sync/` | left: a copy of an agent's sign-in, which left with the agent |
| `meetings/shared/deploy/compose/llm-shim/` | left: the model proxy of the agent |
| `meetings/shared/deploy/compose/searxng/` | left: the web search of the agent |
| `meetings/shared/deploy/compose/tests/dispatch_key_wiring_test.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/compose/tests/flows_wiring_test.py` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `meetings/shared/deploy/compose/tests/git_key_mount_wiring_test.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/compose/tests/session_store_wiring_test.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/compose/tests/workspace_store_wiring_test.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/dashboards/` | left: the adoption panel for Grafana, which read tables of products that left |
| `meetings/shared/deploy/helm/charts/vexa/templates/_workspace-store.tpl` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/adoption-panel.yaml` | left: the adoption panel for Grafana, which read tables of products that left |
| `meetings/shared/deploy/helm/charts/vexa/templates/configmap-s3-client.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/meeting-api/configmap-s3-client.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/crm.yaml` | left: the CRM, which left the repository |
| `meetings/shared/deploy/helm/charts/vexa/templates/daemonset-bot-seccomp.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/daemonset-bot-seccomp.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-admin-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-agent-api.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-dashboard.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/dashboard/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-gateway.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/gateway/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-livekit.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/livekit/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-mcp.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/mcp/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-meeting-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/meeting-api/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-model-proxy.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-pgbouncer.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/pgbouncer-deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/deployment.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-signals.yaml` | left: the transcript signals service, which left |
| `meetings/shared/deploy/helm/charts/vexa/templates/deployment-terminal.yaml` | left: the terminal client, which left; the dashboard is the web client |
| `meetings/shared/deploy/helm/charts/vexa/templates/fact-seal-keys.yaml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `meetings/shared/deploy/helm/charts/vexa/templates/flows.yaml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `meetings/shared/deploy/helm/charts/vexa/templates/identity-keys.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/keys/gateway-signing.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/ingress.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/network/ingress.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/job-agent-sessions.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/job-migrations.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/job-migrations.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/job-postgres-password.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/postgres-job-password.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/job-workspaces-s3-migrate.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/networkpolicy-flows.yaml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `meetings/shared/deploy/helm/charts/vexa/templates/networkpolicy-namespace.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/network/namespace.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/networkpolicy-workloads.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/network/workloads.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/networkpolicy.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/network/ingress-services.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/pvc-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-pvc.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/rbac-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/rbac.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/secret-agent-sessions.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-admin-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-agent-api.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-dashboard.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/dashboard/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-gateway.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/gateway/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-livekit.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/livekit/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-mcp.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/mcp/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-meeting-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/meeting-api/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-pgbouncer.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/pgbouncer-service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-postgres.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/postgres-service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/service.yaml` |
| `meetings/shared/deploy/helm/charts/vexa/templates/service-terminal.yaml` | left: the terminal client, which left; the dashboard is the web client |
| `meetings/shared/deploy/helm/charts/vexa/templates/statefulset-postgres.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/postgres-statefulset.yaml` |
| `meetings/shared/deploy/lite/bin/vexa-agent-worker` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/bin/zero-login-warning` | left: the terminal client, which left; the dashboard is the web client |
| `meetings/shared/deploy/lite/tests/bot_browsers.py` | `meetings/shared/deploy/lite/tests/live/bot_browsers.py` |
| `meetings/shared/deploy/lite/tests/bot_displays.py` | `meetings/shared/deploy/lite/tests/live/bot_displays.py` |
| `meetings/shared/deploy/lite/tests/child_identities.py` | `meetings/shared/deploy/lite/tests/live/child_identities.py` |
| `meetings/shared/deploy/lite/tests/concurrent-bots.sh` | `meetings/shared/deploy/lite/tests/live/concurrent-bots.sh` |
| `meetings/shared/deploy/lite/tests/model-catalog-boot.sh` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/program_environments.py` | `meetings/shared/deploy/lite/tests/live/program_environments.py` |
| `meetings/shared/deploy/lite/tests/service_checks.py` | `meetings/shared/deploy/lite/tests/live/service_checks.py` |
| `meetings/shared/deploy/lite/tests/test_admin_token.py` | `meetings/shared/deploy/lite/tests/offline/test_admin_token.py` |
| `meetings/shared/deploy/lite/tests/test_child_isolation.py` | `meetings/shared/deploy/lite/tests/offline/test_child_isolation.py` |
| `meetings/shared/deploy/lite/tests/test_contract_schemas.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/test_database_password.py` | `meetings/shared/deploy/lite/tests/offline/test_database_password.py` |
| `meetings/shared/deploy/lite/tests/test_dispatch_signing_key.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/test_env_file_hygiene.py` | `meetings/shared/deploy/lite/tests/offline/test_env_file_hygiene.py` |
| `meetings/shared/deploy/lite/tests/test_first_run_signin.py` | `meetings/shared/deploy/lite/tests/offline/test_first_run_signin.py` |
| `meetings/shared/deploy/lite/tests/test_image_by_path_reads.py` | `meetings/shared/deploy/lite/tests/offline/test_image_by_path_reads.py` |
| `meetings/shared/deploy/lite/tests/test_image_supply.py` | `meetings/shared/deploy/lite/tests/offline/test_image_supply.py` |
| `meetings/shared/deploy/lite/tests/test_model_catalog_env.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/test_runtime_environment.py` | `meetings/shared/deploy/lite/tests/offline/test_runtime_environment.py` |
| `meetings/shared/deploy/lite/tests/test_service_checks.py` | `meetings/shared/deploy/lite/tests/offline/test_service_checks.py` |
| `meetings/shared/deploy/lite/tests/test_session_store.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/test_storage_credentials.py` | `meetings/shared/deploy/lite/tests/offline/test_storage_credentials.py` |
| `meetings/shared/deploy/lite/tests/test_storage_where.py` | `meetings/shared/deploy/lite/tests/offline/test_storage_where.py` |
| `meetings/shared/deploy/lite/tests/test_terminal_secret.py` | `meetings/shared/deploy/lite/tests/offline/test_dashboard_secret.py` |
| `meetings/shared/deploy/lite/tests/test_workspace_store.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/shared/deploy/lite/tests/test_zero_login_warning.py` | left: the terminal client, which left; the dashboard is the web client |
| `meetings/shared/deploy/storage/tests/test_storage_init_sessions.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `meetings/transcription/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/transcription/src/transcription/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `meetings/transcription/src/transcription/__init__.py` | `meetings/transcription/vexa_transcription/__init__.py` |
| `meetings/transcription/src/transcription/__main__.py` | `meetings/transcription/vexa_transcription/__main__.py` |
| `meetings/transcription/src/transcription/main.py` | `meetings/transcription/vexa_transcription/app.py` |
| `meetings/transcription/src/transcription/release_version.py` | `meetings/transcription/vexa_transcription/version.py` |
| `shared/checks/arch-dsl.mjs` | `shared/checks/tree/arch-dsl.mjs` |
| `shared/checks/arch-report.mjs` | `shared/checks/tree/arch-report.mjs` |
| `shared/checks/arch-viz.mjs` | `shared/checks/tree/arch-viz.mjs` |
| `shared/checks/changelog-collect.mjs` | `shared/checks/release/changelog-collect.mjs` |
| `shared/checks/check-brain-meetings.mjs` | `shared/checks/across-systems/brain-meetings.mjs` |
| `shared/checks/check-brain-meetings.test.mjs` | `shared/checks/across-systems/tests/brain-meetings.test.mjs` |
| `shared/checks/check-calm.mjs` | `shared/checks/tree/calm.mjs` |
| `shared/checks/check-docs-links.mjs` | `shared/checks/tree/docs-links.mjs` |
| `shared/checks/check-docs-links.test.mjs` | `shared/checks/tree/tests/docs-links.test.mjs` |
| `shared/checks/check-domain-doors.mjs` | `shared/checks/tree/domain-doors.mjs` |
| `shared/checks/check-domain-doors.test.mjs` | `shared/checks/tree/tests/domain-doors.test.mjs` |
| `shared/checks/check-host-demands.mjs` | `shared/checks/tree/host-demands.mjs` |
| `shared/checks/check-host-demands.test.mjs` | `shared/checks/tree/tests/host-demands.test.mjs` |
| `shared/checks/check-internal-words.mjs` | `shared/checks/words/internal-words.mjs` |
| `shared/checks/check-internal-words.test.mjs` | `shared/checks/words/tests/internal-words.test.mjs` |
| `shared/checks/check-isolation-py.mjs` | `shared/checks/tree/isolation-py.mjs` |
| `shared/checks/check-isolation.test.mjs` | left: checks of an earlier way of working |
| `shared/checks/check-parity.mjs` | `shared/checks/tree/parity.mjs` |
| `shared/checks/check-parity.test.mjs` | `shared/checks/tree/tests/parity.test.mjs` |
| `shared/checks/check-product-version.mjs` | `shared/checks/release/product-version.mjs` |
| `shared/checks/check-product-version.test.mjs` | `shared/checks/release/tests/product-version.test.mjs` |
| `shared/checks/check-python-licenses.mjs` | `shared/checks/release/python-licenses.mjs` |
| `shared/checks/check-python-licenses.test.mjs` | `shared/checks/release/tests/python-licenses.test.mjs` |
| `shared/checks/check-vendor-payload.mjs` | `shared/checks/tree/vendor-payload.mjs` |
| `shared/checks/check-vendor-payload.test.mjs` | `shared/checks/tree/tests/vendor-payload.test.mjs` |
| `shared/checks/compose-terminal-mail.test.mjs` | left: checks of an earlier way of working |
| `shared/checks/contribution-rights-gate.mjs` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `shared/checks/contribution-rights-gate.test.mjs` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `shared/checks/dco-range.mjs` | `shared/checks/release/dco-range.mjs` |
| `shared/checks/dco-range.test.mjs` | `shared/checks/release/tests/dco-range.test.mjs` |
| `shared/checks/docs-current-gate.mjs` | left: checks of an earlier way of working |
| `shared/checks/domain-doors.allow.json` | `shared/checks/settings/domain-doors.allow.json` |
| `shared/checks/gate-error-text.test.mjs` | `shared/checks/tests/gate-error-text.test.mjs` |
| `shared/checks/gate-readme-ignored.test.mjs` | `shared/checks/tests/gate-readme-ignored.test.mjs` |
| `shared/checks/gates.test.mjs` | `shared/checks/tests/gates.test.mjs` |
| `shared/checks/host-demands.json` | `shared/checks/settings/host-demands.json` |
| `shared/checks/image-lockfile.test.mjs` | `shared/checks/release/tests/image-lockfile.test.mjs` |
| `shared/checks/image-user.test.mjs` | `shared/checks/release/tests/image-user.test.mjs` |
| `shared/checks/import-graph.mjs` | `shared/checks/tree/import-graph.mjs` |
| `shared/checks/infra-image-digest.test.mjs` | `shared/checks/release/tests/infra-image-digest.test.mjs` |
| `shared/checks/internal-words.allow.json` | `shared/checks/settings/internal-words.allow.json` |
| `shared/checks/lite-entrypoint-exports.test.mjs` | `shared/checks/tests/lite-entrypoint-exports.test.mjs` |
| `shared/checks/merge-card-gate.mjs` | left: checks of an earlier way of working |
| `shared/checks/merge-card-gate.test.mjs` | left: checks of an earlier way of working |
| `shared/checks/npm-locks.mjs` | `shared/checks/release/npm-locks.mjs` |
| `shared/checks/pinned-images.mjs` | `shared/checks/release/pinned-images.mjs` |
| `shared/checks/pre-push-hook.test.mjs` | `shared/checks/hooks/tests/pre-push-hook.test.mjs` |
| `shared/checks/preset-superseded.py` | left: checks of an earlier way of working |
| `shared/checks/product-version.allow.json` | `shared/checks/settings/product-version.allow.json` |
| `shared/checks/publish-edge.test.mjs` | `shared/checks/tests/publish-edge.test.mjs` |
| `shared/checks/registry-candidate-validate.mjs` | `shared/checks/release/registry-candidate-validate.mjs` |
| `shared/checks/registry-candidate-validate.test.mjs` | `shared/checks/release/tests/registry-candidate-validate.test.mjs` |
| `shared/checks/registry-manifest-alias.mjs` | `shared/checks/release/registry-manifest-alias.mjs` |
| `shared/checks/release-value-gate.mjs` | left: checks of an earlier way of working |
| `shared/checks/release-witness-gate.mjs` | `shared/checks/release/release-witness-gate.mjs` |
| `shared/checks/release-witness-gate.test.mjs` | `shared/checks/release/tests/release-witness-gate.test.mjs` |
| `shared/checks/release-witness-script.mjs` | `shared/checks/release/release-witness-script.mjs` |
| `shared/checks/release-witness-template.mjs` | `shared/checks/release/release-witness-template.mjs` |
| `shared/checks/release/candidate-image-map.test.mjs` | `shared/checks/release/tests/candidate-image-map.test.mjs` |
| `shared/checks/release/dockerhub-tag-audit.test.mjs` | `shared/checks/release/tests/dockerhub-tag-audit.test.mjs` |
| `shared/checks/release/image-names.test.mjs` | `shared/checks/release/tests/image-names.test.mjs` |
| `shared/checks/release/release-validate-gating.test.mjs` | `shared/checks/release/tests/release-candidate-gating.test.mjs` |
| `shared/checks/release/version.test.mjs` | `shared/checks/release/tests/version.test.mjs` |
| `shared/checks/sbom.mjs` | `shared/checks/release/sbom.mjs` |
| `shared/checks/sbom.test.mjs` | `shared/checks/release/tests/sbom.test.mjs` |
| `shared/checks/schema_digest.py` | `shared/checks/tree/schema_digest.py` |
| `shared/checks/seals/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `shared/checks/seals/contracts.seal.json` | `meetings/shared/checks/seals/contracts.json` |
| `shared/checks/seals/schema.seal.json` | `meetings/shared/checks/seals/schema.json` |
| `shared/checks/sync-carve.sh` | left: a script that published a part of the tree elsewhere; nothing called it |
| `shared/checks/test-tree.mjs` | `shared/checks/tests/test-tree.mjs` |
| `shared/checks/test-tree.test.mjs` | `shared/checks/tests/test-tree.test.mjs` |
| `shared/checks/workflows.test.mjs` | `shared/checks/release/tests/workflows.test.mjs` |
| `shared/docs/CONTROL-PLANE.md` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/WORKSPACES.md` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/assets/architecture.svg` | left: a drawing of an earlier architecture; `shared/docs/ARCHITECTURE.md` has the present one |
| `shared/docs/changelog.d/0-crm-outbox-wiring.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0-flows-mail-authserv-id.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0-one-version-source.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0-seal-oidc-room-payer.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0-terminal-page-policy.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0000-fetch-error-text.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0000-model-scope-default.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0000-one-auth-path.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0000-start-errors.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0000-subscription-token-proxy.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-21c-zoom-host-meeting-in-progress.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-b8-index-concurrently.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car16-push-taint.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car20-room-principal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car23-review-fixes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car24-review-fixes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car24b-chat-rate-limit.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car26-safe-defaults.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car27-jitsi-deaf-lane.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car29-guard-log-redaction.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car32-fts-guard-scopes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car34-push-readers-claim.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car35-merge-account.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car36-privacy-sentence.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car37-model-proxy.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car38-terminal-hardening.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car39-safe-defaults.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car40-egress-pins.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car41-m5-retention.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car41-s03-2-sentence.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car41-sensor-grants.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car42-crm-identity.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car43-workspace-hardening.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car44-chat-delivery.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car44-fact-seal-keys.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car45-flows-scoped-tokens.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car46-bank-fixes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car46-enterprise-install.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car48-meeting-url-egress.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car49-post-freeze-features.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car51-gate-fixes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car52-photos-storage-account.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car53-turn-spend.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car54-canvas-origin.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-card-requester-generic-create.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-draft-press-binds-draft.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-flows-egress.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-flows-helm-config.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-calls.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-folder-import.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-icon.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-meeting-notes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-pins.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-templates.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-h10-turn-commits.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-mail-inapp-dkim.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-mail-name-dotted-names.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-mail-reply-refs-bound.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-removed-member-unit-ends.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-secret-mount-content.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-third-party-image-pins.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car55-versitygw-1-9.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car56-style-attributes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car57-subject-tickets.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car59-room-follows-workspace.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car61a-claude-code-traffic.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car61a-platform-requirements.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-car61a-runtime-non-root.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-cards-refs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-flows-boot-door.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-s1b-shared-default-deny.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/0134-transcription-languages-endpoint.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1089-gmeet-chat-lands.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1089-gmeet-chat.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1118-meet-join-refused.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1641-chat-title-marker.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1772-native-sdk-evaluation.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1780-teams-prejoin-name.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-agent-tier-admission.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-agent-tier-allow.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-bot-onnx-threads.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-broker-prefix-scheme.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-budgets-policy.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-calendar-notify-default-off.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-calendar-write-drafts.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-call-blur.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-call-dock.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-call-forensics.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-calm-chat-faults.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-catalog-allowed-subjects.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-at-mentions.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-folders.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-forget-fix.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-history-restart.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-image-attachments.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-chat-multiselect.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-collab-live.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-connections-broker.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-connections-reliability.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-credits.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-crm-cross-org-answers.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-crm-registry.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-db-schema-flows.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-declutter.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-default-target.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desk-closed.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d1-agent.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d1-calls.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d1-crm.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d1-presence.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d1-terminal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d2-crm.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-d2-terminal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-desktop-docs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-dictation-send-reset.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-docs-gaps-013.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-entity-unicode.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-feature-switches.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-flows-absorb-routines.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-flows-phase0.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-flows-sensors.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-flows-submit-shape.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-folder-drop-workspace.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-friction-admitted-migration.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-git-provider-port.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-global-mail.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-gmail-links-faults.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-helm-openshift-profile.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-helm-session-schema-install.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-home-stream.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-home2-attention.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-home2-terminal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-image-names.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-invite-links.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-livekit-calls.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-llm-spend-cap.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-mcp-in-gateway.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-mcp-tool-visibility.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-actions.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-one-note.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-prep-home-prepare.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-tools-fix.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-ui.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-meeting-view-notice.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-member-settings.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-migrations-before-rollout.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-model-pick-applies.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-new-user-sharing.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-no-global-setup.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-notifications-actions.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-notifications.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-one-credential-store.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-one-mcp.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-org-object.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-page-actions-resolved.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-paste-chips.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-people.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-person-photos.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-personal-crm.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-pinned-pages.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-prod-compat.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-public-profiles.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-queued-bubble.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-r0-hygiene.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-r1-rooms-backend.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-remember-model-pick.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-rich-pages.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-room-calendar.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-router-v0.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-routine-scope-fix.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-routines-once-c2-tz.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-routines-once.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-session-store.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-sessions-own-storage.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-sessions-share-fork.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-shared-chat-one-stream.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-shared-turn-scope.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-signin-allow-list.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-small-defects-1014.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-stop-bot-504.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-stt-no-hol-blocking.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-stt-overload-backoff.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-stt-quality-0134.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-stt-reconfirm.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-test-users.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-trace-every-hop.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-transcript-signals-agent.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-transcript-signals-service.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-transcript-signals-ui.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-transcript-signals-ws.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-turn-context-fix.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-universal-refs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-upgrade-guide-0133.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-upgrade-guide-schema.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-voice-note-browser.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-voice-note-limits.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-voice-note-tool.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-voice-notes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-access.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-forget.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-identity.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-states.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-status.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-workspace-templates.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1783-writeback-names.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-admin-instance-internal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-admin-token-no-default.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-admin-user-credentials.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-agent-budget-dials-reach-workers.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-agent-output-cap.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-authenticated-bot-hosts.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-authenticated-bot-store-at-boot.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-bot-browser-sandbox.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-bot-session-read-only.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-bot-session-token.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-chat-session-bound.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-compose-workload-networks.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-connections-minutes-mcp.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-customer-stt-endpoint.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-db-password-required.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-delegated-meeting-reads.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-delegation-opt-in.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-delegation-refresh.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-dispatch-signing-key.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-erased-feed-sweep.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-flows-db-verify-ca.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-flows-key-existing-secret.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-flows-worker-regime.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-helm-database-password.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-helm-default-deny.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-k8s-workload-names.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-lite-child-identities.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-lite-database-password.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-lite-tool-manifest.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-mail-relay-tls.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-mcp-callback-routes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-meeting-path-parameters.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-minutes-connections-and-chat.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-minutes-full-transcript.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-minutes-transcript-playback.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-model-endpoint-default.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-non-root-images.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-oauth-subject-binding.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-oauth-verified-email.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-onboarding-research.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-openai-agent-own-endpoint.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-outbound-url-guard.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-own-endpoint-own-key.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-person-verbs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-product-agent-tools.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-provider-402-once.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-redis-workload-users.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-route-and-tool-manifests-sealed.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-runtime-caller-credential.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-segments-own-meeting.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signed-identity-one-mcp.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-link-once.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-link-origin.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-link-rate-limit.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-open-opt-in.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-secret.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-signin-wildcard-operator-only.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-spawned-pod-placement.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-spawned-workload-hardening.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-storage-root-credentials.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-teams-enterprise-link.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-typed-refusals.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-upload-session-bound.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-user-webhook-response.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-worker-governed-skills.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-worker-token-private.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-worker-tools-user.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-workspace-ceiling.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-workspace-git-runs-only-platform-programs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1784-ws-key-scopes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1797-model-choice.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1798-audio-download.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1799-chat-drop.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1800-terminal-design.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1801-meeting-share.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1802-meeting-bundle.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1803-connections-health.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1805-entity-sources-and-company-tier.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1806-highlight-cursor.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1807-gateway-validate-retry.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1808-terminal-design-surfaces.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1810-signin-external-only.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1811-friction-dedup.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1812-provider-web-url.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1813-refusal-remedy.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1814-routine-refusal-pause.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1815-agent-sources-event.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1818-git-remotes-gitlab.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1819-mail-any-imap-server.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1820-helm-capture-signal-off.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1821-calendar-internal-feeds-autojoin-block.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1822-transcription-language.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1823-generic-oidc-signin.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1824-helm-agent-tools.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1826-report-friction-via-chat.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1827-navigator-calls.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1828-empty-chat-email-calendar-suggestions.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1829-rail-pin-hide-delete.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1830-paste-meeting-link-sends-bot.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1831-call-rename.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1832-navigator-workspace-opens-readme.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1833-chat-drop-meeting-bundle.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1835-admin-account.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1836-meeting-one-view.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1837-meeting-chip.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1838-desk-to-personal.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1839-delete-a-page.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1841-admin-account-functions.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1859-bot-cpu-limit.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1863-versitygw-1-10-searxng.md` | left: the web search of the agent |
| `shared/docs/changelog.d/1895-f2-input-limits.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1922-one-key-scope.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1924-saved-stt-endpoint-checked.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/1968-list-index-served.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/2094-gmeet-guest-step-every-knock.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/2097-hot-bots.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/58-unattended-live-bot-verbs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/62-host-demand-removals.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/agent-context-budget.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/api-key-hash.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/bot-admission-ceiling.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/bot-admission-queue.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/bot-bookings.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/bot-limits-object.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/call-person.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/call-shared-screen-audio.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/car28-calm-1-2.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/car50-meeting-url-secrets.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/car60-session-role-grant.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/car61b-bank-profile.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/car63-bank-profile-findings.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/chart-extra-ca.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/db-startup-probes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/live-latency.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/meet-join-notices.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/o1-reach.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/perf-s1-1017.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/qb5-fast-intent-router.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/qualified-file-refs.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s1c-crm-field-classes.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s1d-private-data-hold.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s1e-security-floor.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s3-one-person-many-addresses.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s5-card-core.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/s7-readme-page.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/seat-count.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/stt-slow-no-audio-drop.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/teams-bare-thread-id.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/transcription-contract.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/turn-stop-kill.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/changelog.d/writeback-speech-names.md` | left: a changelog entry that went into the changelog of its release |
| `shared/docs/docs/agent-tool-calls.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/agent-web-search.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/api/agent.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/control-plane.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/dispatch.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/execution.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/governance.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/meeting-status-ws.md` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/architecture/streaming.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/core/agents.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/core/workspaces.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/deployment-helm-agent-tools.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/flows/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `shared/docs/docs/governance/contributor-rights.mdx` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `shared/docs/docs/governance/ui-design.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/chat-attachments.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/chat-controls.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/chat-workspace.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/daily-brief.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/email-triage.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/home.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/live-copilot.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/onboarding-research.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/paste-a-meeting-link.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/people.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/post-meeting-report.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/workspace-files.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/how-to/your-photo.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/meeting-canvas-isolation.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/minutes/README.md` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/admin-account.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/bot-accounts.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/calls.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/chats.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/crm.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/meetings.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/notifications.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/nudges.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/orgs.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/overview.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/pages.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/rooms.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/self-hosted-gitlab.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/shared-chats.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/voice-notes.mdx` | `shared/docs/docs/how-to/voice-notes.mdx` |
| `shared/docs/docs/minutes/workspace-templates.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/minutes/workspaces.mdx` | left: pages of the agent's product, which left |
| `shared/docs/docs/model-catalog.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/model-credentials-licensing.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/roadmap/approach.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/roadmap/stages.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/roadmap/swarm.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/sign-in-oidc.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/transcript-signals.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/docs/workspace-identity.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/licenses/mediapipe-selfie-segmenter.LICENSE.txt` | left: the licence of a part of the terminal client |
| `shared/docs/licenses/valkey-8.1.9.COPYING.txt` | `shared/docs/licenses/valkey-8.1.13.COPYING.txt` |
| `shared/docs/test-scenarios/README.md` | left: notes of a past test campaign; each check they listed is described beside its own test |
| `shared/docs/test-scenarios/meeting-seams.md` | left: notes of a past test campaign; each check they listed is described beside its own test |
| `shared/docs/test-scenarios/terminal-seams.md` | left: a page about the agent, the terminal or the signals, which left |
| `shared/docs/views/flow-dispatch-flow.mmd` | left: a drawing of the agent's dispatch |

## From v0.13.1

The last release before 0.15. A file that is not here is where it was.

| Old path | New path |
|---|---|
| `.dependency-cruiser.cjs` | `shared/checks/settings/.dependency-cruiser.cjs` |
| `.githooks/pre-push` | `shared/checks/hooks/pre-push` |
| `.github/ISSUE_TEMPLATE/1-report.yml` | `.github/ISSUE_TEMPLATE/` |
| `.github/ISSUE_TEMPLATE/3-prepared-issue.md` | `.github/ISSUE_TEMPLATE/` |
| `.github/contribution-rights.json` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/workflows/contribution-rights.yml` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `.github/workflows/docs-current.yml` | left: checks of an earlier way of working |
| `.github/workflows/latest-drift.yml` | left: checks of an earlier way of working |
| `.github/workflows/merge-card-comment.yml` | left: checks of an earlier way of working |
| `.github/workflows/merge-card.yml` | left: checks of an earlier way of working |
| `.github/workflows/pr-value.yml` | left: checks of an earlier way of working |
| `.github/workflows/pr-welcome.yml` | left: checks of an earlier way of working |
| `.github/workflows/release-attest.yml` | `.github/workflows/release-publish.yml` |
| `.github/workflows/release-published-guard.yml` | `.github/workflows/release-publish.yml` |
| `.github/workflows/release-validate.yml` | `.github/workflows/release-candidate.yml` |
| `CLA/` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `CONTRIBUTING.md` | `.github/CONTRIBUTING.md` |
| `CONTRIBUTOR_RIGHTS.md` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `MARVIN-TEST-KIT-1005.md` | left: a file nothing read |
| `OBSERVATION-BUNDLE-1005.md` | left: a file nothing read |
| `SECURITY.md` | `.github/SECURITY.md` |
| `THIRD_PARTY_LICENSES.md` | `shared/docs/licenses/THIRD_PARTY_LICENSES.md` |
| `architecture.calm.json` | `shared/docs/calm/architecture.calm.json` |
| `architecture.seal.json` | `shared/docs/calm/architecture.seal.json` |
| `assets/README.md` | `shared/docs/assets/README.md` |
| `assets/architecture.svg` | left: a drawing of an earlier architecture; `shared/docs/ARCHITECTURE.md` has the present one |
| `assets/logodark.svg` | `shared/docs/assets/logodark.svg` |
| `behavior/` | left: the agent's prompts and workspaces, which left with it |
| `calm/` | `shared/docs/calm/` |
| `clients/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `clients/extension/.gitignore` | `meetings/clients/extension/.gitignore` |
| `clients/extension/README.md` | `meetings/clients/extension/README.md` |
| `clients/extension/assets/README.md` | `meetings/clients/extension/assets/README.md` |
| `clients/extension/assets/icons/` | `meetings/clients/extension/assets/icons/` |
| `clients/extension/assets/vexadark.svg` | `meetings/clients/dashboard/public/icons/vexadark.svg` |
| `clients/extension/assets/vexalight.svg` | `meetings/clients/dashboard/public/icons/vexalight.svg` |
| `clients/extension/build.mjs` | `meetings/clients/extension/build.mjs` |
| `clients/extension/manifest.json` | `meetings/clients/extension/manifest.json` |
| `clients/extension/package-lock.json` | `meetings/clients/extension/package-lock.json` |
| `clients/extension/package.json` | `meetings/clients/extension/package.json` |
| `clients/extension/scripts/` | `meetings/clients/extension/scripts/` |
| `clients/extension/src/README.md` | `meetings/clients/extension/src/README.md` |
| `clients/extension/src/background.ts` | `meetings/clients/extension/src/background.ts` |
| `clients/extension/src/capture-liveness.test.ts` | `meetings/clients/extension/src/capture-liveness.test.ts` |
| `clients/extension/src/capture-liveness.ts` | `meetings/clients/extension/src/capture-liveness.ts` |
| `clients/extension/src/content.ts` | `meetings/clients/extension/src/content.ts` |
| `clients/extension/src/endpoints.test.ts` | `meetings/clients/extension/src/endpoints.test.ts` |
| `clients/extension/src/endpoints.ts` | `meetings/clients/extension/src/endpoints.ts` |
| `clients/extension/src/inpage.ts` | `meetings/clients/extension/src/inpage.ts` |
| `clients/extension/src/meeting.ts` | `meetings/clients/extension/src/meeting.ts` |
| `clients/extension/src/mic-permission.html` | `meetings/clients/extension/src/mic-permission.html` |
| `clients/extension/src/mic-permission.ts` | `meetings/clients/extension/src/mic-permission.ts` |
| `clients/extension/src/offscreen.html` | `meetings/clients/extension/src/offscreen.html` |
| `clients/extension/src/offscreen.ts` | `meetings/clients/extension/src/offscreen.ts` |
| `clients/extension/src/sidepanel.html` | `meetings/clients/extension/src/sidepanel.html` |
| `clients/extension/src/sidepanel.ts` | `meetings/clients/extension/src/sidepanel.ts` |
| `clients/extension/src/transcript-rendering/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `clients/extension/src/transcript-rendering/dedup.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/grouping.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/index.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/manager.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/state.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/timestamps.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/transcript-rendering/types.ts` | `meetings/clients/transcript-rendering/src/` |
| `clients/extension/src/webrtc-hook.ts` | left: a file nothing read |
| `clients/extension/tsconfig.json` | `meetings/clients/extension/tsconfig.json` |
| `clients/slim/README.md` | `meetings/clients/python/README.md` |
| `clients/slim/RUN.md` | left: the part of the Python client that spoke to the agent |
| `clients/slim/eval/` | left: the part of the Python client that spoke to the agent |
| `clients/slim/pyproject.toml` | `meetings/clients/python/pyproject.toml` |
| `clients/slim/tests/` | `meetings/clients/python/tests/` |
| `clients/slim/uv.lock` | `meetings/clients/python/uv.lock` |
| `clients/slim/vexa_slim/README.md` | `meetings/clients/python/vexa_slim/README.md` |
| `clients/slim/vexa_slim/__init__.py` | `meetings/clients/python/vexa_slim/__init__.py` |
| `clients/slim/vexa_slim/__main__.py` | `meetings/clients/python/vexa_slim/__main__.py` |
| `clients/slim/vexa_slim/cli.py` | `meetings/clients/python/vexa_slim/cli.py` |
| `clients/slim/vexa_slim/client.py` | `meetings/clients/python/vexa_slim/client.py` |
| `clients/slim/vexa_slim/config.py` | `meetings/clients/python/vexa_slim/config.py` |
| `clients/slim/vexa_slim/cookbook.py` | `meetings/clients/python/vexa_slim/cookbook.py` |
| `clients/slim/vexa_slim/harvest.py` | left: the part of the Python client that spoke to the agent |
| `clients/slim/vexa_slim/models.py` | left: the part of the Python client that spoke to the agent |
| `clients/slim/vexa_slim/play.py` | left: the part of the Python client that spoke to the agent |
| `clients/slim/vexa_slim/scenarios.py` | `meetings/clients/python/vexa_slim/scenarios.py` |
| `clients/slim/vexa_slim/sse.py` | left: the part of the Python client that spoke to the agent |
| `clients/slim/vexa_slim/web.py` | left: the part of the Python client that spoke to the agent |
| `clients/terminal/` | left: the terminal client, which left; the dashboard is the web client |
| `contracts.seal.json` | `meetings/shared/checks/seals/contracts.json` |
| `core/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/agent/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/flows/.gitignore` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Dockerfile` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Dockerfile.README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/HANDOFF.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/Makefile` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/contracts/README.md` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/contracts/flows.v1/` | `meetings/shared/contracts/flows.v1/` |
| `core/flows/eval/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/mcp.tools.v1.json` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/pyproject.toml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/schema.sql` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/scripts/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/src/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/tests/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/uv.lock` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/flows/witness/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `core/gateway/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/contracts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/contracts/api.v1/` | `meetings/shared/contracts/api.v1/` |
| `core/gateway/contracts/logevent.v1/` | `meetings/shared/contracts/logevent.v1/` |
| `core/gateway/contracts/ws.v1/` | `meetings/shared/contracts/ws.v1/` |
| `core/gateway/services/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/services/conformance/README.md` | `meetings/gateway/tests/conformance/README.md` |
| `core/gateway/services/conformance/pyproject.toml` | `meetings/gateway/tests/conformance/pyproject.toml` |
| `core/gateway/services/conformance/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/services/conformance/src/gateway_conformance/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/services/conformance/src/gateway_conformance/__init__.py` | `meetings/gateway/tests/conformance/__init__.py` |
| `core/gateway/services/conformance/src/gateway_conformance/contracts.py` | `meetings/gateway/tests/conformance/contracts.py` |
| `core/gateway/services/conformance/src/gateway_conformance/downstream_obs.py` | `meetings/gateway/tests/conformance/downstream_obs.py` |
| `core/gateway/services/conformance/src/gateway_conformance/fake_meeting_api.py` | `meetings/gateway/tests/conformance/fake_meeting_api.py` |
| `core/gateway/services/conformance/src/gateway_conformance/gateway_app.py` | `meetings/gateway/tests/conformance/gateway_app.py` |
| `core/gateway/services/conformance/src/gateway_conformance/obs.py` | `meetings/gateway/tests/conformance/obs.py` |
| `core/gateway/services/conformance/src/gateway_conformance/ws_harness.py` | `meetings/gateway/tests/conformance/ws_harness.py` |
| `core/gateway/services/conformance/tests/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/services/conformance/tests/test_api_surface.py` | `meetings/gateway/tests/conformance/test_api_surface.py` |
| `core/gateway/services/conformance/tests/test_contract_conformance.py` | `meetings/gateway/tests/conformance/test_contract_conformance.py` |
| `core/gateway/services/conformance/tests/test_gateway_seam.py` | `meetings/gateway/tests/conformance/test_gateway_seam.py` |
| `core/gateway/services/conformance/tests/test_health.py` | `meetings/gateway/tests/conformance/test_health.py` |
| `core/gateway/services/conformance/tests/test_tracing.py` | `meetings/gateway/tests/conformance/test_tracing.py` |
| `core/gateway/services/conformance/tests/test_ws_protocol.py` | `meetings/gateway/tests/conformance/test_ws_protocol.py` |
| `core/gateway/services/conformance/uv.lock` | `meetings/gateway/tests/conformance/uv.lock` |
| `core/gateway/services/gateway/.dockerignore` | `meetings/gateway/.dockerignore` |
| `core/gateway/services/gateway/Dockerfile` | `meetings/gateway/Dockerfile` |
| `core/gateway/services/gateway/README.md` | `meetings/gateway/README.md` |
| `core/gateway/services/gateway/pyproject.toml` | `meetings/gateway/pyproject.toml` |
| `core/gateway/services/gateway/routes.v1.json` | `meetings/gateway/vexa_gateway/routes.v1.json` |
| `core/gateway/services/gateway/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/gateway/services/gateway/src/gateway/README.md` | `meetings/gateway/vexa_gateway/README.md` |
| `core/gateway/services/gateway/src/gateway/__init__.py` | `meetings/gateway/vexa_gateway/__init__.py` |
| `core/gateway/services/gateway/src/gateway/__main__.py` | `meetings/gateway/vexa_gateway/__main__.py` |
| `core/gateway/services/gateway/src/gateway/adapters.py` | `meetings/gateway/vexa_gateway/adapters.py` |
| `core/gateway/services/gateway/src/gateway/app.py` | `meetings/gateway/vexa_gateway/app.py` |
| `core/gateway/services/gateway/src/gateway/config.v1.json` | `meetings/gateway/vexa_gateway/config.v1.json` |
| `core/gateway/services/gateway/src/gateway/config_preflight.py` | `meetings/gateway/vexa_gateway/declared_settings.py` |
| `core/gateway/services/gateway/src/gateway/edge_guard.py` | `meetings/gateway/vexa_gateway/admission/address_guard.py` |
| `core/gateway/services/gateway/src/gateway/obs.py` | `meetings/gateway/vexa_gateway/logs/__init__.py` |
| `core/gateway/services/gateway/src/gateway/ports.py` | `meetings/gateway/vexa_gateway/ports.py` |
| `core/gateway/services/gateway/src/gateway/ratelimit.py` | `meetings/gateway/vexa_gateway/admission/ratelimit.py` |
| `core/gateway/services/gateway/src/gateway/routes_manifest.py` | `meetings/gateway/vexa_gateway/route_table/manifest.py` |
| `core/gateway/services/gateway/tests/README.md` | `meetings/gateway/tests/README.md` |
| `core/gateway/services/gateway/tests/conftest.py` | `meetings/gateway/tests/conftest.py` |
| `core/gateway/services/gateway/tests/test_adapters_resolve.py` | `meetings/gateway/tests/test_adapters_resolve.py` |
| `core/gateway/services/gateway/tests/test_agent_proxy.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/gateway/services/gateway/tests/test_config_contract.py` | `meetings/gateway/tests/test_config_contract.py` |
| `core/gateway/services/gateway/tests/test_denial_passthrough.py` | `meetings/gateway/vexa_gateway/forward/tests/test_denial_passthrough.py` |
| `core/gateway/services/gateway/tests/test_edge_guard.py` | `meetings/gateway/vexa_gateway/admission/tests/test_address_guard.py` |
| `core/gateway/services/gateway/tests/test_health.py` | `meetings/gateway/vexa_gateway/routing/tests/test_health.py` |
| `core/gateway/services/gateway/tests/test_mcp_proxy.py` | `meetings/gateway/vexa_gateway/routing/tests/test_mcp_proxy.py` |
| `core/gateway/services/gateway/tests/test_multiplex.py` | `meetings/gateway/vexa_gateway/forward/tests/test_multiplex.py` |
| `core/gateway/services/gateway/tests/test_proxy.py` | `meetings/gateway/tests/test_proxy.py` |
| `core/gateway/services/gateway/tests/test_ratelimit.py` | `meetings/gateway/vexa_gateway/admission/tests/test_ratelimit.py` |
| `core/gateway/services/gateway/tests/test_route_manifests.py` | `meetings/gateway/vexa_gateway/route_table/tests/test_route_manifests.py` |
| `core/gateway/services/gateway/tests/test_scope_matrix.py` | `meetings/gateway/tests/test_scope_matrix.py` |
| `core/gateway/services/gateway/uv.lock` | `meetings/gateway/uv.lock` |
| `core/identity/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/identity/contracts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/identity/contracts/identity.v1/` | `meetings/shared/contracts/identity.v1/` |
| `core/identity/pyproject.toml` | `meetings/identity/identity-core/pyproject.toml` |
| `core/identity/routes.v1.json` | `meetings/identity/routes.v1.json` |
| `core/identity/services/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/identity/services/admin-api/.dockerignore` | `meetings/identity/Dockerfile.dockerignore` |
| `core/identity/services/admin-api/Dockerfile` | `meetings/identity/Dockerfile` |
| `core/identity/services/admin-api/README.md` | `meetings/identity/README.md` |
| `core/identity/services/admin-api/pyproject.toml` | `meetings/identity/pyproject.toml` |
| `core/identity/services/admin-api/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/identity/services/admin-api/src/admin_api/README.md` | `meetings/identity/vexa_identity/README.md` |
| `core/identity/services/admin-api/src/admin_api/__init__.py` | `meetings/identity/vexa_identity/__init__.py` |
| `core/identity/services/admin-api/src/admin_api/__main__.py` | `meetings/identity/vexa_identity/__main__.py` |
| `core/identity/services/admin-api/src/admin_api/app/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/identity/services/admin-api/src/admin_api/app/__init__.py` | `meetings/identity/vexa_identity/__init__.py` |
| `core/identity/services/admin-api/src/admin_api/app/calendars.py` | `meetings/identity/vexa_identity/person/calendars.py` |
| `core/identity/services/admin-api/src/admin_api/app/db.py` | `meetings/identity/vexa_identity/db.py` |
| `core/identity/services/admin-api/src/admin_api/app/events.py` | `meetings/identity/vexa_identity/events.py` |
| `core/identity/services/admin-api/src/admin_api/app/main.py` | `meetings/identity/vexa_identity/app.py` |
| `core/identity/services/admin-api/src/admin_api/app/person_settings.py` | `meetings/identity/vexa_identity/person/settings.py` |
| `core/identity/services/admin-api/src/admin_api/config.v1.json` | `meetings/identity/vexa_identity/config.v1.json` |
| `core/identity/services/admin-api/src/admin_api/config_preflight.py` | `meetings/identity/vexa_identity/declared_settings.py` |
| `core/identity/services/admin-api/src/admin_api/schema/` | `meetings/identity/vexa_identity/schema/` |
| `core/identity/services/admin-api/src/admin_api/token_scope.py` | `meetings/identity/vexa_identity/token_scope.py` |
| `core/identity/services/admin-api/tests/README.md` | `meetings/identity/tests/README.md` |
| `core/identity/services/admin-api/tests/conftest.py` | `meetings/identity/conftest.py` |
| `core/identity/services/admin-api/tests/test_admin_user_delete.py` | `meetings/identity/vexa_identity/accounts/tests/test_admin_user_delete.py` |
| `core/identity/services/admin-api/tests/test_boot_db_retry.py` | `meetings/identity/tests/test_boot_db_retry.py` |
| `core/identity/services/admin-api/tests/test_bootstrap_admin.py` | `meetings/identity/tests/test_bootstrap_admin.py` |
| `core/identity/services/admin-api/tests/test_calendar_config.py` | `meetings/identity/vexa_identity/person/tests/test_calendar_config.py` |
| `core/identity/services/admin-api/tests/test_calendar_internal_connections.py` | `meetings/identity/vexa_identity/person/tests/test_calendar_internal_connections.py` |
| `core/identity/services/admin-api/tests/test_capture_signal.py` | `meetings/identity/vexa_identity/bot_limits/tests/test_capture_signal.py` |
| `core/identity/services/admin-api/tests/test_config_contract.py` | `meetings/identity/tests/test_config_contract.py` |
| `core/identity/services/admin-api/tests/test_db_pool.py` | `meetings/identity/tests/test_db_pool.py` |
| `core/identity/services/admin-api/tests/test_email_case_folding.py` | `meetings/identity/vexa_identity/accounts/tests/test_email_case_folding.py` |
| `core/identity/services/admin-api/tests/test_email_lookup_plan.py` | `meetings/identity/vexa_identity/accounts/tests/test_email_lookup_plan.py` |
| `core/identity/services/admin-api/tests/test_flows_url_deprecation.py` | `meetings/identity/tests/test_flows_url_deprecation.py` |
| `core/identity/services/admin-api/tests/test_global_setup_admin.py` | left: a test of the agent's first setup |
| `core/identity/services/admin-api/tests/test_health.py` | `meetings/identity/tests/test_health.py` |
| `core/identity/services/admin-api/tests/test_internal_user_by_email.py` | `meetings/identity/vexa_identity/accounts/tests/test_internal_user_by_email.py` |
| `core/identity/services/admin-api/tests/test_model_settings.py` | `meetings/identity/tests/test_model_settings.py` |
| `core/identity/services/admin-api/tests/test_onboarding_event.py` | `meetings/identity/tests/test_onboarding_event.py` |
| `core/identity/services/admin-api/tests/test_onboarding_publish_async.py` | `meetings/identity/tests/test_onboarding_publish_async.py` |
| `core/identity/services/admin-api/tests/test_person_settings.py` | `meetings/identity/vexa_identity/person/tests/test_person_settings.py` |
| `core/identity/services/admin-api/tests/test_person_settings_doors.py` | `meetings/identity/vexa_identity/person/tests/test_person_settings_doors.py` |
| `core/identity/services/admin-api/tests/test_schema_sync_fail_closed.py` | `meetings/identity/vexa_identity/schema/tests/test_schema_sync_fail_closed.py` |
| `core/identity/services/admin-api/tests/test_stack_admin_api.py` | `meetings/identity/tests/test_stack_admin_api.py` |
| `core/identity/services/admin-api/tests/test_stack_adoption_panel.py` | left: the adoption panel for Grafana, which read tables of products that left |
| `core/identity/services/admin-api/tests/test_stack_postgres.py` | `meetings/identity/tests/test_stack_postgres.py` |
| `core/identity/services/admin-api/tests/test_stack_redis.py` | `meetings/identity/tests/test_stack_redis.py` |
| `core/identity/services/admin-api/uv.lock` | `meetings/identity/uv.lock` |
| `core/identity/src/` | `meetings/identity/identity-core/src/` |
| `core/identity/tests/` | `meetings/identity/identity-core/tests/` |
| `core/identity/uv.lock` | `meetings/identity/identity-core/uv.lock` |
| `core/meetings/README.md` | `meetings/README.md` |
| `core/meetings/contracts/` | `meetings/shared/contracts/` |
| `core/meetings/eval/.gitignore` | `meetings/shared/checks/eval/.gitignore` |
| `core/meetings/eval/AGENTS.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/BASELINE.md` | `meetings/shared/checks/eval/BASELINE.md` |
| `core/meetings/eval/COUNTING-FIXTURES.md` | `meetings/shared/checks/eval/COUNTING-FIXTURES.md` |
| `core/meetings/eval/O6-MEET-LEG.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/README.md` | `meetings/shared/checks/eval/README.md` |
| `core/meetings/eval/bin/README.md` | `meetings/shared/checks/eval/bin/README.md` |
| `core/meetings/eval/bin/eval.sh` | `meetings/shared/checks/eval/bin/eval.sh` |
| `core/meetings/eval/bin/live-walk.sh` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/flag.test.mjs` | `meetings/shared/checks/eval/flag.test.mjs` |
| `core/meetings/eval/namer-corpus/.gitignore` | `meetings/shared/checks/eval/namer-corpus/.gitignore` |
| `core/meetings/eval/namer-corpus/README.md` | `meetings/shared/checks/eval/namer-corpus/README.md` |
| `core/meetings/eval/namer-corpus/SCORECARD.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/namer-corpus/judge.json` | `meetings/shared/checks/eval/namer-corpus/judge.json` |
| `core/meetings/eval/namer-corpus/normalize.py` | `meetings/shared/checks/eval/namer-corpus/normalize.py` |
| `core/meetings/eval/namer-corpus/notes.json` | `meetings/shared/checks/eval/namer-corpus/notes.json` |
| `core/meetings/eval/namer-corpus/replay.ts` | `meetings/shared/checks/eval/namer-corpus/replay.ts` |
| `core/meetings/eval/namer-corpus/run.sh` | `meetings/shared/checks/eval/namer-corpus/run.sh` |
| `core/meetings/eval/namer-corpus/score.py` | `meetings/shared/checks/eval/namer-corpus/score.py` |
| `core/meetings/eval/namer-corpus/truth.py` | `meetings/shared/checks/eval/namer-corpus/truth.py` |
| `core/meetings/eval/namer-corpus/truth/` | `meetings/shared/checks/eval/namer-corpus/truth/` |
| `core/meetings/eval/package.json` | `meetings/shared/checks/eval/package.json` |
| `core/meetings/eval/replay-fixture/README.md` | `meetings/shared/checks/eval/replay-fixture/README.md` |
| `core/meetings/eval/replay-fixture/m24-teams-ground-truth.json` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/replay-fixture/session.captured-signal.jsonl` | `meetings/shared/checks/eval/replay-fixture/session.captured-signal.jsonl` |
| `core/meetings/eval/replay-fixture/transcript-misattr.json` | `meetings/shared/checks/eval/replay-fixture/transcript-misattr.json` |
| `core/meetings/eval/secrets.env.example` | `meetings/shared/checks/eval/secrets.env.example` |
| `core/meetings/eval/src/README.md` | `meetings/shared/checks/eval/src/README.md` |
| `core/meetings/eval/src/analyze.mjs` | `meetings/shared/checks/eval/src/analyze.mjs` |
| `core/meetings/eval/src/benchmark.mjs` | `meetings/shared/checks/eval/src/benchmark.mjs` |
| `core/meetings/eval/src/capture.mjs` | `meetings/shared/checks/eval/src/capture.mjs` |
| `core/meetings/eval/src/corpus.mjs` | `meetings/shared/checks/eval/src/corpus.mjs` |
| `core/meetings/eval/src/counting_fixture.py` | `meetings/shared/checks/eval/src/counting_fixture.py` |
| `core/meetings/eval/src/counting_matrix.py` | `meetings/shared/checks/eval/src/counting_matrix.py` |
| `core/meetings/eval/src/counting_replay.py` | left: notes and one-off measurements that nothing reads |
| `core/meetings/eval/src/distill.mjs` | `meetings/shared/checks/eval/src/distill.mjs` |
| `core/meetings/eval/src/drive.mjs` | `meetings/shared/checks/eval/src/drive.mjs` |
| `core/meetings/eval/src/flag-store.mjs` | `meetings/shared/checks/eval/src/flag-store.mjs` |
| `core/meetings/eval/src/judge.py` | `meetings/shared/checks/eval/src/judge.py` |
| `core/meetings/eval/src/launch.mjs` | `meetings/shared/checks/eval/src/launch.mjs` |
| `core/meetings/eval/src/noise.mjs` | `meetings/shared/checks/eval/src/noise.mjs` |
| `core/meetings/eval/src/observe.mjs` | `meetings/shared/checks/eval/src/observe.mjs` |
| `core/meetings/eval/src/read-redis-transcript.mjs` | `meetings/shared/checks/eval/src/read-redis-transcript.mjs` |
| `core/meetings/eval/src/replay.mjs` | `meetings/shared/checks/eval/src/replay.mjs` |
| `core/meetings/eval/src/speakers.mjs` | `meetings/shared/checks/eval/src/speakers.mjs` |
| `core/meetings/modules/README.md` | `meetings/bot/modules/README.md` |
| `core/meetings/modules/buffer/README.md` | `meetings/bot/modules/buffer/README.md` |
| `core/meetings/modules/buffer/package.json` | `meetings/bot/modules/buffer/package.json` |
| `core/meetings/modules/buffer/scripts/` | `meetings/bot/modules/buffer/scripts/` |
| `core/meetings/modules/buffer/src/README.md` | `meetings/bot/modules/buffer/src/README.md` |
| `core/meetings/modules/buffer/src/gmeet-compatible-buffer.ts` | `meetings/bot/modules/buffer/src/gmeet-compatible-buffer.ts` |
| `core/meetings/modules/buffer/src/index.ts` | `meetings/bot/modules/buffer/src/index.ts` |
| `core/meetings/modules/buffer/src/local-agreement.test.ts` | `meetings/bot/modules/buffer/src/tests/local-agreement.test.ts` |
| `core/meetings/modules/buffer/src/local-agreement.ts` | `meetings/bot/modules/buffer/src/local-agreement.ts` |
| `core/meetings/modules/buffer/tsconfig.json` | `meetings/bot/modules/buffer/tsconfig.json` |
| `core/meetings/modules/capture-codec/README.md` | `meetings/bot/modules/capture-codec/README.md` |
| `core/meetings/modules/capture-codec/package.json` | `meetings/bot/modules/capture-codec/package.json` |
| `core/meetings/modules/capture-codec/scripts/` | `meetings/bot/modules/capture-codec/scripts/` |
| `core/meetings/modules/capture-codec/src/README.md` | `meetings/bot/modules/capture-codec/src/README.md` |
| `core/meetings/modules/capture-codec/src/capture-v1-golden.test.ts` | `meetings/bot/modules/capture-codec/src/tests/capture-v1-golden.test.ts` |
| `core/meetings/modules/capture-codec/src/contracts/` | `meetings/bot/modules/capture-codec/src/contracts/` |
| `core/meetings/modules/capture-codec/src/index.ts` | `meetings/bot/modules/capture-codec/src/index.ts` |
| `core/meetings/modules/capture-codec/src/recording-chunk.test.ts` | `meetings/bot/modules/capture-codec/src/tests/recording-chunk.test.ts` |
| `core/meetings/modules/capture-codec/tsconfig.json` | `meetings/bot/modules/capture-codec/tsconfig.json` |
| `core/meetings/modules/gmeet-capture/README.md` | `meetings/bot/modules/gmeet-capture/README.md` |
| `core/meetings/modules/gmeet-capture/package.json` | `meetings/bot/modules/gmeet-capture/package.json` |
| `core/meetings/modules/gmeet-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/gmeet-capture/scripts/check-isolation.js` | `meetings/bot/modules/gmeet-capture/scripts/check-isolation.js` |
| `core/meetings/modules/gmeet-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/gmeet-capture/src/gmeet-capture-v1.ts` | `meetings/bot/modules/gmeet-capture/src/capture.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-capture.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/capture.test.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-capture.ts` | `meetings/bot/modules/gmeet-capture/src/audio.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-channel-binder.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/naming.test.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-channel-binder.ts` | `meetings/bot/modules/gmeet-capture/src/naming.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-speakers.test.ts` | `meetings/bot/modules/gmeet-capture/src/tests/speakers.test.ts` |
| `core/meetings/modules/gmeet-capture/src/gmeet-speakers.ts` | `meetings/bot/modules/gmeet-capture/src/speakers.ts` |
| `core/meetings/modules/gmeet-capture/src/index.ts` | `meetings/bot/modules/gmeet-capture/src/index.ts` |
| `core/meetings/modules/gmeet-capture/src/pcm-capture.ts` | `meetings/bot/modules/gmeet-capture/src/pcm-worklet.ts` |
| `core/meetings/modules/gmeet-capture/tsconfig.json` | `meetings/bot/modules/gmeet-capture/tsconfig.json` |
| `core/meetings/modules/gmeet-pipeline/README.md` | `meetings/bot/modules/gmeet-pipeline/README.md` |
| `core/meetings/modules/gmeet-pipeline/package.json` | `meetings/bot/modules/gmeet-pipeline/package.json` |
| `core/meetings/modules/gmeet-pipeline/scripts/` | `meetings/bot/modules/gmeet-pipeline/scripts/` |
| `core/meetings/modules/gmeet-pipeline/src/README.md` | `meetings/bot/modules/gmeet-pipeline/src/README.md` |
| `core/meetings/modules/gmeet-pipeline/src/confirm-loop.golden.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/confirm-loop.golden.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/contracts/` | `meetings/bot/modules/gmeet-pipeline/src/contracts/` |
| `core/meetings/modules/gmeet-pipeline/src/count-channelswitch.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/count-channelswitch.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/fault-surfacing.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/fault-surfacing.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/gmeet-compatible-buffer.parity.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/gmeet-compatible-buffer.parity.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/gmeet-pipeline.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/gmeet-pipeline.ts` |
| `core/meetings/modules/gmeet-pipeline/src/hallucination-filter.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/tests/filter.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/hallucination-filter.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/filter.ts` |
| `core/meetings/modules/gmeet-pipeline/src/hallucinations/` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/` |
| `core/meetings/modules/gmeet-pipeline/src/harvest-hallucinations.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/tests/harvest.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/harvest-hallucinations.ts` | `meetings/bot/modules/gmeet-pipeline/src/hallucinations/harvest.ts` |
| `core/meetings/modules/gmeet-pipeline/src/index.ts` | `meetings/bot/modules/gmeet-pipeline/src/index.ts` |
| `core/meetings/modules/gmeet-pipeline/src/log.ts` | `meetings/bot/modules/gmeet-pipeline/src/log.ts` |
| `core/meetings/modules/gmeet-pipeline/src/pipeline-conformance.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/pipeline-conformance.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/pipeline-realstt.live.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/pipeline/tests/pipeline-realstt.live.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/probe.test.ts` | left: notes and one-off measurements that nothing reads |
| `core/meetings/modules/gmeet-pipeline/src/silence-gate.test.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/tests/silence-gate.test.ts` |
| `core/meetings/modules/gmeet-pipeline/src/speaker-streams.ts` | `meetings/bot/modules/gmeet-pipeline/src/speaker-streams/manager.ts` |
| `core/meetings/modules/gmeet-pipeline/tsconfig.json` | `meetings/bot/modules/gmeet-pipeline/tsconfig.json` |
| `core/meetings/modules/jitsi-capture/README.md` | `meetings/bot/modules/jitsi-capture/README.md` |
| `core/meetings/modules/jitsi-capture/package.json` | `meetings/bot/modules/jitsi-capture/package.json` |
| `core/meetings/modules/jitsi-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/jitsi-capture/scripts/check-isolation.js` | `meetings/bot/modules/jitsi-capture/scripts/check-isolation.js` |
| `core/meetings/modules/jitsi-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/jitsi-capture/src/index.ts` | `meetings/bot/modules/jitsi-capture/src/index.ts` |
| `core/meetings/modules/jitsi-capture/src/jitsi-capture.test.ts` | `meetings/bot/modules/jitsi-capture/src/tests/` |
| `core/meetings/modules/jitsi-capture/src/jitsi-chat.ts` | `meetings/bot/modules/jitsi-capture/src/chat/reader.ts` |
| `core/meetings/modules/jitsi-capture/src/jitsi-speakers.ts` | `meetings/bot/modules/jitsi-capture/src/speakers.ts` |
| `core/meetings/modules/jitsi-capture/tsconfig.json` | `meetings/bot/modules/jitsi-capture/tsconfig.json` |
| `core/meetings/modules/join/.dockerignore` | `meetings/bot/modules/join/.dockerignore` |
| `core/meetings/modules/join/Dockerfile.debug` | `meetings/bot/modules/join/debug/Dockerfile` |
| `core/meetings/modules/join/Dockerfile.env` | `meetings/bot/modules/join/Dockerfile.env` |
| `core/meetings/modules/join/Makefile` | `meetings/bot/modules/join/Makefile` |
| `core/meetings/modules/join/README.md` | `meetings/bot/modules/join/README.md` |
| `core/meetings/modules/join/package.json` | `meetings/bot/modules/join/package.json` |
| `core/meetings/modules/join/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/join/scripts/check-isolation.js` | `meetings/bot/modules/join/scripts/check-isolation.js` |
| `core/meetings/modules/join/scripts/debug-join.ts` | `meetings/bot/modules/join/debug/join.ts` |
| `core/meetings/modules/join/scripts/debug-rate.sh` | `meetings/bot/modules/join/debug/rate.sh` |
| `core/meetings/modules/join/scripts/docker-entrypoint.sh` | `meetings/bot/modules/join/debug/entrypoint.sh` |
| `core/meetings/modules/join/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/join/src/__tests__/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/join/src/__tests__/defaultBotName.test.ts` | `meetings/bot/modules/join/src/tests/default-bot-name.test.ts` |
| `core/meetings/modules/join/src/__tests__/localePin.test.ts` | `meetings/bot/modules/join/src/tests/locale-pin.test.ts` |
| `core/meetings/modules/join/src/__tests__/unknownPlatform.test.ts` | `meetings/bot/modules/join/src/tests/platforms.test.ts` |
| `core/meetings/modules/join/src/_host.ts` | `meetings/bot/modules/join/src/_host.ts` |
| `core/meetings/modules/join/src/browser-args.ts` | `meetings/bot/modules/join/src/browser-args.ts` |
| `core/meetings/modules/join/src/googlemeet/README.md` | `meetings/bot/modules/join/src/googlemeet/README.md` |
| `core/meetings/modules/join/src/googlemeet/admission.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/admission.test.ts` |
| `core/meetings/modules/join/src/googlemeet/admission.ts` | `meetings/bot/modules/join/src/googlemeet/admission.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/README.md` | `meetings/bot/modules/join/src/googlemeet/humanized/README.md` |
| `core/meetings/modules/join/src/googlemeet/humanized/humanized.test.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/tests/humanized.test.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/humanizedInteraction.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/interactor.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/index.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/index.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/mocap-data.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/mocap-data.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/mocapEngine.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/mocap-engine.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/types.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/types.ts` |
| `core/meetings/modules/join/src/googlemeet/humanized/x11Input.ts` | `meetings/bot/modules/join/src/googlemeet/humanized/x11-input.ts` |
| `core/meetings/modules/join/src/googlemeet/join-cta.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/lobby-cta-scan.test.ts` |
| `core/meetings/modules/join/src/googlemeet/join.ts` | `meetings/bot/modules/join/src/googlemeet/join.ts` |
| `core/meetings/modules/join/src/googlemeet/leave.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/leave.test.ts` |
| `core/meetings/modules/join/src/googlemeet/leave.ts` | `meetings/bot/modules/join/src/googlemeet/leave.ts` |
| `core/meetings/modules/join/src/googlemeet/removal.ts` | `meetings/bot/modules/join/src/googlemeet/removal.ts` |
| `core/meetings/modules/join/src/googlemeet/selectors.ts` | `meetings/bot/modules/join/src/googlemeet/selectors/` |
| `core/meetings/modules/join/src/googlemeet/session.test.ts` | `meetings/bot/modules/join/src/googlemeet/tests/signed-in-lobby.test.ts` |
| `core/meetings/modules/join/src/index.ts` | `meetings/bot/modules/join/src/index.ts` |
| `core/meetings/modules/join/src/jitsi/README.md` | `meetings/bot/modules/join/src/jitsi/README.md` |
| `core/meetings/modules/join/src/jitsi/admission.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/admission.test.ts` |
| `core/meetings/modules/join/src/jitsi/admission.ts` | `meetings/bot/modules/join/src/jitsi/admission.ts` |
| `core/meetings/modules/join/src/jitsi/join.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/url.test.ts` |
| `core/meetings/modules/join/src/jitsi/join.ts` | `meetings/bot/modules/join/src/jitsi/join.ts` |
| `core/meetings/modules/join/src/jitsi/leave.ts` | `meetings/bot/modules/join/src/jitsi/leave.ts` |
| `core/meetings/modules/join/src/jitsi/password.test.ts` | `meetings/bot/modules/join/src/jitsi/tests/password.test.ts` |
| `core/meetings/modules/join/src/jitsi/password.ts` | `meetings/bot/modules/join/src/jitsi/password.ts` |
| `core/meetings/modules/join/src/jitsi/removal.ts` | `meetings/bot/modules/join/src/jitsi/removal.ts` |
| `core/meetings/modules/join/src/jitsi/selectors.ts` | `meetings/bot/modules/join/src/jitsi/selectors.ts` |
| `core/meetings/modules/join/src/msteams/README.md` | `meetings/bot/modules/join/src/msteams/README.md` |
| `core/meetings/modules/join/src/msteams/admission.test.ts` | `meetings/bot/modules/join/src/msteams/tests/admission.test.ts` |
| `core/meetings/modules/join/src/msteams/admission.ts` | `meetings/bot/modules/join/src/msteams/admission.ts` |
| `core/meetings/modules/join/src/msteams/auth-redirect.test.ts` | `meetings/bot/modules/join/src/msteams/tests/auth-redirect.test.ts` |
| `core/meetings/modules/join/src/msteams/auth-redirect.ts` | `meetings/bot/modules/join/src/msteams/auth-redirect.ts` |
| `core/meetings/modules/join/src/msteams/join-passcode.test.ts` | `meetings/bot/modules/join/src/msteams/tests/join-passcode.test.ts` |
| `core/meetings/modules/join/src/msteams/join.ts` | `meetings/bot/modules/join/src/msteams/join.ts` |
| `core/meetings/modules/join/src/msteams/leave.test.ts` | `meetings/bot/modules/join/src/msteams/tests/leave.test.ts` |
| `core/meetings/modules/join/src/msteams/leave.ts` | `meetings/bot/modules/join/src/msteams/leave.ts` |
| `core/meetings/modules/join/src/msteams/modals.test.ts` | `meetings/bot/modules/join/src/msteams/tests/modals.test.ts` |
| `core/meetings/modules/join/src/msteams/modals.ts` | `meetings/bot/modules/join/src/msteams/modals.ts` |
| `core/meetings/modules/join/src/msteams/removal.test.ts` | `meetings/bot/modules/join/src/msteams/tests/removal.test.ts` |
| `core/meetings/modules/join/src/msteams/removal.ts` | `meetings/bot/modules/join/src/msteams/removal.ts` |
| `core/meetings/modules/join/src/msteams/selectors.ts` | `meetings/bot/modules/join/src/msteams/selectors.ts` |
| `core/meetings/modules/join/src/shared/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/join/src/shared/admission.ts` | `meetings/bot/modules/join/src/shared/admission.ts` |
| `core/meetings/modules/join/src/shared/escalation.ts` | `meetings/bot/modules/join/src/shared/escalation.ts` |
| `core/meetings/modules/join/src/shared/leave-click.ts` | `meetings/bot/modules/join/src/shared/leave-click.ts` |
| `core/meetings/modules/join/src/shared/selector-validity.test.ts` | `meetings/bot/modules/join/src/shared/tests/selector-validity.test.ts` |
| `core/meetings/modules/join/src/zoom/README.md` | `meetings/bot/modules/join/src/zoom/README.md` |
| `core/meetings/modules/join/src/zoom/admission.test.ts` | `meetings/bot/modules/join/src/zoom/tests/admission.test.ts` |
| `core/meetings/modules/join/src/zoom/admission.ts` | `meetings/bot/modules/join/src/zoom/admission.ts` |
| `core/meetings/modules/join/src/zoom/join.test.ts` | `meetings/bot/modules/join/src/zoom/tests/url.test.ts` |
| `core/meetings/modules/join/src/zoom/join.ts` | `meetings/bot/modules/join/src/zoom/join.ts` |
| `core/meetings/modules/join/src/zoom/leave.ts` | `meetings/bot/modules/join/src/zoom/leave.ts` |
| `core/meetings/modules/join/src/zoom/removal.ts` | `meetings/bot/modules/join/src/zoom/removal.ts` |
| `core/meetings/modules/join/src/zoom/selectors.ts` | `meetings/bot/modules/join/src/zoom/selectors.ts` |
| `core/meetings/modules/join/tsconfig.json` | `meetings/bot/modules/join/tsconfig.json` |
| `core/meetings/modules/mixed-capture-core/README.md` | `meetings/bot/modules/mixed-capture-core/README.md` |
| `core/meetings/modules/mixed-capture-core/package.json` | `meetings/bot/modules/mixed-capture-core/package.json` |
| `core/meetings/modules/mixed-capture-core/scripts/` | `meetings/bot/modules/mixed-capture-core/scripts/` |
| `core/meetings/modules/mixed-capture-core/src/README.md` | `meetings/bot/modules/mixed-capture-core/src/README.md` |
| `core/meetings/modules/mixed-capture-core/src/csrc-poll.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/csrc-poll.test.ts` |
| `core/meetings/modules/mixed-capture-core/src/csrc-poll.ts` | `meetings/bot/modules/mixed-capture-core/src/csrc-poll.ts` |
| `core/meetings/modules/mixed-capture-core/src/index.ts` | `meetings/bot/modules/mixed-capture-core/src/index.ts` |
| `core/meetings/modules/mixed-capture-core/src/mixed-audio.ts` | `meetings/bot/modules/mixed-capture-core/src/audio.ts` |
| `core/meetings/modules/mixed-capture-core/src/mixed-capture-core.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/audio.test.ts` |
| `core/meetings/modules/mixed-capture-core/src/teams-main-audio.test.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/tests/main-audio.test.ts` |
| `core/meetings/modules/mixed-capture-core/src/teams-main-audio.ts` | `meetings/bot/modules/mixed-capture-core/src/teams/main-audio.ts` |
| `core/meetings/modules/mixed-capture-core/src/webrtc-audio-hook.ts` | `meetings/bot/modules/mixed-capture-core/src/remote-audio-hook.ts` |
| `core/meetings/modules/mixed-capture-core/src/webrtc-dedup.test.ts` | `meetings/bot/modules/mixed-capture-core/src/tests/remote-audio-hook.test.ts` |
| `core/meetings/modules/mixed-capture-core/tsconfig.json` | `meetings/bot/modules/mixed-capture-core/tsconfig.json` |
| `core/meetings/modules/mixed-pipeline/README.md` | `meetings/bot/modules/mixed-pipeline/README.md` |
| `core/meetings/modules/mixed-pipeline/TEAMS_CSRC_CONTESTED_TRANSCRIPTS.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/modules/mixed-pipeline/eval-ui/README.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/modules/mixed-pipeline/eval-ui/index.html` | `meetings/shared/checks/eval/mixed-ui/index.html` |
| `core/meetings/modules/mixed-pipeline/eval-ui/live.html` | `meetings/shared/checks/eval/mixed-ui/live.html` |
| `core/meetings/modules/mixed-pipeline/eval-ui/safe-resource-url.mjs` | `meetings/shared/checks/eval/mixed-ui/safe-resource-url.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/safe-resource-url.test.mjs` | `meetings/shared/checks/eval/mixed-ui/safe-resource-url.test.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/server.mjs` | `meetings/shared/checks/eval/mixed-ui/server.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/server.test.mjs` | `meetings/shared/checks/eval/mixed-ui/server.test.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-contested-word-detector.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-contested-word-detector.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-contested-word-detector.test.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-contested-word-detector.test.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-live-model.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-live-model.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-live-transcript.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-live-transcript.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-live-transcript.test.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-live-transcript.test.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-pipeline-live.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-pipeline-live.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-timeline.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-timeline.mjs` |
| `core/meetings/modules/mixed-pipeline/eval-ui/teams-csrc-timeline.test.mjs` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-timeline.test.mjs` |
| `core/meetings/modules/mixed-pipeline/package.json` | `meetings/bot/modules/mixed-pipeline/package.json` |
| `core/meetings/modules/mixed-pipeline/scripts/` | `meetings/bot/modules/mixed-pipeline/scripts/` |
| `core/meetings/modules/mixed-pipeline/src/README.md` | `meetings/bot/modules/mixed-pipeline/src/README.md` |
| `core/meetings/modules/mixed-pipeline/src/chunked-transcriber.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/chunked-transcriber.ts` |
| `core/meetings/modules/mixed-pipeline/src/claim-contested.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/claim-contested.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/claim.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/claim.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/clean-audio-replay.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/clean-audio-replay.ts` |
| `core/meetings/modules/mixed-pipeline/src/cluster-name-binder.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/cluster-name-binder.ts` |
| `core/meetings/modules/mixed-pipeline/src/concurrency.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/concurrency.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/confirm-loop.golden.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/confirm-loop.golden.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/csrc-spine.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/tests/csrc-spine.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/ending-context.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/ending-context.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/flicker.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/flicker.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/gap-reclaim.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/gap-reclaim.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/hallucination-gate.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hallucination-gate.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/hallucination-gate.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/hallucination-gate.ts` |
| `core/meetings/modules/mixed-pipeline/src/hallucinations-are-subset.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hallucinations-are-subset.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/hallucinations/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/mixed-pipeline/src/hallucinations/mixed.txt` | `meetings/bot/modules/mixed-pipeline/src/transcriber/hallucinations/mixed.txt` |
| `core/meetings/modules/mixed-pipeline/src/hint-evidence.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/hint-evidence.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/hint-outcome.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/hint-outcome.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/index.ts` | `meetings/bot/modules/mixed-pipeline/src/index.ts` |
| `core/meetings/modules/mixed-pipeline/src/naming.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/naming.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/never-lose-tail.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/never-lose-tail.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/pending-stability.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/pending-stability.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/priority.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/priority.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/pyannote-segmenter.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/pyannote-segmenter.ts` |
| `core/meetings/modules/mixed-pipeline/src/reattribute.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/reattribute.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/short-ui-switch.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/short-ui-switch.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/source-name-correlator.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/source-name-correlator.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/source-name-correlator.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/source-name-correlator.ts` |
| `core/meetings/modules/mixed-pipeline/src/tape-replay.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/tape-replay.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-contested-word-marker.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/contested-words.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-contested-word-marker.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/contested-words.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-channelizer.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/channelizer.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-channelizer.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/channelizer.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-fixture-eval.ts` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-fixture-eval.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-gmeet-pipeline.test.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/tests/pipeline.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-gmeet-pipeline.ts` | `meetings/bot/modules/mixed-pipeline/src/teams-csrc/pipeline.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-csrc-live-replay-server.ts` | `meetings/shared/checks/eval/mixed-ui/teams-csrc-live-replay-server.ts` |
| `core/meetings/modules/mixed-pipeline/src/teams-gmeet-buffer-continuous-eval.ts` | left: notes and one-off measurements that nothing reads |
| `core/meetings/modules/mixed-pipeline/src/text-only-stt.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/transcriber/tests/text-only-stt.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/track-namer.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/tests/track-namer.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/track-namer.ts` | `meetings/bot/modules/mixed-pipeline/src/naming/track-namer.ts` |
| `core/meetings/modules/mixed-pipeline/src/turn-source.smoke.test.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/tests/turn-source.smoke.test.ts` |
| `core/meetings/modules/mixed-pipeline/src/turn-source.ts` | `meetings/bot/modules/mixed-pipeline/src/turns/turn-source.ts` |
| `core/meetings/modules/mixed-pipeline/src/virtual-clock.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/virtual-clock.ts` |
| `core/meetings/modules/mixed-pipeline/src/virtual-time-equivalence.test.ts` | `meetings/bot/modules/mixed-pipeline/src/replay/tests/virtual-time-equivalence.test.ts` |
| `core/meetings/modules/mixed-pipeline/tsconfig.json` | `meetings/bot/modules/mixed-pipeline/tsconfig.json` |
| `core/meetings/modules/record-chunker/README.md` | `meetings/bot/modules/record-chunker/README.md` |
| `core/meetings/modules/record-chunker/package.json` | `meetings/bot/modules/record-chunker/package.json` |
| `core/meetings/modules/record-chunker/scripts/` | `meetings/bot/modules/record-chunker/scripts/` |
| `core/meetings/modules/record-chunker/src/README.md` | `meetings/bot/modules/record-chunker/src/README.md` |
| `core/meetings/modules/record-chunker/src/chunker.smoke.test.ts` | `meetings/bot/modules/record-chunker/src/tests/chunker.smoke.test.ts` |
| `core/meetings/modules/record-chunker/src/index.ts` | `meetings/bot/modules/record-chunker/src/index.ts` |
| `core/meetings/modules/record-chunker/src/init-segment.smoke.test.ts` | `meetings/bot/modules/record-chunker/src/tests/init-segment.smoke.test.ts` |
| `core/meetings/modules/record-chunker/tsconfig.json` | `meetings/bot/modules/record-chunker/tsconfig.json` |
| `core/meetings/modules/recording/README.md` | `meetings/bot/modules/recording/README.md` |
| `core/meetings/modules/recording/package.json` | `meetings/bot/modules/recording/package.json` |
| `core/meetings/modules/recording/scripts/` | `meetings/bot/modules/recording/scripts/` |
| `core/meetings/modules/recording/src/README.md` | `meetings/bot/modules/recording/src/README.md` |
| `core/meetings/modules/recording/src/assemble.smoke.test.ts` | `meetings/bot/modules/recording/src/tests/assemble.smoke.test.ts` |
| `core/meetings/modules/recording/src/audio-pipeline.ts` | `meetings/bot/modules/recording/src/acquire/` |
| `core/meetings/modules/recording/src/contracts/` | `meetings/bot/modules/recording/src/contracts/` |
| `core/meetings/modules/recording/src/golden-lifecycle.test.ts` | `meetings/bot/modules/recording/src/tests/golden-lifecycle.test.ts` |
| `core/meetings/modules/recording/src/golden.test.ts` | `meetings/bot/modules/recording/src/tests/golden.test.ts` |
| `core/meetings/modules/recording/src/index.ts` | `meetings/bot/modules/recording/src/index.ts` |
| `core/meetings/modules/recording/src/init-segment.test.ts` | `meetings/bot/modules/recording/src/tests/init-segment.test.ts` |
| `core/meetings/modules/recording/src/log.ts` | `meetings/bot/modules/recording/src/log.ts` |
| `core/meetings/modules/recording/src/recording-assembler.ts` | `meetings/bot/modules/recording/src/recording-assembler.ts` |
| `core/meetings/modules/recording/src/recording-codec.ts` | `meetings/bot/modules/recording/src/recording-codec.ts` |
| `core/meetings/modules/recording/src/recording.ts` | `meetings/bot/modules/recording/src/deliver/recording-service.ts` |
| `core/meetings/modules/recording/src/video-recording.ts` | `meetings/bot/modules/recording/src/acquire/` |
| `core/meetings/modules/recording/tsconfig.json` | `meetings/bot/modules/recording/tsconfig.json` |
| `core/meetings/modules/remote-browser/README.md` | `meetings/bot/modules/remote-browser/README.md` |
| `core/meetings/modules/remote-browser/package.json` | `meetings/bot/modules/remote-browser/package.json` |
| `core/meetings/modules/remote-browser/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/remote-browser/scripts/check-isolation.js` | `meetings/bot/modules/remote-browser/scripts/check-isolation.js` |
| `core/meetings/modules/remote-browser/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/remote-browser/src/args.ts` | `meetings/bot/modules/remote-browser/src/args.ts` |
| `core/meetings/modules/remote-browser/src/auth.smoke.test.ts` | `meetings/bot/modules/remote-browser/src/tests/auth.smoke.test.ts` |
| `core/meetings/modules/remote-browser/src/browser.ts` | `meetings/bot/modules/remote-browser/src/browser.ts` |
| `core/meetings/modules/remote-browser/src/index.ts` | `meetings/bot/modules/remote-browser/src/index.ts` |
| `core/meetings/modules/remote-browser/src/login.ts` | `meetings/bot/modules/remote-browser/src/login.ts` |
| `core/meetings/modules/remote-browser/src/provision-cli.ts` | `meetings/bot/modules/remote-browser/src/provision-cli.ts` |
| `core/meetings/modules/remote-browser/src/session-store.test.ts` | `meetings/bot/modules/remote-browser/src/session/tests/profile.test.ts` |
| `core/meetings/modules/remote-browser/src/session-store.ts` | `meetings/bot/modules/remote-browser/src/session/profile.ts` |
| `core/meetings/modules/remote-browser/src/types.ts` | `meetings/bot/modules/remote-browser/src/types.ts` |
| `core/meetings/modules/remote-browser/src/validate.ts` | `meetings/bot/modules/remote-browser/src/validate.ts` |
| `core/meetings/modules/remote-browser/tsconfig.json` | `meetings/bot/modules/remote-browser/tsconfig.json` |
| `core/meetings/modules/teams-capture/README.md` | `meetings/bot/modules/teams-capture/README.md` |
| `core/meetings/modules/teams-capture/package.json` | `meetings/bot/modules/teams-capture/package.json` |
| `core/meetings/modules/teams-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/teams-capture/scripts/check-isolation.js` | `meetings/bot/modules/teams-capture/scripts/check-isolation.js` |
| `core/meetings/modules/teams-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/teams-capture/src/fixtures/` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/fixtures/` |
| `core/meetings/modules/teams-capture/src/index.ts` | `meetings/bot/modules/teams-capture/src/index.ts` |
| `core/meetings/modules/teams-capture/src/msteams-captions.ts` | `meetings/bot/modules/teams-capture/src/captions/reader.ts` |
| `core/meetings/modules/teams-capture/src/msteams-speakers.ts` | `meetings/bot/modules/teams-capture/src/speakers/watcher.ts` |
| `core/meetings/modules/teams-capture/src/producer-dom-trace.test.ts` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/tests/replay.test.ts` |
| `core/meetings/modules/teams-capture/src/producer-dom-trace.ts` | `meetings/bot/modules/teams-capture/src/producer-dom-trace/schema.ts` |
| `core/meetings/modules/teams-capture/src/roster-panel.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/roster-panel.test.ts` |
| `core/meetings/modules/teams-capture/src/teams-captions.test.ts` | `meetings/bot/modules/teams-capture/src/tests/` |
| `core/meetings/modules/teams-capture/src/teams-capture.test.ts` | `meetings/bot/modules/teams-capture/src/tests/` |
| `core/meetings/modules/teams-capture/src/teams-chat.ts` | `meetings/bot/modules/teams-capture/src/chat/` |
| `core/meetings/modules/teams-capture/src/teams-name-drift.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-drift.test.ts` |
| `core/meetings/modules/teams-capture/src/teams-name-hygiene.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-guard.test.ts` |
| `core/meetings/modules/teams-capture/src/teams-name-unresolved.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/name-unresolved.test.ts` |
| `core/meetings/modules/teams-capture/src/teams-speaker-indicators.test.ts` | `meetings/bot/modules/teams-capture/src/speakers/tests/indicators.test.ts` |
| `core/meetings/modules/teams-capture/tsconfig.json` | `meetings/bot/modules/teams-capture/tsconfig.json` |
| `core/meetings/modules/whisper/README.md` | `meetings/bot/modules/whisper/README.md` |
| `core/meetings/modules/whisper/package.json` | `meetings/bot/modules/whisper/package.json` |
| `core/meetings/modules/whisper/scripts/` | `meetings/bot/modules/whisper/scripts/` |
| `core/meetings/modules/whisper/src/README.md` | `meetings/bot/modules/whisper/src/README.md` |
| `core/meetings/modules/whisper/src/confidence.test.ts` | `meetings/bot/modules/whisper/src/tests/confidence.test.ts` |
| `core/meetings/modules/whisper/src/confidence.ts` | `meetings/bot/modules/whisper/src/confidence.ts` |
| `core/meetings/modules/whisper/src/errors.test.ts` | `meetings/bot/modules/whisper/src/tests/errors.test.ts` |
| `core/meetings/modules/whisper/src/index.ts` | `meetings/bot/modules/whisper/src/index.ts` |
| `core/meetings/modules/whisper/src/log.ts` | `meetings/bot/modules/whisper/src/log.ts` |
| `core/meetings/modules/whisper/src/model.test.ts` | `meetings/bot/modules/whisper/src/tests/model.test.ts` |
| `core/meetings/modules/whisper/src/transcription-client.ts` | `meetings/bot/modules/whisper/src/transcription-client.ts` |
| `core/meetings/modules/whisper/tsconfig.json` | `meetings/bot/modules/whisper/tsconfig.json` |
| `core/meetings/modules/zoom-capture/README.md` | `meetings/bot/modules/zoom-capture/README.md` |
| `core/meetings/modules/zoom-capture/package.json` | `meetings/bot/modules/zoom-capture/package.json` |
| `core/meetings/modules/zoom-capture/scripts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/zoom-capture/scripts/check-isolation.js` | `meetings/bot/modules/zoom-capture/scripts/check-isolation.js` |
| `core/meetings/modules/zoom-capture/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/modules/zoom-capture/src/index.ts` | `meetings/bot/modules/zoom-capture/src/index.ts` |
| `core/meetings/modules/zoom-capture/src/track-name-resolver.golden.test.ts` | `meetings/bot/modules/zoom-capture/src/tests/naming.golden.test.ts` |
| `core/meetings/modules/zoom-capture/src/track-name-resolver.ts` | `meetings/bot/modules/zoom-capture/src/naming.ts` |
| `core/meetings/modules/zoom-capture/src/zoom-capture.test.ts` | `meetings/bot/modules/zoom-capture/src/tests/speakers.test.ts` |
| `core/meetings/modules/zoom-capture/src/zoom-chat.ts` | `meetings/bot/modules/zoom-capture/src/chat/reader.ts` |
| `core/meetings/modules/zoom-capture/src/zoom-speakers.ts` | `meetings/bot/modules/zoom-capture/src/speakers.ts` |
| `core/meetings/modules/zoom-capture/tsconfig.json` | `meetings/bot/modules/zoom-capture/tsconfig.json` |
| `core/meetings/routes.v1.json` | `meetings/meeting-api/routes.v1.json` |
| `core/meetings/services/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/services/bot/Dockerfile` | `meetings/bot/Dockerfile` |
| `core/meetings/services/bot/Dockerfile.mock` | `meetings/bot/Dockerfile.mock` |
| `core/meetings/services/bot/README.md` | `meetings/bot/README.md` |
| `core/meetings/services/bot/build-browser-utils.mjs` | `meetings/bot/build-browser-utils.mjs` |
| `core/meetings/services/bot/entrypoint.sh` | `meetings/bot/entrypoint.sh` |
| `core/meetings/services/bot/eval/.gitignore` | `meetings/bot/eval/.gitignore` |
| `core/meetings/services/bot/eval/Makefile` | `meetings/bot/eval/Makefile` |
| `core/meetings/services/bot/eval/O6-STANDALONE.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/services/bot/eval/README.md` | `meetings/bot/eval/README.md` |
| `core/meetings/services/bot/eval/RUNBOOK.md` | left: notes and one-off measurements that nothing reads |
| `core/meetings/services/bot/eval/attribute.mjs` | `meetings/bot/eval/attribute.mjs` |
| `core/meetings/services/bot/eval/config.env.example` | `meetings/bot/eval/config.env.example` |
| `core/meetings/services/bot/eval/feed.mjs` | `meetings/bot/eval/feed.mjs` |
| `core/meetings/services/bot/eval/run.sh` | `meetings/bot/eval/run.sh` |
| `core/meetings/services/bot/eval/verdict.mjs` | `meetings/bot/eval/verdict.mjs` |
| `core/meetings/services/bot/eval/verify.sh` | `meetings/bot/eval/verify.sh` |
| `core/meetings/services/bot/eval/viewer/` | `meetings/bot/eval/viewer/` |
| `core/meetings/services/bot/mock/README.md` | `meetings/bot/mock/README.md` |
| `core/meetings/services/bot/mock/main.ts` | `meetings/bot/mock/main.ts` |
| `core/meetings/services/bot/mock/mock.test.ts` | `meetings/bot/mock/tests/mock.test.ts` |
| `core/meetings/services/bot/mock/scenarios.ts` | `meetings/bot/mock/scenarios.ts` |
| `core/meetings/services/bot/package.json` | `meetings/bot/package.json` |
| `core/meetings/services/bot/scripts/` | `meetings/bot/scripts/` |
| `core/meetings/services/bot/src/README.md` | `meetings/bot/src/README.md` |
| `core/meetings/services/bot/src/adapters/README.md` | `meetings/bot/src/adapters/README.md` |
| `core/meetings/services/bot/src/adapters/acts-redis.test.ts` | `meetings/bot/src/adapters/tests/acts-redis.test.ts` |
| `core/meetings/services/bot/src/adapters/acts-redis.ts` | `meetings/bot/src/adapters/acts-redis.ts` |
| `core/meetings/services/bot/src/adapters/lifecycle-http.test.ts` | `meetings/bot/src/adapters/tests/lifecycle-http.test.ts` |
| `core/meetings/services/bot/src/adapters/lifecycle-http.ts` | `meetings/bot/src/adapters/lifecycle-http.ts` |
| `core/meetings/services/bot/src/adapters/redis-lazy-connect.test.ts` | `meetings/bot/src/adapters/tests/redis-lazy-connect.test.ts` |
| `core/meetings/services/bot/src/adapters/redis-lazy-connect.ts` | `meetings/bot/src/adapters/redis-lazy-connect.ts` |
| `core/meetings/services/bot/src/adapters/transcript-redis.test.ts` | `meetings/bot/src/adapters/tests/transcript-redis.test.ts` |
| `core/meetings/services/bot/src/adapters/transcript-redis.ts` | `meetings/bot/src/adapters/transcript-redis.ts` |
| `core/meetings/services/bot/src/aloneness.test.ts` | `meetings/bot/src/orchestrator/aloneness/tests/monitor.test.ts` |
| `core/meetings/services/bot/src/aloneness.ts` | `meetings/bot/src/orchestrator/aloneness/monitor.ts` |
| `core/meetings/services/bot/src/capture-bridge.boundary.test.ts` | `meetings/bot/src/capture/tests/bridge.boundary.test.ts` |
| `core/meetings/services/bot/src/capture-bridge.ts` | `meetings/bot/src/capture/bridge.ts` |
| `core/meetings/services/bot/src/config.test.ts` | `meetings/bot/src/config/tests/config.test.ts` |
| `core/meetings/services/bot/src/config.ts` | `meetings/bot/src/config/config.ts` |
| `core/meetings/services/bot/src/contracts.ts` | `meetings/bot/src/config/contracts.ts` |
| `core/meetings/services/bot/src/csrc-capture.boundary.test.ts` | `meetings/bot/src/capture/page/tests/transport-sensor.boundary.test.ts` |
| `core/meetings/services/bot/src/csrc-wiring.test.ts` | `meetings/bot/src/capture/tests/transport-edges.test.ts` |
| `core/meetings/services/bot/src/entrypoint.test.ts` | `meetings/bot/src/tests/entrypoint.test.ts` |
| `core/meetings/services/bot/src/index.ts` | `meetings/bot/src/index.ts` |
| `core/meetings/services/bot/src/join-driver.test.ts` | `meetings/bot/src/join/tests/driver.test.ts` |
| `core/meetings/services/bot/src/join-driver.ts` | `meetings/bot/src/join/driver.ts` |
| `core/meetings/services/bot/src/join-evidence.test.ts` | `meetings/bot/src/join/tests/evidence.test.ts` |
| `core/meetings/services/bot/src/join-evidence.ts` | `meetings/bot/src/join/evidence.ts` |
| `core/meetings/services/bot/src/live-pipeline.test.ts` | `meetings/bot/src/transcription/tests/live-pipeline.test.ts` |
| `core/meetings/services/bot/src/orchestrator.test.ts` | `meetings/bot/src/orchestrator/tests/orchestrator.test.ts` |
| `core/meetings/services/bot/src/orchestrator.ts` | `meetings/bot/src/orchestrator/orchestrator.ts` |
| `core/meetings/services/bot/src/pipeline.test.ts` | `meetings/bot/src/transcription/tests/bot-pipeline.test.ts` |
| `core/meetings/services/bot/src/pipeline.ts` | `meetings/bot/src/transcription/bot-pipeline.ts` |
| `core/meetings/services/bot/src/ports.ts` | `meetings/bot/src/orchestrator/ports.ts` |
| `core/meetings/services/bot/src/recording.test.ts` | `meetings/bot/src/recording/tests/chunk-sink.test.ts` |
| `core/meetings/services/bot/src/recording.ts` | `meetings/bot/src/recording/chunk-sink.ts` |
| `core/meetings/services/bot/src/replay.test.ts` | `meetings/bot/src/transcription/tests/replay.test.ts` |
| `core/meetings/services/bot/src/signal-upload.test.ts` | `meetings/bot/src/telemetry/tests/upload.test.ts` |
| `core/meetings/services/bot/src/signal-upload.ts` | `meetings/bot/src/telemetry/upload.ts` |
| `core/meetings/services/bot/src/signals.test.ts` | `meetings/bot/src/orchestrator/tests/signals.test.ts` |
| `core/meetings/services/bot/src/signals.ts` | `meetings/bot/src/orchestrator/signals.ts` |
| `core/meetings/services/bot/src/speaker-hints.test.ts` | `meetings/bot/src/capture/tests/speaker-hints.test.ts` |
| `core/meetings/services/bot/src/stress.test.ts` | `meetings/bot/src/orchestrator/tests/stress.test.ts` |
| `core/meetings/services/bot/src/stt-faults.test.ts` | `meetings/bot/src/transcription/tests/stt-faults.test.ts` |
| `core/meetings/services/bot/src/stt-faults.ts` | `meetings/bot/src/transcription/stt-faults.ts` |
| `core/meetings/services/bot/src/teams-caption-wiring.test.ts` | `meetings/bot/src/capture/tests/teams-captions.test.ts` |
| `core/meetings/services/bot/src/teams-speaker-animation.boundary.test.ts` | `meetings/bot/src/capture/page/tests/teams-signals.boundary.test.ts` |
| `core/meetings/services/bot/src/teardown-sidecars.test.ts` | `meetings/bot/src/telemetry/tests/teardown-sidecars.test.ts` |
| `core/meetings/services/bot/src/telemetry-recorder.test.ts` | `meetings/bot/src/telemetry/tests/recorder.test.ts` |
| `core/meetings/services/bot/src/telemetry.test.ts` | `meetings/bot/src/telemetry/tests/telemetry.test.ts` |
| `core/meetings/services/bot/src/telemetry.ts` | `meetings/bot/src/telemetry/recorder.ts` |
| `core/meetings/services/bot/src/test-doubles.ts` | `meetings/bot/src/orchestrator/tests/test-doubles.ts` |
| `core/meetings/services/bot/src/tts-playback.ts` | `meetings/bot/src/recording/tts-playback.ts` |
| `core/meetings/services/bot/src/zoom-speaker-wiring.test.ts` | `meetings/bot/src/capture/tests/zoom-speakers.test.ts` |
| `core/meetings/services/bot/tsconfig.json` | `meetings/bot/tsconfig.json` |
| `core/meetings/services/bot/warm-hf-cache.mjs` | `meetings/bot/warm-hf-cache.mjs` |
| `core/meetings/services/desktop/README.md` | `meetings/desktop/README.md` |
| `core/meetings/services/desktop/package.json` | `meetings/desktop/package.json` |
| `core/meetings/services/desktop/scripts/` | `meetings/desktop/scripts/` |
| `core/meetings/services/desktop/src/README.md` | `meetings/desktop/src/README.md` |
| `core/meetings/services/desktop/src/access.test.ts` | `meetings/desktop/src/tests/access.test.ts` |
| `core/meetings/services/desktop/src/access.ts` | `meetings/desktop/src/access.ts` |
| `core/meetings/services/desktop/src/desktop-e2e.live.test.ts` | `meetings/desktop/src/tests/desktop-e2e.live.test.ts` |
| `core/meetings/services/desktop/src/desktop.ts` | `meetings/desktop/src/desktop.ts` |
| `core/meetings/services/desktop/src/health.test.ts` | `meetings/desktop/src/tests/health.test.ts` |
| `core/meetings/services/desktop/src/recording-e2e.test.ts` | `meetings/desktop/src/tests/recording-e2e.test.ts` |
| `core/meetings/services/desktop/src/recording-sink.test.ts` | `meetings/desktop/src/tests/recording-sink.test.ts` |
| `core/meetings/services/desktop/src/recording-sink.ts` | `meetings/desktop/src/recording-sink.ts` |
| `core/meetings/services/desktop/src/transcript-store.test.ts` | `meetings/desktop/src/tests/transcript-store.test.ts` |
| `core/meetings/services/desktop/tsconfig.json` | `meetings/desktop/tsconfig.json` |
| `core/meetings/services/mcp/.dockerignore` | `meetings/clients/mcp/Dockerfile.dockerignore` |
| `core/meetings/services/mcp/Dockerfile` | `meetings/clients/mcp/Dockerfile` |
| `core/meetings/services/mcp/README.md` | `meetings/clients/mcp/README.md` |
| `core/meetings/services/mcp/pyproject.toml` | `meetings/clients/mcp/pyproject.toml` |
| `core/meetings/services/mcp/routes.v1.json` | `meetings/clients/mcp/vexa_mcp/routes.v1.json` |
| `core/meetings/services/mcp/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/services/mcp/src/vexa_mcp/README.md` | `meetings/clients/mcp/vexa_mcp/README.md` |
| `core/meetings/services/mcp/src/vexa_mcp/__init__.py` | `meetings/clients/mcp/vexa_mcp/__init__.py` |
| `core/meetings/services/mcp/src/vexa_mcp/__main__.py` | `meetings/clients/mcp/vexa_mcp/__main__.py` |
| `core/meetings/services/mcp/src/vexa_mcp/app.py` | `meetings/clients/mcp/vexa_mcp/app.py` |
| `core/meetings/services/mcp/src/vexa_mcp/bind.py` | `meetings/clients/mcp/vexa_mcp/bind.py` |
| `core/meetings/services/mcp/src/vexa_mcp/config.v1.json` | `meetings/clients/mcp/vexa_mcp/config.v1.json` |
| `core/meetings/services/mcp/src/vexa_mcp/config_preflight.py` | `meetings/shared/library/vexa_shared/settings_check/` |
| `core/meetings/services/mcp/src/vexa_mcp/discover.py` | `meetings/clients/mcp/vexa_mcp/discover.py` |
| `core/meetings/services/mcp/src/vexa_mcp/identity.py` | `meetings/clients/mcp/vexa_mcp/identity.py` |
| `core/meetings/services/mcp/src/vexa_mcp/link_parser.py` | `meetings/clients/mcp/vexa_mcp/link_parser.py` |
| `core/meetings/services/mcp/src/vexa_mcp/manifest.py` | `meetings/clients/mcp/vexa_mcp/manifest.py` |
| `core/meetings/services/mcp/src/vexa_mcp/notices.py` | `meetings/clients/mcp/vexa_mcp/notices.py` |
| `core/meetings/services/mcp/src/vexa_mcp/prompts.py` | `meetings/clients/mcp/vexa_mcp/prompts.py` |
| `core/meetings/services/mcp/src/vexa_mcp/register.py` | `meetings/clients/mcp/vexa_mcp/register.py` |
| `core/meetings/services/mcp/src/vexa_mcp/streamable_http.py` | `meetings/clients/mcp/vexa_mcp/streamable_http.py` |
| `core/meetings/services/mcp/src/vexa_mcp/tool_errors.py` | `meetings/clients/mcp/vexa_mcp/tool_errors.py` |
| `core/meetings/services/mcp/tests/README.md` | `meetings/clients/mcp/tests/README.md` |
| `core/meetings/services/mcp/tests/conftest.py` | left: test helpers; the tests now have their own |
| `core/meetings/services/mcp/tests/test_app.py` | `meetings/clients/mcp/tests/test_app.py` |
| `core/meetings/services/mcp/tests/test_assembled_call_path.py` | `meetings/clients/mcp/tests/test_assembled_call_path.py` |
| `core/meetings/services/mcp/tests/test_assembled_surface.py` | `meetings/clients/mcp/tests/test_assembled_surface.py` |
| `core/meetings/services/mcp/tests/test_assembled_surface_agent.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/meetings/services/mcp/tests/test_assembly.py` | `meetings/clients/mcp/tests/test_assembly.py` |
| `core/meetings/services/mcp/tests/test_bind.py` | `meetings/clients/mcp/tests/test_bind.py` |
| `core/meetings/services/mcp/tests/test_denial_reaches_the_agent.py` | `meetings/clients/mcp/tests/test_denial_reaches_the_agent.py` |
| `core/meetings/services/mcp/tests/test_discover.py` | `meetings/clients/mcp/tests/test_discover.py` |
| `core/meetings/services/mcp/tests/test_health.py` | `meetings/clients/mcp/tests/test_health.py` |
| `core/meetings/services/mcp/tests/test_identity_vocabulary.py` | `meetings/clients/mcp/tests/test_identity_vocabulary.py` |
| `core/meetings/services/mcp/tests/test_manifest_files.py` | `meetings/clients/mcp/tests/test_manifest_files.py` |
| `core/meetings/services/mcp/tests/test_mcp_sessioned_sse.py` | `meetings/clients/mcp/tests/test_mcp_sessioned_sse.py` |
| `core/meetings/services/mcp/tests/test_mcp_surface.py` | `meetings/clients/mcp/tests/test_mcp_surface.py` |
| `core/meetings/services/mcp/tests/test_meeting_db_id_addressing.py` | `meetings/clients/mcp/tests/test_meeting_db_id_addressing.py` |
| `core/meetings/services/mcp/tests/test_parse_meeting_link.py` | `meetings/clients/mcp/tests/test_parse_meeting_link.py` |
| `core/meetings/services/mcp/tests/test_register.py` | `meetings/clients/mcp/tests/test_register.py` |
| `core/meetings/services/mcp/tests/test_standing_notices.py` | `meetings/clients/mcp/tests/test_standing_notices.py` |
| `core/meetings/services/mcp/tests/test_tool_auth.py` | `meetings/clients/mcp/tests/test_tool_auth.py` |
| `core/meetings/services/mcp/tests/test_tool_error_shape.py` | `meetings/clients/mcp/tests/test_tool_error_shape.py` |
| `core/meetings/services/mcp/uv.lock` | `meetings/clients/mcp/uv.lock` |
| `core/meetings/services/meeting-api/.dockerignore` | `meetings/meeting-api/.dockerignore` |
| `core/meetings/services/meeting-api/Dockerfile` | `meetings/meeting-api/Dockerfile` |
| `core/meetings/services/meeting-api/README.md` | `meetings/meeting-api/README.md` |
| `core/meetings/services/meeting-api/pyproject.toml` | `meetings/meeting-api/pyproject.toml` |
| `core/meetings/services/meeting-api/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/services/meeting-api/src/meeting_api/README.md` | `meetings/meeting-api/vexa_meeting_api/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/__init__.py` | `meetings/meeting-api/vexa_meeting_api/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/__main__.py` | `meetings/meeting-api/vexa_meeting_api/__main__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/app.py` | `meetings/meeting-api/vexa_meeting_api/app.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/adapters.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/auto_join.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/sweep.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/env_flags.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/env_flags.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/fakes.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/fakes/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/invocation.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/invocation.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/ports.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/ports/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/router.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/router.py` |
| `core/meetings/services/meeting-api/src/meeting_api/bot_spawn/service.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/` |
| `core/meetings/services/meeting-api/src/meeting_api/calendar_sync/README.md` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/calendar_sync/__init__.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/calendar_sync/adapters.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/fetch.py` |
| `core/meetings/services/meeting-api/src/meeting_api/calendar_sync/runner.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/runner.py` |
| `core/meetings/services/meeting-api/src/meeting_api/calendar_sync/service.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/README.md` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/__init__.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/adapters.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/app.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/app.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/db_writer.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/db_writer.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/fakes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/fakes.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/ingest.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/ingest.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/meeting_link.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/meeting_link.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/models.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/models.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/obs.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/obs.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/ports.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/ports.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/projection.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/projection.py` |
| `core/meetings/services/meeting-api/src/meeting_api/collector/transcript_import.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/import_.py` |
| `core/meetings/services/meeting-api/src/meeting_api/config.v1.json` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/config.v1.json` |
| `core/meetings/services/meeting-api/src/meeting_api/config_preflight.py` | `meetings/shared/library/vexa_shared/settings_check/` |
| `core/meetings/services/meeting-api/src/meeting_api/db.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/db.py` |
| `core/meetings/services/meeting-api/src/meeting_api/events.py` | `meetings/meeting-api/vexa_meeting_api/events/bus.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/join_evidence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/evidence.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/machine.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/occurrence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/occurrence.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/provenance.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/provenance.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/receiver.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/receiver.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/reconcile.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/reconcile/` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/retry.py` | left: an unused job schedule and an unused retry of joins |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/stop.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/user_stop.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/stop_router.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/router.py` |
| `core/meetings/services/meeting-api/src/meeting_api/lifecycle/webhook.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/status_webhook.py` |
| `core/meetings/services/meeting-api/src/meeting_api/obs.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/logs.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recording_codec.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/codec.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/README.md` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/__init__.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/adapters.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/deletion.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/deletion.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/fakes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/fakes.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/jsonb.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/record.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/ports.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/ports.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/router.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/router.py` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/service.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/` |
| `core/meetings/services/meeting-api/src/meeting_api/recordings/signal_janitor.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/signal_tape_budget.py` |
| `core/meetings/services/meeting-api/src/meeting_api/scheduling/` | left: an unused job schedule and an unused retry of joins |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/README.md` | `meetings/meeting-api/vexa_meeting_api/bots/authority/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/__init__.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/adapters.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/` |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/models.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/` |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/ports.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/ports.py` |
| `core/meetings/services/meeting-api/src/meeting_api/service_authority/sweep.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/sweep.py` |
| `core/meetings/services/meeting-api/src/meeting_api/sessions/` | `meetings/meeting-api/vexa_meeting_api/meeting/tables/` |
| `core/meetings/services/meeting-api/src/meeting_api/sweeps/` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/README.md` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/README.md` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/__init__.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/__init__.py` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/delivery.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/ledger.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/ledger.py` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/retry.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/ssrf.py` | `meetings/shared/library/vexa_shared/outbound_url/` |
| `core/meetings/services/meeting-api/src/meeting_api/webhooks/system.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/sink.py` |
| `core/meetings/services/meeting-api/tests/README.md` | `meetings/meeting-api/tests/README.md` |
| `core/meetings/services/meeting-api/tests/collector_contracts.py` | `meetings/meeting-api/doubles/public_api_contract.py` |
| `core/meetings/services/meeting-api/tests/conftest.py` | `meetings/meeting-api/doubles/pytest_fixtures.py` |
| `core/meetings/services/meeting-api/tests/test_absolute_times.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_absolute_times.py` |
| `core/meetings/services/meeting-api/tests/test_api_agility.py` | `meetings/meeting-api/tests/test_public_api_hostile_input.py` |
| `core/meetings/services/meeting-api/tests/test_app.py` | `meetings/meeting-api/tests/test_app.py` |
| `core/meetings/services/meeting-api/tests/test_authenticated_spawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_signed_in_spawn.py` |
| `core/meetings/services/meeting-api/tests/test_auto_join_occurrence_matrix.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_occurrence.py` |
| `core/meetings/services/meeting-api/tests/test_auto_join_recording_parity.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/tests/test_records_like_manual.py` |
| `core/meetings/services/meeting-api/tests/test_auto_join_sweep.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/auto_join/tests/test_sweep.py` |
| `core/meetings/services/meeting-api/tests/test_bot_spawn.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_request_bot.py` |
| `core/meetings/services/meeting-api/tests/test_calendar_sync.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_sync.py` |
| `core/meetings/services/meeting-api/tests/test_calendar_sync_edges.py` | `meetings/meeting-api/vexa_meeting_api/schedule/calendar_sync/tests/test_sync_routes.py` |
| `core/meetings/services/meeting-api/tests/test_collector_api.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_read_routes.py` |
| `core/meetings/services/meeting-api/tests/test_collector_health.py` | `meetings/meeting-api/tests/test_health_liveness.py` |
| `core/meetings/services/meeting-api/tests/test_completed_artifact_deletion.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_delete_completed.py` |
| `core/meetings/services/meeting-api/tests/test_config_contract.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_config_declaration.py` |
| `core/meetings/services/meeting-api/tests/test_continue_meeting.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_continue_meeting.py` |
| `core/meetings/services/meeting-api/tests/test_contract_conformance.py` | `meetings/meeting-api/tests/test_public_api_contract.py` |
| `core/meetings/services/meeting-api/tests/test_db_pool.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_db_pool.py` |
| `core/meetings/services/meeting-api/tests/test_db_writer.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_db_writer.py` |
| `core/meetings/services/meeting-api/tests/test_env_flags.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_env_flags.py` |
| `core/meetings/services/meeting-api/tests/test_flows_publish.py` | `meetings/meeting-api/tests/test_meeting_events_published.py` |
| `core/meetings/services/meeting-api/tests/test_health.py` | `meetings/meeting-api/tests/test_health.py` |
| `core/meetings/services/meeting-api/tests/test_identity_vocabulary.py` | `meetings/meeting-api/tests/test_no_retired_identity_names.py` |
| `core/meetings/services/meeting-api/tests/test_ingest.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_ingest.py` |
| `core/meetings/services/meeting-api/tests/test_join_evidence.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/join_evidence/tests/test_classify.py` |
| `core/meetings/services/meeting-api/tests/test_join_retry.py` | left: an unused job schedule and an unused retry of joins |
| `core/meetings/services/meeting-api/tests/test_lifecycle_cascade.py` | `meetings/meeting-api/tests/test_meeting_end_to_end.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_diagnostics.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_end_reasons.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_durable.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_durable_status.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_fixtures.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_three_scenarios.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_http.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_receiver.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_machine.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_status.py` |
| `core/meetings/services/meeting-api/tests/test_lifecycle_seam.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_hostile_events.py` |
| `core/meetings/services/meeting-api/tests/test_list_event_order.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_list_order.py` |
| `core/meetings/services/meeting-api/tests/test_main_auto_join_wiring.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_auto_join_loop.py` |
| `core/meetings/services/meeting-api/tests/test_main_ensure_fts_index_wiring.py` | `meetings/meeting-api/vexa_meeting_api/boot/tests/test_search_index_loop.py` |
| `core/meetings/services/meeting-api/tests/test_max_bots.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_max_bots.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_annotate.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_annotate.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_by_db_id.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_address_by_id.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_docs.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_docs.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_intent.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_intent.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_link.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_meeting_link.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_participants.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_participants.py` |
| `core/meetings/services/meeting-api/tests/test_meeting_workspace_bind.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_workspace.py` |
| `core/meetings/services/meeting-api/tests/test_native_feed.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_live_feed_single_writer.py` |
| `core/meetings/services/meeting-api/tests/test_native_id_api_v1.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_address_by_room.py` |
| `core/meetings/services/meeting-api/tests/test_person_bot_name.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_default_bot_name.py` |
| `core/meetings/services/meeting-api/tests/test_pipeline_health.py` | `meetings/meeting-api/tests/test_health_pipeline.py` |
| `core/meetings/services/meeting-api/tests/test_planned_meetings.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_planned.py` |
| `core/meetings/services/meeting-api/tests/test_planned_upgrade.py` | `meetings/meeting-api/vexa_meeting_api/bots/spawn/tests/test_claim_planned.py` |
| `core/meetings/services/meeting-api/tests/test_reclaim_seam.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_reclaim.py` |
| `core/meetings/services/meeting-api/tests/test_recording_golden.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_master_golden.py` |
| `core/meetings/services/meeting-api/tests/test_recordings.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_upload_finalize.py` |
| `core/meetings/services/meeting-api/tests/test_recordings_list_page.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_list_page.py` |
| `core/meetings/services/meeting-api/tests/test_recordings_range.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_range.py` |
| `core/meetings/services/meeting-api/tests/test_redis_client_hardening.py` | `meetings/meeting-api/tests/test_source_redis_clients.py` |
| `core/meetings/services/meeting-api/tests/test_redis_degraded_startup.py` | `meetings/meeting-api/tests/test_starts_without_redis.py` |
| `core/meetings/services/meeting-api/tests/test_response_secret_projection.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_projection_by_reader.py` |
| `core/meetings/services/meeting-api/tests/test_robustness_seam.py` | `meetings/meeting-api/tests/test_faults_and_races.py` |
| `core/meetings/services/meeting-api/tests/test_runtime_destroy_terminal_e2e.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_workload_destroyed.py` |
| `core/meetings/services/meeting-api/tests/test_scheduling.py` | left: an unused job schedule and an unused retry of joins |
| `core/meetings/services/meeting-api/tests/test_service_authority.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/tests/test_authority.py` |
| `core/meetings/services/meeting-api/tests/test_service_denial_passthrough.py` | `meetings/meeting-api/vexa_meeting_api/bots/authority/tests/test_denial_message.py` |
| `core/meetings/services/meeting-api/tests/test_service_provenance.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_provenance.py` |
| `core/meetings/services/meeting-api/tests/test_signal_tapes.py` | `meetings/meeting-api/vexa_meeting_api/outputs/recordings/tests/test_signal_tapes.py` |
| `core/meetings/services/meeting-api/tests/test_single_flight.py` | `meetings/meeting-api/vexa_meeting_api/machinery/infra/tests/test_single_flight.py` |
| `core/meetings/services/meeting-api/tests/test_slim_meetings_list.py` | `meetings/meeting-api/vexa_meeting_api/meeting/record/tests/test_list_page.py` |
| `core/meetings/services/meeting-api/tests/test_stop_is_stop.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/tests/test_stop_is_final.py` |
| `core/meetings/services/meeting-api/tests/test_stop_route.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/stop/tests/test_stop_route.py` |
| `core/meetings/services/meeting-api/tests/test_stream_retention.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_stream_retention.py` |
| `core/meetings/services/meeting-api/tests/test_stress_seam.py` | `meetings/meeting-api/tests/test_heavy_load.py` |
| `core/meetings/services/meeting-api/tests/test_system_webhook.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/system/tests/test_system_webhook.py` |
| `core/meetings/services/meeting-api/tests/test_transcript_import.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_import.py` |
| `core/meetings/services/meeting-api/tests/test_transcript_merge.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_read_merge.py` |
| `core/meetings/services/meeting-api/tests/test_transcript_search.py` | `meetings/meeting-api/vexa_meeting_api/outputs/transcripts/tests/test_search.py` |
| `core/meetings/services/meeting-api/tests/test_transcript_share.py` | `meetings/meeting-api/vexa_meeting_api/meeting/sharing/tests/test_share_link.py` |
| `core/meetings/services/meeting-api/tests/test_tx_scope.py` | `meetings/meeting-api/tests/test_source_transaction_scope.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_delivery.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_delivery.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_identity.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/tests/test_status_webhook_identity.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_ledger.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_ledger.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_seam.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_retry_backoff.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_signing.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_signing.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_ssrf.py` | `meetings/meeting-api/vexa_meeting_api/events/webhooks/tests/test_ssrf.py` |
| `core/meetings/services/meeting-api/tests/test_webhook_wiring.py` | `meetings/meeting-api/vexa_meeting_api/bots/lifecycle/callbacks/tests/test_customer_webhook.py` |
| `core/meetings/services/meeting-api/tests/test_xtenant_isolation.py` | `meetings/meeting-api/tests/test_no_cross_account_reads.py` |
| `core/meetings/services/meeting-api/uv.lock` | `meetings/meeting-api/uv.lock` |
| `core/meetings/services/transcription/Dockerfile` | `meetings/transcription/Dockerfile` |
| `core/meetings/services/transcription/Dockerfile.cpu` | `meetings/transcription/Dockerfile.cpu` |
| `core/meetings/services/transcription/README.md` | `meetings/transcription/README.md` |
| `core/meetings/services/transcription/pyproject.toml` | `meetings/transcription/pyproject.toml` |
| `core/meetings/services/transcription/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/services/transcription/src/transcription/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/meetings/services/transcription/src/transcription/__init__.py` | `meetings/transcription/vexa_transcription/__init__.py` |
| `core/meetings/services/transcription/src/transcription/__main__.py` | `meetings/transcription/vexa_transcription/__main__.py` |
| `core/meetings/services/transcription/src/transcription/main.py` | `meetings/transcription/vexa_transcription/app.py` |
| `core/meetings/services/transcription/tests/` | `meetings/transcription/tests/` |
| `core/meetings/services/transcription/uv.lock` | `meetings/transcription/uv.lock` |
| `core/runtime/.dockerignore` | `.dockerignore` |
| `core/runtime/Dockerfile` | `meetings/runtime/Dockerfile` |
| `core/runtime/README.md` | `meetings/runtime/README.md` |
| `core/runtime/contracts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/runtime/contracts/runtime.v1/` | `meetings/shared/contracts/runtime.v1/` |
| `core/runtime/contracts/schedule.v1/` | `meetings/shared/contracts/schedule.v1/` |
| `core/runtime/pyproject.toml` | `meetings/runtime/pyproject.toml` |
| `core/runtime/src/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/runtime/src/runtime_kernel/README.md` | `meetings/runtime/vexa_runtime/README.md` |
| `core/runtime/src/runtime_kernel/__init__.py` | `meetings/runtime/vexa_runtime/__init__.py` |
| `core/runtime/src/runtime_kernel/__main__.py` | `meetings/runtime/vexa_runtime/__main__.py` |
| `core/runtime/src/runtime_kernel/api.py` | `meetings/runtime/vexa_runtime/app.py` |
| `core/runtime/src/runtime_kernel/backend.py` | `meetings/runtime/vexa_runtime/backends/port.py` |
| `core/runtime/src/runtime_kernel/callbacks.py` | `meetings/runtime/vexa_runtime/workload/events.py` |
| `core/runtime/src/runtime_kernel/clock.py` | `meetings/runtime/vexa_runtime/workload/clock.py` |
| `core/runtime/src/runtime_kernel/config.v1.json` | `meetings/runtime/vexa_runtime/service/config.v1.json` |
| `core/runtime/src/runtime_kernel/config_preflight.py` | `meetings/runtime/vexa_runtime/service/declared_settings.py` |
| `core/runtime/src/runtime_kernel/docker_backend.py` | `meetings/runtime/vexa_runtime/backends/docker/backend.py` |
| `core/runtime/src/runtime_kernel/enforcement.py` | `meetings/runtime/vexa_runtime/workload/limits.py` |
| `core/runtime/src/runtime_kernel/isolation.py` | `meetings/runtime/vexa_runtime/backends/process/identity.py` |
| `core/runtime/src/runtime_kernel/k8s_backend.py` | `meetings/runtime/vexa_runtime/backends/k8s/backend.py` |
| `core/runtime/src/runtime_kernel/kernel.py` | `meetings/runtime/vexa_runtime/workload/runtime.py` |
| `core/runtime/src/runtime_kernel/models.py` | `meetings/runtime/vexa_runtime/spec/shapes.py` |
| `core/runtime/src/runtime_kernel/mounts.py` | `meetings/runtime/vexa_runtime/spec/mounts.py` |
| `core/runtime/src/runtime_kernel/obs.py` | `meetings/runtime/vexa_runtime/service/logs.py` |
| `core/runtime/src/runtime_kernel/process_backend.py` | `meetings/runtime/vexa_runtime/backends/process/backend.py` |
| `core/runtime/src/runtime_kernel/profiles.py` | `meetings/runtime/vexa_runtime/profiles/deployment.py` |
| `core/runtime/src/runtime_kernel/scheduler.py` | `meetings/runtime/vexa_runtime/scheduler/scheduler.py` |
| `core/runtime/src/runtime_kernel/store.py` | `meetings/runtime/vexa_runtime/workload/store.py` |
| `core/runtime/tests/README.md` | `meetings/runtime/tests/README.md` |
| `core/runtime/tests/test_api.py` | `meetings/runtime/tests/test_api.py` |
| `core/runtime/tests/test_backend_select.py` | `meetings/runtime/tests/test_backend_select.py` |
| `core/runtime/tests/test_callback_retry.py` | `meetings/runtime/tests/test_callback_retry.py` |
| `core/runtime/tests/test_config_contract.py` | `meetings/runtime/tests/test_config_contract.py` |
| `core/runtime/tests/test_docker_backend.py` | `meetings/runtime/tests/test_docker_backend.py` |
| `core/runtime/tests/test_enforcement.py` | `meetings/runtime/tests/test_enforcement.py` |
| `core/runtime/tests/test_health.py` | `meetings/runtime/tests/test_health.py` |
| `core/runtime/tests/test_isolation.py` | `meetings/runtime/tests/test_isolation.py` |
| `core/runtime/tests/test_k8s_backend.py` | `meetings/runtime/tests/test_k8s_backend.py` |
| `core/runtime/tests/test_k8s_command_wiring.py` | `meetings/runtime/tests/test_k8s_command_wiring.py` |
| `core/runtime/tests/test_lifecycle.py` | `meetings/runtime/tests/test_lifecycle.py` |
| `core/runtime/tests/test_mounts.py` | `meetings/runtime/tests/test_mounts.py` |
| `core/runtime/tests/test_process_backend.py` | `meetings/runtime/tests/test_process_backend.py` |
| `core/runtime/tests/test_profile_image_conformance.py` | `meetings/runtime/tests/test_profile_image_conformance.py` |
| `core/runtime/tests/test_profiles.py` | `meetings/runtime/tests/test_profiles.py` |
| `core/runtime/tests/test_readopt.py` | `meetings/runtime/tests/test_readopt.py` |
| `core/runtime/tests/test_redis_client_hardening.py` | `meetings/runtime/tests/test_redis_client_hardening.py` |
| `core/runtime/tests/test_schedule_api.py` | `meetings/runtime/tests/test_schedule_api.py` |
| `core/runtime/tests/test_schedule_contract.py` | `meetings/runtime/tests/test_schedule_contract.py` |
| `core/runtime/tests/test_scheduler.py` | `meetings/runtime/tests/test_scheduler.py` |
| `core/runtime/tests/test_start_conflict.py` | `meetings/runtime/tests/test_start_conflict.py` |
| `core/runtime/tests/test_start_failed.py` | `meetings/runtime/tests/test_start_failed.py` |
| `core/runtime/tests/test_store.py` | `meetings/runtime/tests/test_store.py` |
| `core/runtime/tests/test_worker_image.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/runtime/tests/test_worker_naming.py` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `core/runtime/tests/test_workload_resources.py` | `meetings/runtime/tests/test_workload_resources.py` |
| `core/runtime/uv.lock` | `meetings/runtime/uv.lock` |
| `core/seam/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `core/seam/meeting-status-ws/` | `meetings/gateway/tests/meeting-status-ws/` |
| `core/workspaces/` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `deploy/README.md` | `meetings/shared/deploy/README.md` |
| `deploy/bin/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `deploy/bin/claude-creds-sync/` | left: a copy of an agent's sign-in, which left with the agent |
| `deploy/bin/redeploy-bot.sh` | left: an earlier way to run a stack for development |
| `deploy/compose/.env.example` | `meetings/shared/deploy/compose/.env.example` |
| `deploy/compose/Makefile` | `meetings/shared/deploy/compose/Makefile` |
| `deploy/compose/README.md` | `meetings/shared/deploy/compose/README.md` |
| `deploy/compose/bin/README.md` | `meetings/shared/deploy/compose/bin/README.md` |
| `deploy/compose/bin/dashboard-harness.sh` | left: an earlier way to run a stack for development |
| `deploy/compose/bin/provision-token` | `meetings/shared/deploy/compose/bin/provision-token` |
| `deploy/compose/bin/stack-test` | `meetings/shared/deploy/compose/bin/stack-test` |
| `deploy/compose/docker-compose.ci-cache.yml` | `meetings/shared/deploy/compose/docker-compose.ci-cache.yml` |
| `deploy/compose/docker-compose.dev.yml` | left: an earlier way to run a stack for development |
| `deploy/compose/docker-compose.hot.yml` | left: an earlier way to run a stack for development |
| `deploy/compose/docker-compose.yml` | `meetings/shared/deploy/compose/docker-compose.yml` |
| `deploy/compose/llm-shim/` | left: the model proxy of the agent |
| `deploy/compose/mint-dev-env.sh` | `meetings/shared/deploy/compose/mint-dev-env.sh` |
| `deploy/compose/probe.sh` | `meetings/shared/deploy/compose/probe.sh` |
| `deploy/compose/searxng/` | left: the web search of the agent |
| `deploy/compose/tests/README.md` | `meetings/shared/deploy/compose/tests/README.md` |
| `deploy/compose/tests/_token.py` | `meetings/shared/deploy/compose/tests/_token.py` |
| `deploy/compose/tests/_ws.py` | `meetings/shared/deploy/compose/tests/_ws.py` |
| `deploy/compose/tests/chaos_test.py` | `meetings/shared/deploy/compose/tests/chaos_test.py` |
| `deploy/compose/tests/compat/` | `meetings/shared/deploy/compose/tests/compat/` |
| `deploy/compose/tests/conftest.py` | `meetings/shared/deploy/compose/tests/conftest.py` |
| `deploy/compose/tests/dashboard_surface.py` | left: an earlier way to run a stack for development |
| `deploy/compose/tests/flows_wiring_test.py` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `deploy/compose/tests/mock_scenarios_test.py` | `meetings/shared/deploy/compose/tests/mock_scenarios_test.py` |
| `deploy/compose/tests/probe_wiring_test.py` | `meetings/shared/deploy/compose/tests/probe_wiring_test.py` |
| `deploy/compose/tests/provision_token_test.py` | `meetings/shared/deploy/compose/tests/provision_token_test.py` |
| `deploy/compose/tests/pyproject.toml` | `meetings/shared/deploy/compose/tests/pyproject.toml` |
| `deploy/compose/tests/service-authority.overlay.yml` | `meetings/shared/deploy/compose/tests/service-authority.overlay.yml` |
| `deploy/compose/tests/service_authority_fixture.py` | `meetings/shared/deploy/compose/tests/service_authority_fixture.py` |
| `deploy/compose/tests/service_authority_test.py` | `meetings/shared/deploy/compose/tests/service_authority_test.py` |
| `deploy/compose/tests/stack_test.py` | `meetings/shared/deploy/compose/tests/stack_test.py` |
| `deploy/compose/tests/stress_test.py` | `meetings/shared/deploy/compose/tests/stress_test.py` |
| `deploy/compose/tests/uv.lock` | `meetings/shared/deploy/compose/tests/uv.lock` |
| `deploy/compose/tests/wizard_stt_flow_test.py` | `meetings/shared/deploy/compose/tests/wizard_stt_flow_test.py` |
| `deploy/contracts/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `deploy/contracts/config.v1/` | `meetings/shared/contracts/config.v1/` |
| `deploy/contracts/execution-targets.v1/` | `meetings/shared/contracts/execution-targets.v1/` |
| `deploy/db-budget.json` | `meetings/shared/deploy/db-budget.json` |
| `deploy/dogfood/` | left: a private test installation, not part of the product |
| `deploy/execution-targets.example.json` | `meetings/shared/deploy/execution-targets.example.json` |
| `deploy/helm/Makefile` | `meetings/shared/deploy/helm/Makefile` |
| `deploy/helm/README.md` | `meetings/shared/deploy/helm/README.md` |
| `deploy/helm/charts/README.md` | `meetings/shared/deploy/helm/charts/README.md` |
| `deploy/helm/charts/vexa/.helmignore` | `meetings/shared/deploy/helm/charts/vexa/.helmignore` |
| `deploy/helm/charts/vexa/Chart.yaml` | `meetings/shared/deploy/helm/charts/vexa/Chart.yaml` |
| `deploy/helm/charts/vexa/README.md` | `meetings/shared/deploy/helm/charts/vexa/README.md` |
| `deploy/helm/charts/vexa/dashboards/` | left: the adoption panel for Grafana, which read tables of products that left |
| `deploy/helm/charts/vexa/templates/README.md` | `meetings/shared/deploy/helm/charts/vexa/templates/README.md` |
| `deploy/helm/charts/vexa/templates/_helpers.tpl` | `meetings/shared/deploy/helm/charts/vexa/templates/_helpers.tpl` |
| `deploy/helm/charts/vexa/templates/adoption-panel.yaml` | left: the adoption panel for Grafana, which read tables of products that left |
| `deploy/helm/charts/vexa/templates/deployment-admin-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-agent-api.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `deploy/helm/charts/vexa/templates/deployment-dashboard.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/dashboard/deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-gateway.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/gateway/deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-meeting-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/meeting-api/deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-minio.yaml` | left: MinIO, replaced by versitygw; Helm uses your own S3 |
| `deploy/helm/charts/vexa/templates/deployment-pgbouncer.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/pgbouncer-deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/deployment.yaml` |
| `deploy/helm/charts/vexa/templates/deployment-terminal.yaml` | left: the terminal client, which left; the dashboard is the web client |
| `deploy/helm/charts/vexa/templates/flows.yaml` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `deploy/helm/charts/vexa/templates/ingress.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/network/ingress.yaml` |
| `deploy/helm/charts/vexa/templates/job-migrations.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/job-migrations.yaml` |
| `deploy/helm/charts/vexa/templates/job-minio-init.yaml` | left: MinIO, replaced by versitygw; Helm uses your own S3 |
| `deploy/helm/charts/vexa/templates/pdb.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/pdb.yaml` |
| `deploy/helm/charts/vexa/templates/pvc-agent-workspaces.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/pvc-agent-workspaces.yaml` |
| `deploy/helm/charts/vexa/templates/pvc-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-pvc.yaml` |
| `deploy/helm/charts/vexa/templates/rbac-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/rbac.yaml` |
| `deploy/helm/charts/vexa/templates/secret.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/secret.yaml` |
| `deploy/helm/charts/vexa/templates/service-admin-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/identity/service.yaml` |
| `deploy/helm/charts/vexa/templates/service-agent-api.yaml` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `deploy/helm/charts/vexa/templates/service-dashboard.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/dashboard/service.yaml` |
| `deploy/helm/charts/vexa/templates/service-gateway.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/gateway/service.yaml` |
| `deploy/helm/charts/vexa/templates/service-meeting-api.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/meeting-api/service.yaml` |
| `deploy/helm/charts/vexa/templates/service-minio.yaml` | left: MinIO, replaced by versitygw; Helm uses your own S3 |
| `deploy/helm/charts/vexa/templates/service-pgbouncer.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/pgbouncer-service.yaml` |
| `deploy/helm/charts/vexa/templates/service-postgres.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/postgres-service.yaml` |
| `deploy/helm/charts/vexa/templates/service-redis.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/redis-service.yaml` |
| `deploy/helm/charts/vexa/templates/service-runtime.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/runtime/service.yaml` |
| `deploy/helm/charts/vexa/templates/service-terminal.yaml` | left: the terminal client, which left; the dashboard is the web client |
| `deploy/helm/charts/vexa/templates/statefulset-postgres.yaml` | `meetings/shared/deploy/helm/charts/vexa/templates/stores/postgres-statefulset.yaml` |
| `deploy/helm/charts/vexa/values-staging.yaml` | left: values of a private installation |
| `deploy/helm/charts/vexa/values-test.yaml` | `meetings/shared/deploy/helm/charts/vexa/values-test.yaml` |
| `deploy/helm/charts/vexa/values.yaml` | `meetings/shared/deploy/helm/charts/vexa/values.yaml` |
| `deploy/helm/probe.sh` | `meetings/shared/deploy/helm/probe.sh` |
| `deploy/helm/tests/` | `meetings/shared/deploy/helm/tests/` |
| `deploy/lite/Dockerfile.lite` | `meetings/shared/deploy/lite/Dockerfile.lite` |
| `deploy/lite/Dockerfile.lite.dockerignore` | `meetings/shared/deploy/lite/Dockerfile.lite.dockerignore` |
| `deploy/lite/Makefile` | `meetings/shared/deploy/lite/Makefile` |
| `deploy/lite/README.md` | `meetings/shared/deploy/lite/README.md` |
| `deploy/lite/bin/README.md` | `meetings/shared/deploy/lite/bin/README.md` |
| `deploy/lite/bin/provision-key.sh` | `meetings/shared/deploy/lite/bin/provision-key.sh` |
| `deploy/lite/bin/setup-pulseaudio-sinks.sh` | left: a script nothing started |
| `deploy/lite/bin/vexa-agent-worker` | left: the agent service, which left with its workspaces; an agent reads meetings through the API or MCP |
| `deploy/lite/bin/vexa-bot-launch` | `meetings/shared/deploy/lite/bin/vexa-bot-launch` |
| `deploy/lite/entrypoint.sh` | `meetings/shared/deploy/lite/entrypoint.sh` |
| `deploy/lite/probe.sh` | `meetings/shared/deploy/lite/probe.sh` |
| `deploy/lite/pyproject.toml` | `meetings/shared/deploy/lite/pyproject.toml` |
| `deploy/lite/supervisord.conf` | `meetings/shared/deploy/lite/supervisord.conf` |
| `deploy/lite/tests/README.md` | `meetings/shared/deploy/lite/tests/README.md` |
| `deploy/lite/tests/concurrent-bots.sh` | `meetings/shared/deploy/lite/tests/live/concurrent-bots.sh` |
| `deploy/lite/tests/test_env_file_hygiene.py` | `meetings/shared/deploy/lite/tests/offline/test_env_file_hygiene.py` |
| `deploy/lite/uv.lock` | `meetings/shared/deploy/lite/uv.lock` |
| `deploy/transcription/` | `meetings/transcription/deploy/` |
| `docs/ARCH-COMPLIANCE.md` | `shared/docs/ARCH-COMPLIANCE.md` |
| `docs/ARCHITECTURE.md` | `shared/docs/ARCHITECTURE.md` |
| `docs/CONTROL-PLANE.md` | left: a page about the agent, the terminal or the signals, which left |
| `docs/DELIVERY-COMPLIANCE.md` | `shared/docs/DELIVERY-COMPLIANCE.md` |
| `docs/DELIVERY-PREPARE.md` | `shared/docs/DELIVERY-PREPARE.md` |
| `docs/DELIVERY-TAKE.md` | `shared/docs/DELIVERY-TAKE.md` |
| `docs/DELIVERY.md` | `shared/docs/DELIVERY.md` |
| `docs/README.md` | `shared/docs/README.md` |
| `docs/WORKSPACES.md` | left: a page about the agent, the terminal or the signals, which left |
| `docs/adr/` | `shared/docs/adr/` |
| `docs/changelog.d/1021-terminal-show-more.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1022-meeting-links.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1313-codex-harness.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1314-personal-onboarding-global-stack.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1318-1320-m365-mailbox.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1415-one-intelligence.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1417-llm-shim.md` | left: the model proxy of the agent |
| `docs/changelog.d/1434-harness-child-reap.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1630-mcp-zoom-meeting-url.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/1648-group-meeting-binding.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/README.md` | `shared/docs/changelog.d/README.md` |
| `docs/changelog.d/agent-web-search.md` | left: a changelog entry that went into the changelog of its release |
| `docs/changelog.d/attendee-followup-exchange.md` | left: a changelog entry that went into the changelog of its release |
| `docs/docs/README.md` | `shared/docs/docs/README.md` |
| `docs/docs/agent-web-search.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/api/README.md` | `shared/docs/docs/api/README.md` |
| `docs/docs/api/agent.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/api/calendar.mdx` | `shared/docs/docs/api/calendar.mdx` |
| `docs/docs/api/errors.mdx` | `shared/docs/docs/api/errors.mdx` |
| `docs/docs/api/meetings.mdx` | `shared/docs/docs/api/meetings.mdx` |
| `docs/docs/api/settings.mdx` | `shared/docs/docs/api/settings.mdx` |
| `docs/docs/architecture/README.md` | `shared/docs/docs/architecture/README.md` |
| `docs/docs/architecture/architecture-as-code.mdx` | `shared/docs/docs/architecture/architecture-as-code.mdx` |
| `docs/docs/architecture/control-plane.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/architecture/dispatch.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/architecture/evaluation.mdx` | `shared/docs/docs/architecture/evaluation.mdx` |
| `docs/docs/architecture/execution.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/architecture/governance.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/architecture/identity-and-trust.mdx` | `shared/docs/docs/architecture/identity-and-trust.mdx` |
| `docs/docs/architecture/meeting-status-ws.md` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/architecture/modules.mdx` | `shared/docs/docs/architecture/modules.mdx` |
| `docs/docs/architecture/streaming.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/authenticated-bots.mdx` | `shared/docs/docs/authenticated-bots.mdx` |
| `docs/docs/authentication.mdx` | `shared/docs/docs/authentication.mdx` |
| `docs/docs/changelog.mdx` | `shared/docs/docs/changelog.mdx` |
| `docs/docs/chatgpt-transcript-share-links.mdx` | `shared/docs/docs/chatgpt-transcript-share-links.mdx` |
| `docs/docs/comparison.mdx` | `shared/docs/docs/comparison.mdx` |
| `docs/docs/concepts.mdx` | `shared/docs/docs/concepts.mdx` |
| `docs/docs/configuration.mdx` | `shared/docs/docs/configuration.mdx` |
| `docs/docs/core/README.md` | `shared/docs/docs/core/README.md` |
| `docs/docs/core/agents.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/core/identity.mdx` | `shared/docs/docs/core/identity.mdx` |
| `docs/docs/core/meetings.mdx` | `shared/docs/docs/core/meetings.mdx` |
| `docs/docs/core/runtime.mdx` | `shared/docs/docs/core/runtime.mdx` |
| `docs/docs/core/workspaces.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/deployment-kubernetes.mdx` | `shared/docs/docs/deployment-kubernetes.mdx` |
| `docs/docs/deployment-lite.mdx` | `shared/docs/docs/deployment-lite.mdx` |
| `docs/docs/deployment.mdx` | `shared/docs/docs/deployment.mdx` |
| `docs/docs/docs.json` | `shared/docs/docs/docs.json` |
| `docs/docs/flows/` | left: the flows engine, which left; Vexa sends its events to an engine of your own (`flows.v1`) |
| `docs/docs/governance/README.md` | `shared/docs/docs/governance/README.md` |
| `docs/docs/governance/arch-compliance.mdx` | `shared/docs/docs/governance/arch-compliance.mdx` |
| `docs/docs/governance/architecture.mdx` | `shared/docs/docs/governance/architecture.mdx` |
| `docs/docs/governance/contributor-rights.mdx` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `docs/docs/governance/delivery.mdx` | `shared/docs/docs/governance/delivery.mdx` |
| `docs/docs/governance/index.mdx` | `shared/docs/docs/governance/index.mdx` |
| `docs/docs/how-to/README.md` | `shared/docs/docs/how-to/README.md` |
| `docs/docs/how-to/calendar-sync.mdx` | `shared/docs/docs/how-to/calendar-sync.mdx` |
| `docs/docs/how-to/chat-workspace.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/how-to/custom-stt.mdx` | `shared/docs/docs/how-to/custom-stt.mdx` |
| `docs/docs/how-to/daily-brief.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/how-to/email-triage.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/how-to/live-copilot.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/how-to/overview.mdx` | `shared/docs/docs/how-to/overview.mdx` |
| `docs/docs/how-to/plan-a-meeting.mdx` | `shared/docs/docs/how-to/plan-a-meeting.mdx` |
| `docs/docs/how-to/post-meeting-report.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/how-to/recordings.mdx` | `shared/docs/docs/how-to/recordings.mdx` |
| `docs/docs/how-to/send-a-bot.mdx` | `shared/docs/docs/how-to/send-a-bot.mdx` |
| `docs/docs/how-to/stream-transcript.mdx` | `shared/docs/docs/how-to/stream-transcript.mdx` |
| `docs/docs/how-to/workspace-files.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/index.mdx` | `shared/docs/docs/index.mdx` |
| `docs/docs/interactive-bots.mdx` | `shared/docs/docs/interactive-bots.mdx` |
| `docs/docs/llms.txt` | `shared/docs/docs/llms.txt` |
| `docs/docs/logo/` | `shared/docs/docs/logo/` |
| `docs/docs/model-credentials-licensing.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/n8n.mdx` | `shared/docs/docs/n8n.mdx` |
| `docs/docs/obsidian.mdx` | `shared/docs/docs/obsidian.mdx` |
| `docs/docs/quickstart.mdx` | `shared/docs/docs/quickstart.mdx` |
| `docs/docs/roadmap/README.md` | `shared/docs/docs/roadmap/README.md` |
| `docs/docs/roadmap/approach.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/roadmap/stages.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/roadmap/status.mdx` | `shared/docs/docs/roadmap/status.mdx` |
| `docs/docs/roadmap/swarm.mdx` | left: a page about the agent, the terminal or the signals, which left |
| `docs/docs/sdks.mdx` | `shared/docs/docs/sdks.mdx` |
| `docs/docs/security-compliance.mdx` | `shared/docs/docs/security-compliance.mdx` |
| `docs/docs/support.mdx` | `shared/docs/docs/support.mdx` |
| `docs/docs/troubleshooting.mdx` | `shared/docs/docs/troubleshooting.mdx` |
| `docs/docs/troubleshooting/` | `shared/docs/docs/troubleshooting/` |
| `docs/docs/vexa-mcp.mdx` | `shared/docs/docs/vexa-mcp.mdx` |
| `docs/docs/webhooks.mdx` | `shared/docs/docs/webhooks.mdx` |
| `docs/test-scenarios/README.md` | left: notes of a past test campaign; each check they listed is described beside its own test |
| `docs/test-scenarios/meeting-seams.md` | left: notes of a past test campaign; each check they listed is described beside its own test |
| `docs/test-scenarios/terminal-seams.md` | left: a page about the agent, the terminal or the signals, which left |
| `docs/views/README.md` | `shared/docs/views/README.md` |
| `docs/views/architecture.dsl` | `shared/docs/views/architecture.dsl` |
| `docs/views/containers.mmd` | `shared/docs/views/containers.mmd` |
| `docs/views/deployment.mmd` | `shared/docs/views/deployment.mmd` |
| `docs/views/egress.mmd` | `shared/docs/views/egress.mmd` |
| `docs/views/flow-dispatch-flow.mmd` | left: a drawing of the agent's dispatch |
| `docs/views/flow-live-transcript-flow.mmd` | `shared/docs/views/flow-live-transcript-flow.mmd` |
| `docs/views/ownership.mmd` | `shared/docs/views/ownership.mmd` |
| `image-licenses.json` | `shared/docs/licenses/image-licenses.json` |
| `integrations/` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `license-exceptions.json` | `shared/docs/licenses/license-exceptions.json` |
| `licenses/README.md` | `shared/docs/licenses/README.md` |
| `licenses/onnx-community-pyannote-segmentation-3.0.LICENSE.txt` | `shared/docs/licenses/onnx-community-pyannote-segmentation-3.0.LICENSE.txt` |
| `licenses/valkey-8.1.9.COPYING.txt` | `shared/docs/licenses/valkey-8.1.13.COPYING.txt` |
| `packages/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `packages/transcript-rendering/.gateignore` | left: a file nothing read |
| `packages/transcript-rendering/.gitignore` | `meetings/clients/transcript-rendering/.gitignore` |
| `packages/transcript-rendering/README.md` | `meetings/clients/transcript-rendering/README.md` |
| `packages/transcript-rendering/dist/` | `meetings/clients/transcript-rendering/dist/` |
| `packages/transcript-rendering/package-lock.json` | `meetings/clients/transcript-rendering/package-lock.json` |
| `packages/transcript-rendering/package.json` | `meetings/clients/transcript-rendering/package.json` |
| `packages/transcript-rendering/scripts/check-isolation.js` | `meetings/clients/transcript-rendering/scripts/check-isolation.js` |
| `packages/transcript-rendering/src/dedup.test.ts` | `meetings/clients/transcript-rendering/src/dedup.test.ts` |
| `packages/transcript-rendering/src/dedup.ts` | `meetings/clients/transcript-rendering/src/dedup.ts` |
| `packages/transcript-rendering/src/grouping.test.ts` | `meetings/clients/transcript-rendering/src/grouping.test.ts` |
| `packages/transcript-rendering/src/grouping.ts` | `meetings/clients/transcript-rendering/src/grouping.ts` |
| `packages/transcript-rendering/src/index.ts` | `meetings/clients/transcript-rendering/src/index.ts` |
| `packages/transcript-rendering/src/manager.test.ts` | `meetings/clients/transcript-rendering/src/manager.test.ts` |
| `packages/transcript-rendering/src/manager.ts` | `meetings/clients/transcript-rendering/src/manager.ts` |
| `packages/transcript-rendering/src/panel20.test.ts` | left: a file nothing read |
| `packages/transcript-rendering/src/state.test.ts` | `meetings/clients/transcript-rendering/src/state.test.ts` |
| `packages/transcript-rendering/src/state.ts` | `meetings/clients/transcript-rendering/src/state.ts` |
| `packages/transcript-rendering/src/timestamps.test.ts` | `meetings/clients/transcript-rendering/src/timestamps.test.ts` |
| `packages/transcript-rendering/src/timestamps.ts` | `meetings/clients/transcript-rendering/src/timestamps.ts` |
| `packages/transcript-rendering/src/types.ts` | `meetings/clients/transcript-rendering/src/types.ts` |
| `packages/transcript-rendering/tsconfig.json` | `meetings/clients/transcript-rendering/tsconfig.json` |
| `packages/transcript-rendering/tsup.config.ts` | `meetings/clients/transcript-rendering/tsup.config.ts` |
| `receipt/` | left: the adoption panel for Grafana, which read tables of products that left |
| `release/README.md` | `shared/checks/release/README.md` |
| `release/candidate-image-map.mjs` | `shared/checks/release/candidate-image-map.mjs` |
| `release/candidate-image-map.test.mjs` | `shared/checks/release/tests/candidate-image-map.test.mjs` |
| `release/dockerhub-tag-audit.mjs` | `shared/checks/release/dockerhub-tag-audit.mjs` |
| `release/dockerhub-tag-audit.test.mjs` | `shared/checks/release/tests/dockerhub-tag-audit.test.mjs` |
| `release/release-validate-gating.test.mjs` | `shared/checks/release/tests/release-candidate-gating.test.mjs` |
| `releases/.gateignore` | `shared/docs/releases/.gateignore` |
| `releases/README.md` | `shared/docs/releases/README.md` |
| `releases/v0.12.10/witness.json` | `shared/docs/releases/v0.12.10/witness.json` |
| `releases/v0.12.12/witness.json` | `shared/docs/releases/v0.12.12/witness.json` |
| `releases/v0.12.15/witness.json` | `shared/docs/releases/v0.12.15/witness.json` |
| `releases/v0.12.16/witness.json` | `shared/docs/releases/v0.12.16/witness.json` |
| `releases/v0.12.18/BUILDS.md` | left: notes of one past release |
| `releases/v0.12.18/COMPOUND-DELIVERY-PACKET.md` | left: notes of one past release |
| `releases/v0.12.18/DEV-PLAN.md` | left: notes of one past release |
| `releases/v0.12.18/RELEASE-NOTES.md` | `shared/docs/releases/v0.12.18/RELEASE-NOTES.md` |
| `releases/v0.12.18/STAGE-WITNESS.md` | left: notes of one past release |
| `releases/v0.12.18/WITNESS.md` | left: notes of one past release |
| `releases/v0.12.18/candidate-images.json` | `shared/docs/releases/v0.12.18/candidate-images.json` |
| `releases/v0.12.18/witness.json` | `shared/docs/releases/v0.12.18/witness.json` |
| `releases/v0.12.22/` | `shared/docs/releases/v0.12.22/` |
| `releases/v0.12.23/` | `shared/docs/releases/v0.12.23/` |
| `releases/v0.12.25/candidate-images.json` | `shared/docs/releases/v0.12.25/candidate-images.json` |
| `releases/v0.12.26/candidate-images.json` | `shared/docs/releases/v0.12.26/candidate-images.json` |
| `releases/v0.12.27/RELEASE-NOTES.draft.md` | `shared/docs/releases/v0.12.27/RELEASE-NOTES.md` |
| `releases/v0.12.4/witness.json` | `shared/docs/releases/v0.12.4/witness.json` |
| `releases/v0.12.9/witness.json` | `shared/docs/releases/v0.12.9/witness.json` |
| `releases/v0.13.0/RELEASE-NOTES.draft.md` | `shared/docs/releases/v0.13.0/RELEASE-NOTES.md` |
| `releases/v0.13.0/candidate-images.json` | `shared/docs/releases/v0.13.0/candidate-images.json` |
| `releases/v0.13.1/RELEASE-NOTES.draft.md` | `shared/docs/releases/v0.13.1/RELEASE-NOTES.md` |
| `releases/v0.13.1/candidate-images.json` | `shared/docs/releases/v0.13.1/candidate-images.json` |
| `schema.seal.json` | `meetings/shared/checks/seals/schema.json` |
| `scripts/README.md` | `shared/checks/README.md` |
| `scripts/arch-dsl.mjs` | `shared/checks/tree/arch-dsl.mjs` |
| `scripts/arch-report.mjs` | `shared/checks/tree/arch-report.mjs` |
| `scripts/arch-viz.mjs` | `shared/checks/tree/arch-viz.mjs` |
| `scripts/changelog-collect.mjs` | `shared/checks/release/changelog-collect.mjs` |
| `scripts/check-domain-doors.mjs` | `shared/checks/tree/domain-doors.mjs` |
| `scripts/check-domain-doors.test.mjs` | `shared/checks/tree/tests/domain-doors.test.mjs` |
| `scripts/check-isolation-py.mjs` | `shared/checks/tree/isolation-py.mjs` |
| `scripts/check-isolation.test.mjs` | left: checks of an earlier way of working |
| `scripts/check-parity.mjs` | `shared/checks/tree/parity.mjs` |
| `scripts/check-parity.test.mjs` | `shared/checks/tree/tests/parity.test.mjs` |
| `scripts/contribution-rights-gate.mjs` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `scripts/contribution-rights-gate.test.mjs` | left: the rights questionnaire; the sign-off of each commit stays (`.github/dco.yml`) |
| `scripts/docs-current-gate.mjs` | left: checks of an earlier way of working |
| `scripts/domain-doors.allow.json` | `shared/checks/settings/domain-doors.allow.json` |
| `scripts/gate-error-text.test.mjs` | `shared/checks/tests/gate-error-text.test.mjs` |
| `scripts/gates.mjs` | `shared/checks/gates.mjs` |
| `scripts/gates.test.mjs` | `shared/checks/tests/gates.test.mjs` |
| `scripts/merge-card-gate.mjs` | left: checks of an earlier way of working |
| `scripts/merge-card-gate.test.mjs` | left: checks of an earlier way of working |
| `scripts/parity.json` | `shared/checks/parity.json` |
| `scripts/pre-push-hook.test.mjs` | `shared/checks/hooks/tests/pre-push-hook.test.mjs` |
| `scripts/probe/` | `shared/checks/probe/` |
| `scripts/publish-edge.test.mjs` | `shared/checks/tests/publish-edge.test.mjs` |
| `scripts/registry-candidate-validate.mjs` | `shared/checks/release/registry-candidate-validate.mjs` |
| `scripts/registry-candidate-validate.test.mjs` | `shared/checks/release/tests/registry-candidate-validate.test.mjs` |
| `scripts/registry-manifest-alias.mjs` | `shared/checks/release/registry-manifest-alias.mjs` |
| `scripts/release-value-gate.mjs` | left: checks of an earlier way of working |
| `scripts/release-witness-gate.mjs` | `shared/checks/release/release-witness-gate.mjs` |
| `scripts/release-witness-gate.test.mjs` | `shared/checks/release/tests/release-witness-gate.test.mjs` |
| `scripts/release-witness-script.mjs` | `shared/checks/release/release-witness-script.mjs` |
| `scripts/release-witness-template.mjs` | `shared/checks/release/release-witness-template.mjs` |
| `scripts/sbom.mjs` | `shared/checks/release/sbom.mjs` |
| `scripts/sbom.test.mjs` | `shared/checks/release/tests/sbom.test.mjs` |
| `scripts/schema_digest.py` | `shared/checks/tree/schema_digest.py` |
| `scripts/sync-carve.sh` | left: a script that published a part of the tree elsewhere; nothing called it |
| `sdks/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
| `security-insights.yml` | `.github/security-insights.yml` |
| `security/` | `shared/docs/security/` |
| `tools/README.md` | left: a page of a folder that is gone; the README of the folder above it says what is there now |
