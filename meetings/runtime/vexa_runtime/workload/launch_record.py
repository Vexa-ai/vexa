"""What a restarted runtime must know of a workload that is still running, kept on the workload itself: a
container label, a Pod annotation. It holds no env, and no address that could carry a credential."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Mapping, Optional
from urllib.parse import urlsplit

from vexa_runtime.spec.shapes import WorkloadSpec

logger = logging.getLogger("vexa_runtime.launch_record")

LAUNCH_ANNOTATION = "runtime.launch"

_SPEC_FIELDS = {"profile", "callbackUrl", "idleTimeoutSec", "maxLifetimeSec"}


def launch_annotation(spec: WorkloadSpec, started_at: str) -> dict[str, str]:
    """The annotation to start the workload with."""
    kept = spec.model_dump(include=_SPEC_FIELDS, exclude_none=True)
    if not _is_plain(kept.get("callbackUrl", "")):
        logger.warning("workload %s: its callbackUrl carries more than an address and is not kept on the "
                       "workload; after a restart of the runtime its events are not sent", spec.workloadId)
        del kept["callbackUrl"]
    return {LAUNCH_ANNOTATION: json.dumps({"spec": kept, "startedAt": started_at})}


def read_launch(workload_id: str, annotations: Optional[Mapping[str, str]]) -> tuple[WorkloadSpec, Optional[str]]:
    """The spec, without its env, and the start of a workload found on the substrate. One that carries no
    record, or none that can be read, is `adopted`: nobody to tell, no limits, no known start."""
    raw = (annotations or {}).get(LAUNCH_ANNOTATION)
    if raw:
        try:
            record = json.loads(raw)
            if datetime.fromisoformat(record["startedAt"]).tzinfo is None:
                raise ValueError("startedAt has no time zone")
            kept = {k: v for k, v in record["spec"].items() if k in _SPEC_FIELDS}
            return WorkloadSpec(workloadId=workload_id, env={}, **kept), record["startedAt"]
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            logger.warning("workload %s: its launch record cannot be read: %s", workload_id, e)
    return WorkloadSpec(workloadId=workload_id, profile="adopted", env={}), None


def _is_plain(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return not (parts.username or parts.password or parts.query or parts.fragment)
    except ValueError:
        return False
