"""flows-api as a compose service, and the assembler wired to it (offline — no stack, no docker).

The live proof is a real boot of the stack: bring up identity + meetings + flows + mcp + gateway with the
agent domain ABSENT, and the MCP assembly at the gateway's `/mcp` must show flows' four tools
beside the 14. These assertions pin the WIRING that proof depends on, so it cannot rot between runs
of an expensive test — and so a reviewer can see, without a stack, that the interim was actually
replaced.

THE INTERIM THIS REPLACES: the flows lanes run on the host out of `~/.storm/flows-up.sh` on
loopback :18200/:18201, and the compose-network `mcp` service was pointed at the docker BRIDGE
ADDRESS of that host lane so it could fetch `/.well-known/mcp-tools.json`. A host-specific IP,
written into a deployment, for a service the deployment does not run.
"""
from __future__ import annotations

import json
import pytest
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
COMPOSE = ROOT / "meetings" / "shared" / "deploy" / "compose" / "docker-compose.yml"


def _service(name: str) -> str:
    """One service block, as text — the same line-wise read `gate:config-contract` uses."""
    lines = COMPOSE.read_text().split("\n")
    start = next(i for i, l in enumerate(lines) if l.rstrip() == f"  {name}:")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i][:3].strip() and not lines[i].startswith("   ") and lines[i].strip():
            end = i
            break
    return "\n".join(lines[start:end])


def test_the_stack_defines_a_flows_api_service():
    block = _service("flows-api")
    assert "context: ../../../.." in block, "flows' image builds from the repo root (it COPYs behavior/)"
    assert "core/flows/Dockerfile" in block
    assert "flows_integrations.flows_api" in block, "the api entrypoint is a command override"


def test_flows_api_listens_on_the_network_not_its_own_loopback():
    """The single reason the bridge-address hack existed. Said out loud in the service's own
    environment rather than flipped as a default, so the exposure is visible where the port is."""
    block = _service("flows-api")
    assert "VEXA_FLOWS_API_HOST=0.0.0.0" in block
    assert re.search(r"VEXA_FLOWS_API_PORT=\$\{VEXA_FLOWS_API_PORT:-8200\}", block), block


def test_flows_api_has_a_healthcheck_and_depends_on_identity_and_the_door_only():
    """`depends_on` names what flows-api cannot start without: its database, the identity it
    authenticates against, and the gateway whose service door is its only way to every other domain.
    NOT meeting-api — flows reaches those at step time and the whole point of
    the assembly is that a deployment may choose not to run them at all. A depends_on there would
    make an optional domain a boot requirement."""
    block = _service("flows-api")
    assert "healthcheck:" in block and "/health" in block

    deps = _depends_on(block)
    assert {"postgres", "admin-api", "gateway"} <= set(deps), deps
    for optional in ("meeting-api", "mcp"):
        assert optional not in deps, f"{optional} is not something flows-api needs to BOOT"


def _depends_on(block: str) -> dict:
    """`depends_on` of one service block: {service: condition}."""
    lines = block.split("\n")
    start = lines.index("    depends_on:") + 1
    out, name = {}, None
    for line in lines[start:]:
        if line.strip() and not line.startswith("      "):
            break
        m = re.match(r"^      ([a-z][a-z0-9-]*):\s*$", line)
        if m:
            name = m.group(1)
            out[name] = None
            continue
        c = re.match(r"^        condition:\s*(\S+)", line)
        if c and name:
            out[name] = c.group(1)
    return out


@pytest.mark.parametrize("lane", ["flows-api", "flows-worker", "flows-mailbox"])
def test_every_flows_lane_starts_after_the_door_answers(lane):
    """THE FIRST-BOOT RACE. Every flows lane reaches identity, meetings, the agent domain and the
    CRM through the gateway's service door (port 8002), and the worker reads `_global/POLICIES.md`
    through it before its first step. Started before the gateway, that read failed and the worker
    ran under the closed rules. Each lane waits for the gateway's healthcheck."""
    deps = _depends_on(_service(lane))
    assert deps.get("gateway") == "service_healthy", (lane, deps)


def test_the_gateway_waits_for_no_flows_lane():
    """No cycle: the gateway forwards `/to-flows/*` to flows-api at request time and names it in its
    environment only, never in `depends_on` (compose refuses a dependency cycle)."""
    gw = _service("gateway")
    assert "healthcheck:" in gw, "service_healthy needs the gateway's healthcheck"
    deps = _depends_on(gw)
    assert not [d for d in deps if d.startswith("flows-")], deps


def test_the_doors_are_service_names():
    """#1453 made the doors required-explicit: unnamed is a loud refusal at the moment of use.
    On the compose network they are the gateway's service door by service name — never a host IP,
    never a bridge address."""
    block = _service("flows-api")
    assert "VEXA_FLOWS_ADMIN_API_URL=http://gateway:8002/identity" in block
    assert "VEXA_FLOWS_GATEWAY_URL=http://gateway:8002/meetings" in block

    # The ENVIRONMENT only. A published port is `127.0.0.1:<port>` by design (loopback on the host,
    # not the box's public interfaces) and the healthcheck's `localhost` is the container's own —
    # both correct. What must never appear is a host address as a DOOR.
    env = block.split("environment:")[1].split("healthcheck:")[0]
    for banned in ("172.17.", "172.18.", "host.docker.internal", "127.0.0.1", "localhost"):
        assert banned not in env, f"a host-specific address survives as a door: {banned}"


def test_the_assembler_is_pointed_at_the_service():
    """THE POINT OF THE BRANCH. `mcp` asked for flows' manifest at whatever `VEXA_FLOWS_API_URL`
    said, which is how a bridge address ended up being the answer. It now defaults to the service."""
    block = _service("mcp")
    assert re.search(r"FLOWS_API_URL=\$\{VEXA_FLOWS_API_URL:-http://flows-api:8200\}", block), \
        "mcp still has no default route to the flows service"


def test_the_mailbox_is_a_lane_of_its_own_and_off_by_default():
    """Mail is an OPTIONAL INTAKE, and a profile is how compose says so.

    The no-agents MCP product boots identity + meetings + flows + mcp + gateway and never touches a
    mailbox. A lane that needs a real IMAP credential must therefore not be in the default
    `docker compose up`: it would restart-loop on a stock stack and read as a broken deployment,
    which is the same defect as a capability shipped dark, pointing the other way."""
    block = _service("flows-mailbox")
    assert 'profiles: ["mailbox"]' in block, "the mail lane must not start on a stock stack"
    assert "flows_integrations.mailbox" in block, "the mailbox entrypoint is a command override"
    assert "core/flows/Dockerfile" in block, "same image as flows-api — one image, three entrypoints"


def test_every_flows_lane_carries_the_same_configuration():
    """ONE DECLARATION, THREE LANES. `config.v1` is declared for the flows DOMAIN, and
    `gate:config-contract` reads the flows-api block; a key that held in one lane and not another
    would pass that gate and still be wrong. Same keys, every lane: flows-api, flows-mailbox and
    flows-worker run one image under one configuration and differ by `command` alone."""
    def keys(name):
        lines = _service(name).split("\n")
        start = lines.index("    environment:") + 1
        out = set()
        for line in lines[start:]:
            if line.strip() and not line.startswith("      "):
                break
            m = re.match(r"\s*-\s*([A-Z][A-Z0-9_]*)=", line)
            if m:
                out.add(m.group(1))
        return out

    api, mailbox, worker = keys("flows-api"), keys("flows-mailbox"), keys("flows-worker")
    for lane, got in (("flows-mailbox", mailbox), ("flows-worker", worker)):
        assert api == got, {"only flows-api": sorted(api - got), f"only {lane}": sorted(got - api)}
    assert "VEXA_FLOWS_MAIL_DOMAINS" in mailbox, "the intake allow-list must reach the intake"


def test_the_link_port_is_declared_and_may_be_empty():
    """flows owns a link port, the terminal is one adapter, and the no-agents
    product has none. Empty is a deployment with no terminal — not a deployment that cannot boot,
    which is what a required-explicit door made it."""
    for lane in ("flows-api", "flows-mailbox"):
        assert "VEXA_UI_URL=${VEXA_UI_URL:-}" in _service(lane), lane


def test_the_host_port_is_overridable_and_bound_to_loopback():
    """Published for debugging like every other service here, on 127.0.0.1 so it is not on the
    box's public interfaces, and overridable so two stacks can share a host."""
    block = _service("flows-api")
    assert re.search(r'"127\.0\.0\.1:\$\{FLOWS_API_HOST_PORT:-\d+\}:8200"', block), block
