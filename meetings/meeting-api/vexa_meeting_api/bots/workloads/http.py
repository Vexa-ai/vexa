"""RuntimeClient over HTTP (runtime.v1): POST, DELETE and GET /workloads on the runtime."""
from __future__ import annotations

import os
from typing import Optional

from vexa_meeting_api.bots.workloads.errors import QuotaExceeded, SpawnFailed, WorkloadUnknown
from vexa_meeting_api.doors.outbound import runtime_fault

#: How long a create waits for the runtime, per phase of the call. Less than the 30 s the gateway waits for this
#: service, so when the runtime itself is slow the caller is answered with its meeting (``launch_workload``: no
#: answer is not a refusal) and not with a 504 while the bot still comes, as long as the steps before the create
#: took less than the other 10 s. A refusal that comes after this wait reaches the caller through the meeting's
#: status and webhook.
CREATE_TIMEOUT_S = 20.0


class HttpRuntimeClient:
    """``RuntimeClient`` over the runtime.v1 HTTP kernel (``POST /workloads``). 429 → QuotaExceeded;
    non-201 → SpawnFailed (parent ``_spawn_via_runtime_api``)."""

    def __init__(self, client, runtime_api_url: str):
        self._client = client
        self._url = runtime_api_url.rstrip("/")

    async def create_workload(self, spec: dict) -> dict:
        resp = await self._client.post(f"{self._url}/workloads", json=spec, timeout=CREATE_TIMEOUT_S)
        if resp.status_code == 429:
            raise QuotaExceeded("runtime kernel: owner quota exceeded")
        if resp.status_code != 201:
            # The kind lets the 502 the user sees NAME the cause (e.g. an absent bot image, #718 C1 →
            # C2); the runtime's own log has the details.
            raise SpawnFailed(kind=runtime_fault.kind_of(resp.status_code, resp.content),
                              reference=spec["workloadId"], status=resp.status_code,
                              text_length=len(resp.content))
        body = resp.json()
        # Belt-and-suspenders (#718 C2): even a 201 must be a workload that actually STARTED. A kernel
        # that answers 201 with a dead body (state=stopped/destroyed, e.g. start_failed) is dead on
        # arrival — refuse it here too, so the adapter never trusts any kernel version's optimism.
        state = body.get("state")
        if state in ("stopped", "destroyed"):
            raise SpawnFailed(reference=spec["workloadId"], status=resp.status_code,
                              text_length=len(resp.content))
        return body

    async def delete_workload(self, workload_id: str) -> None:
        """Tear down a workload (``DELETE /workloads/{id}``) — teardown must be CONFIRMED.

        A 2xx means the kernel destroyed the workload (with kernel re-adoption that reaches the
        real container even across a runtime restart). A 404 raises ``WorkloadUnknown``: the kernel
        does not know the workload, so termination is UNCONFIRMED — a container may still be live
        (the orphaned-live-bot incident treated exactly this 404 as success). Any other error
        raises ``SpawnFailed``. Callers log loud and retry/backstop; they must never report a stop
        as done on these."""
        resp = await self._client.delete(
            f"{self._url}/workloads/{workload_id}",
            timeout=60.0,  # the kernel's graceful teardown can hold the request for its stop grace
        )
        if resp.status_code == 404:
            raise WorkloadUnknown(workload_id)
        if resp.status_code >= 400:
            raise SpawnFailed(kind=runtime_fault.RUNTIME_ERROR, reference=workload_id,
                              status=resp.status_code, text_length=len(resp.content))

    async def get_workload(self, workload_id: str) -> Optional[dict]:
        """Liveness probe (``GET /workloads/{id}``). 404 → the kernel does not TRACK the workload →
        ``None`` — which is NOT evidence the bot is gone (a recreated runtime forgets live bots);
        the reconcile sweep treats it as 'untracked: fail loud, do not reap'. Any other non-200
        raises (caller treats it as 'unknown, do not reap' — fail safe toward NOT killing a
        possibly-live meeting)."""
        resp = await self._client.get(f"{self._url}/workloads/{workload_id}", timeout=10.0)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise SpawnFailed(kind=runtime_fault.RUNTIME_ERROR, reference=workload_id,
                              status=resp.status_code, text_length=len(resp.content))
        return resp.json()


def runtime_caller_headers(token: Optional[str] = None) -> dict:
    """The runtime caller credential (``RUNTIME_API_TOKEN``) as request headers, for the httpx client
    every runtime.v1 call goes through. The runtime answers 401 to any other caller, so an empty
    token is refused here rather than discovered on the first spawn."""
    token = token if token is not None else os.getenv("RUNTIME_API_TOKEN", "")
    if not token:
        raise RuntimeError("the runtime caller credential (RUNTIME_API_TOKEN) is required")
    return {"Authorization": f"Bearer {token}"}
