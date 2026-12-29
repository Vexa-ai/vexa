"""The gateway's meeting-link parser reads a Teams link on teams.cloud.microsoft (the new Teams web
app) like one on teams.microsoft.com, and refuses a look-alike host. It is how a body's
``meeting_url`` names the meeting a call addresses (``service_door/tickets.py``)."""
from vexa_gateway.service_door import meeting_link
from vexa_gateway.service_door.meeting_link import find_meeting_link, parse_meeting_url

THREAD = "19:meeting_NzAbCdEf@thread.v2"


def test_classic_deep_link_on_new_host():
    url = f"https://teams.cloud.microsoft/l/meetup-join/{THREAD}/0?context=%7b%7d"
    assert parse_meeting_url(url) == ("teams", THREAD)


def test_short_link_with_passcode_on_new_host():
    assert parse_meeting_url("https://teams.cloud.microsoft/meet/2345678901234?p=abc") == ("teams", "2345678901234")


def test_look_alike_host_is_refused():
    assert parse_meeting_url("https://teams.cloud.microsoft.evil.example/meet/2345678901234?p=abc") is None
    assert parse_meeting_url(f"https://teams.cloud.microsoft.evil.example/l/meetup-join/{THREAD}") is None
    assert parse_meeting_url("https://evilteams.cloud.microsoft/meet/2345678901234?p=abc") is None
    assert find_meeting_link("see https://teams.cloud.microsoft.evil.example/meet/2345678901234?p=abc") is None


def test_every_listed_host_reads_as_teams():
    for host in meeting_link.TEAMS_HOST_SUFFIXES:
        assert parse_meeting_url(f"https://{host}/meet/2345678901234?p=abc") == ("teams", "2345678901234")
