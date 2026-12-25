"""Start and stop the browser a person signs in through: a meeting-bot workload with no meeting."""
from __future__ import annotations

import json
from typing import Optional

from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.bots.spawn.invocation import bot_profile, conforms_workload_spec
from vexa_meeting_api.bots.spawn.ports import QuotaExceeded, SpawnFailed

#: The one env var that puts the workload in sign-in or verify mode; its value is a JSON object.
BROWSER_SESSION_ENV = "VEXA_BROWSER_SESSION"
#: The workload serves its screen's web client and its stream on this port.
VNC_PORT = 6080


async def start_browser(ports: Ports, workload_id: str, env_payload: dict, *, lifetime_s: int) -> None:
    """Ask the runtime for the workload (runtime.v1). At its limit: 429. Did not start: 502 with the
    workload id as the reference the runtime's own log is found by. Logs `browser_workload_start_failed`.
    A start that did not answer may still come up, so the workload is deleted before the 502."""
    spec = {
        "workloadId": workload_id,
        "profile": bot_profile(signed_in=True),
        "env": {BROWSER_SESSION_ENV: json.dumps(env_payload, separators=(",", ":"))},
        "maxLifetimeSec": int(lifetime_s),
    }
    conforms_workload_spec(spec)
    try:
        result = await ports.runtime.create_workload(spec)
    except QuotaExceeded:
        raise BotAccountRefused(429, "the runtime is at its workload limit — try again shortly") from None
    except Exception as e:  # noqa: BLE001 — SpawnFailed and transport faults alike
        failed = e
    else:
        if (result or {}).get("state") not in ("stopped", "destroyed"):
            return
        failed = SpawnFailed()
    # The person gets the reference; the runtime's own log has the details under it.
    log_event("browser_workload_start_failed", audience="system", level="error", span="bot_accounts",
              fields={"workload_id": workload_id, **runtime_fault.for_log(failed)})
    await stop_browser(ports, workload_id, why="start_failed")
    missing = getattr(failed, "kind", None) == runtime_fault.IMAGE_MISSING
    raise BotAccountRefused(502, "the browser workload did not start"
                            + (": its image is not available to the runtime" if missing else "")
                            + f" (reference {workload_id})") from None


async def stop_browser(ports: Ports, workload_id: Optional[str], *, why: str) -> None:
    """Delete the workload. A failure is logged (`browser_session_stop_failed`) and not raised: the
    workload's own maximum lifetime ends it."""
    if not workload_id:
        return
    try:
        await ports.runtime.delete_workload(workload_id)
    except Exception as e:  # noqa: BLE001 — the runtime's maxLifetimeSec is the backstop
        log_event("browser_session_stop_failed", audience="system", level="warning",
                  span="bot_accounts", fields={"workload_id": workload_id, "why": why,
                                               "error": type(e).__name__})
