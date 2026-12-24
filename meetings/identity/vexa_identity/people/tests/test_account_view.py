"""An account's stored secrets are never shown, also one that only a later release stores."""
from vexa_identity.people.account_view import UserResponse


def test_the_secret_of_a_later_release_is_hidden_after_going_back():
    account = UserResponse(id=1, email="a@example.com", max_concurrent_bots=1, data={
        "participant_audio": {"url": "wss://sound.example.com/in", "secret": "abcdefgh"}})
    shown = account.model_dump()["data"]["participant_audio"]
    assert shown == {"url": "wss://sound.example.com/in", "secret_set": True, "secret": "********"}
    assert "abcdefgh" not in account.model_dump_json()
