"""The links to an external flows engine (offline — no stack, no docker).

The stack runs no flows engine. The services that can talk to one read its address and keys from one
setting each, and an unset address leaves every link off.
"""
from __future__ import annotations

from subject_ticket_keys_wiring_test import SERVICES, _env


def test_the_stack_runs_no_flows_engine():
    assert not [s for s in SERVICES if s.startswith(("flows", "crm"))]


def test_every_link_is_off_until_an_address_is_set():
    for service, key in (("admin-api", "VEXA_FLOWS_API_URL"), ("meeting-api", "VEXA_FLOWS_API_URL"),
                         ("gateway", "FLOWS_API_URL"), ("mcp", "FLOWS_API_URL")):
        assert _env(SERVICES[service])[key] == "${VEXA_FLOWS_API_URL:-}", service


def test_the_keys_have_no_default():
    for service in ("admin-api", "meeting-api", "mcp"):
        assert _env(SERVICES[service])["VEXA_FLOWS_API_KEY"] == "${VEXA_FLOWS_API_KEY:-}", service
    assert _env(SERVICES["gateway"])["VEXA_FLOWS_SERVICE_KEY"] == "${VEXA_FLOWS_SERVICE_KEY:-}"


def test_the_service_door_is_never_published():
    assert ":8002\"" not in SERVICES["gateway"]
