"""What a bot that is already running holds was made from one key value, and stays valid.

The three values below were made by the release before each key had a name of its own, with the one value
the deployment used. A deployment that gives a key that same value gets the same bytes, so a bot started
before an upgrade keeps working after it, and one started after it keeps working when the upgrade is
taken back.
"""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.workload_redis import password_for
from vexa_meeting_api.doors.inbound import meeting_token, replay_guard

VALUE = "today-value-of-the-key-0123456789abcdef"


def test_the_signature_of_a_bots_token():
    assert meeting_token.sign(b"e30.e30", VALUE).hex() == (
        "cd9202a895687dc686d9b752f8cf89b599fd64fb872cbf943cec28663e6858bf")


def test_a_bots_redis_password():
    assert password_for(VALUE, "s-1") == "140a27c33b7ff80c1d20b671a43e7c0a4925bb7d527a975c8d694c9519915c9d"


def test_the_signature_of_a_runtime_callback():
    event = {"workload_id": "w-1", "event": "exited"}
    url = "http://meeting-api:8080/runtime/callback"
    assert replay_guard.sign(VALUE, event, url, 1700000000) == (
        "t=1700000000,v2=2b1578c7c793b1fa96dc0c483507426cbf4948070a8e0993c73009892c905dbf")
