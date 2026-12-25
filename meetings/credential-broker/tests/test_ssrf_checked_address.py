"""The broker's copy of the outbound URL guard answers with the address it checked."""
import pytest

from credential_broker import ssrf


@pytest.mark.parametrize("resolve", [True, False])
def test_the_answer_is_the_address_that_was_checked(resolve):
    pinned = ssrf.validate_url("  https://hooks.example.com/x \n", lambda host: ["93.184.216.34"], resolve=resolve)
    assert pinned.url == str(pinned) == "https://hooks.example.com/x"
