"""What the calls door offers: the names the call end-to-end eval imports from it."""
from __future__ import annotations


def test_the_door_offers_the_livekit_config_and_the_participant_token():
    from vexa_meeting_api.meeting import calls
    from vexa_meeting_api.meeting.calls import LiveKitConfig, participant_token

    assert {"LiveKitConfig", "participant_token"} <= set(calls.__all__)
    cfg = LiveKitConfig(url="wss://calls.example.test", api_key="APIkey1", api_secret="s" * 32)
    assert participant_token(cfg, room="call-0123456789ab", identity="person-1").count(".") == 2
