"""The settings the start checks: each mistake is named, and an empty value is one that is not set."""
import pytest

from vexa_mcp.declared_settings import ConfigError, integer, preflight


@pytest.mark.parametrize("name, value", [
    ("PORT", "80a"), ("PORT", "0"), ("PORT", "70000"), ("GATEWAY_URL", "gateway:8000"), ("MEETING_API_URL", "meeting-api"),
    ("VEXA_TICKET_SINK_URL", "tickets"),
])
def test_a_value_that_cannot_be_used_stops_the_start_and_names_its_setting(name, value):
    with pytest.raises(ConfigError, match=f"{name} must be"):
        preflight({name: value})


def test_what_the_deployments_set_starts_and_an_empty_value_is_not_set():
    preflight({"PORT": "8010", "GATEWAY_URL": "http://gateway:8000", "ADMIN_API_URL": "http://admin-api:8001",
               "MEETING_API_URL": "", "FLOWS_API_URL": "", "VEXA_TICKET_SINK_URL": ""})
    assert integer("PORT", 8010, {"PORT": ""}) == 8010
