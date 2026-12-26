"""A setting the Configuration page lists reaches its service from `.env` (offline: no stack, no docker)."""
from __future__ import annotations

import json
import re

from compose_file import ROOT, _service

PAGE = ROOT / "shared" / "docs" / "docs" / "configuration.mdx"
DECLARED = {
    "meeting-api": "meetings/meeting-api/vexa_meeting_api/machinery/infra/config.v1.json",
    "admin-api": "meetings/identity/vexa_identity/config.v1.json",
    "gateway": "meetings/gateway/vexa_gateway/config.v1.json",
}


def _documented() -> set[str]:
    """The names in the first cell of the page's table rows."""
    cells = re.findall(r"^\|([^|]+)\|", PAGE.read_text(), flags=re.M)
    return {name for cell in cells for name in re.findall(r"`([A-Z][A-Z0-9_]+)`", cell)}


def _elsewhere_only(row: dict) -> bool:
    """A setting another way of installing alone sets, such as the file the Helm chart mounts."""
    return bool(row.get("targets")) and "compose" not in row["targets"]


def test_every_documented_setting_of_a_service_is_handed_to_it():
    documented, missing = _documented(), []
    assert {"AUTO_JOIN_LEAD_S", "DB_POOL_SIZE", "GATEWAY_RATE_LIMIT_RPS"} <= documented
    for service, declared in DECLARED.items():
        rows = next(v for v in json.loads((ROOT / declared).read_text()).values() if isinstance(v, list))
        block = _service(service)
        missing += [f"{service}: {row['key']}" for row in rows if row["key"] in documented and not _elsewhere_only(row)
                    and not re.search(rf"^\s+- {row['key']}=", block, flags=re.M)]
    assert not missing, missing
