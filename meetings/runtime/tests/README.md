# tests — the Runtime

| Files | What they cover |
|---|---|
| `test_lifecycle.py`, `test_store.py`, `test_readopt.py`, `test_start_*`, `test_rollout_overlap.py`, `test_exchange_with_an_earlier_release.py` | the `runtime.v1` lifecycle: legal transitions, conforming events, durable state, failed and conflicting starts |
| `test_process_backend.py`, `test_docker_backend.py`, `test_k8s_*`, `test_backend_select.py` | the three backends; Kubernetes runs against the fake in `k8s_fake.py` |
| `test_profiles.py`, `test_profile_*`, `test_signed_in_profile.py`, `test_bot_secret_file.py`, `test_worker_*`, `test_workload_*`, `test_forwarded_env_parity.py`, `test_meet_knock_forward.py` | what each kind of workload is given: image, environment, names, resources |
| `test_pod_scheduling.py`, `test_bot_placement.py`, `test_test_room_placement.py`, `test_avoid_nodes.py` | where a Pod is placed |
| `test_isolation*.py`, `test_userns.py`, `test_seccomp_flat.py`, `test_mounts.py`, `test_caller_auth.py` | identity of child processes, a bot's seccomp profile, mounts and who may call the runtime |
| `test_enforcement.py`, `test_scheduler.py`, `test_schedule_*`, `test_callback_retry.py` | limits, scheduled jobs and event delivery |
| `test_production_loops.py` | the running service: undelivered events are sent again and limits are kept |
| `test_api.py`, `test_health.py`, `test_metrics.py`, `test_config_contract.py`, `test_browser_session_address.py`, `test_redis_client_hardening.py`, `test_pg_password_rotate.py` | the HTTP surface, configuration and operations |

`_caller.py` and `_profiles.py` are shared helpers.

`remove-stack-bots.test.sh` runs `remove-stack-bots.sh` against a real Docker host, with two stacks made of plain
containers and networks: only the named stack's bots go. `bash meetings/runtime/tests/remove-stack-bots.test.sh`

```bash
cd meetings/runtime && uv run pytest -q
```
