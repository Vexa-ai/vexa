"""The saved address of the live sound: what is refused as written, and that the secret is shown once."""
import pytest

from vexa_identity.people.account_view import UserResponse
from vexa_identity.person import participant_audio as mod


@pytest.mark.parametrize("url", ["wss://sound.example.com/in", " wss://sound.example.com:8443/a/b ", "WSS://sound.example.com"])
def test_a_public_address_is_saved(url):
    assert mod.checked_address(url).startswith("wss://sound.example.com")


@pytest.mark.parametrize("url", [
    "", "sound.example.com", "ws://sound.example.com", "https://sound.example.com", "wss://", "wss:///path",
    "wss://user:pass@sound.example.com", "wss://key@sound.example.com",
    "wss://sound.example.com/in?key=1", "wss://sound.example.com/in?", "wss://sound.example.com/#a",
    "wss://localhost/in", "wss://127.0.0.1/in", "wss://[::1]/in", "wss://10.0.0.8/in", "wss://192.168.1.4/in",
    "wss://169.254.169.254/latest", "wss://2130706433/in", "wss://0x7f.1/in", "wss://[::ffff:127.0.0.1]/in",
    "wss://redis/in", "wss://sound.example.com:99999/in",
    "wss://sound.example.com/a b", "wss://sound.example.com/a\nb", "wss://sound.example.com/" + "a" * 2048,
])
def test_an_address_refused_as_written(url):
    with pytest.raises(mod.AddressRefused):
        mod.checked_address(url)


def test_each_save_has_its_own_secret():
    first, second = mod.new_setting("wss://a.example.com"), mod.new_setting("wss://a.example.com")
    assert first["secret"] != second["secret"] and len(first["secret"]) >= 32


def test_reads_never_show_the_secret():
    data = {mod.KEY: mod.new_setting("wss://a.example.com")}
    secret = data[mod.KEY]["secret"]
    assert mod.view(data) == {"url": "wss://a.example.com", "secret_set": True, "secret": "********" + secret[-4:]}
    shown = UserResponse(id=1, email="a@example.com", max_concurrent_bots=1, data=data).model_dump()
    assert secret not in str(shown) and shown["data"][mod.KEY]["secret_set"] is True
    assert mod.for_bot_context(data) == data[mod.KEY]


@pytest.mark.parametrize("data", [{}, {mod.KEY: None}, {mod.KEY: {"url": "wss://a.example.com"}}])
def test_nothing_saved_gives_the_bot_nothing(data):
    assert mod.for_bot_context(data) is None and mod.view(data)["secret_set"] is False
