"""`make up HOST_BIND=…` publishes Lite's ports on one host address; without it, on every interface (#1875)."""
import re
import subprocess
from pathlib import Path

import pytest

LITE = Path(__file__).resolve().parents[1]


def _published(*args):
    """The -p values `up` would hand docker. Dry run: nothing is started."""
    out = subprocess.run(["make", "-n", "-C", str(LITE), "up", *args], capture_output=True, text=True, check=True).stdout
    return set(re.findall(r"\s-p (\S+:(?:8056|3001|8100|8000))\b", out))


@pytest.mark.parametrize("args", [(), ("HOST_BIND=",)])
def test_unset_is_every_interface_as_before(args):
    assert _published(*args) == {"8056:8056", "3001:3001", "8100:8100", "8083:8000"}


def test_an_address_holds_every_port():
    ports = _published("HOST_BIND=127.0.0.1", "HOST_DASHBOARD_PORT=3999", "LOCAL_STT=1")
    assert {"127.0.0.1:8056:8056", "127.0.0.1:3999:3001", "127.0.0.1:8100:8100"} <= ports
    assert all(p.startswith("127.0.0.1:") for p in ports) and len(ports) == 4
