"""The broker's outbound URL guard against the shared table of addresses, names and URLs.

`credential_broker/ssrf.py` is a byte-for-byte copy of `outbound-url.v1/ssrf.py` (`shared/checks/parity.json`, fact
`outbound-url-guard`), so these rows hold the contract's own module as well as the copy the broker runs.
"""
import json
from pathlib import Path

import pytest

from credential_broker import ssrf

TABLE = json.loads((Path(__file__).resolve().parents[2] / "shared" / "contracts" / "outbound-url.v1" / "golden"
                    / "outbound-url-vectors.json").read_text())


@pytest.mark.parametrize("row", TABLE["addresses"], ids=lambda r: r["addr"] or "<empty>")
def test_address(row):
    assert ssrf.is_blocked_ip(row["addr"]) is row["blocked"]


@pytest.mark.parametrize("row", TABLE["hostnames"], ids=lambda r: r["host"] or "<empty>")
def test_hostname(row):
    assert ssrf.is_blocked_hostname(row["host"]) is row["blocked"]


@pytest.mark.parametrize("row", TABLE["urls"], ids=lambda r: r["url"])
def test_url(row):
    def resolver(host):
        assert row["resolved"] is not None, f"{row['url']} is a literal address and needs no lookup"
        return list(row["resolved"])

    if row["refused"]:
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_url(row["url"], resolver=resolver)
    else:
        assert ssrf.validate_url(row["url"], resolver=resolver).url == row["url"]
