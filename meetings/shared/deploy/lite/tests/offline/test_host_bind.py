"""`make up HOST_BIND=…` publishes Lite's ports on one host address; without it, on every interface (#1875).
The local STT server has no login: its port is on this machine only unless HOST_STT_BIND says otherwise."""
import re
import subprocess
from pathlib import Path

import pytest

LITE = Path(__file__).resolve().parents[2]


def _published(*args):
    """The -p values `up` would hand docker. Dry run: nothing is started."""
    out = subprocess.run(["make", "-n", "-C", str(LITE), "up", *args], capture_output=True, text=True, check=True).stdout
    return set(re.findall(r"\s-p (\S+:(?:8056|3001|8000))\b", out))


@pytest.mark.parametrize("args", [(), ("HOST_BIND=",)])
def test_unset_is_every_interface_as_before(args):
    assert _published(*args) == {"8056:8056", "3001:3001", "127.0.0.1:8083:8000"}


def test_an_address_holds_every_port():
    ports = _published("HOST_BIND=127.0.0.1", "HOST_DASHBOARD_PORT=3999", "LOCAL_STT=1")
    assert {"127.0.0.1:8056:8056", "127.0.0.1:3999:3001"} <= ports
    assert all(p.startswith("127.0.0.1:") for p in ports) and len(ports) == 3


@pytest.mark.parametrize("args,port", [(("HOST_BIND=192.0.2.7",), "127.0.0.1:8083:8000"),
                                       (("HOST_STT_BIND=0.0.0.0",), "0.0.0.0:8083:8000")])
def test_the_stt_port_opens_only_by_its_own_setting(args, port):
    assert [p for p in _published(*args) if p.endswith(":8000")] == [port]


@pytest.mark.parametrize("line,args,address", [
    ("", (), "http://localhost:3001"),
    ("", ("HOST_DASHBOARD_PORT=3999",), "http://localhost:3999"),
    ("DASHBOARD_PUBLIC_URL=https://vexa.example.com\n", (), "https://vexa.example.com"),
    ("", ("DASHBOARD_PUBLIC_URL=https://vexa.example.com",), "https://vexa.example.com")])
def test_the_dashboards_address_is_the_one_you_set(tmp_path, line, args, address):
    env_file = tmp_path / ".env"
    env_file.write_text(line)
    dry = subprocess.run(["make", "-n", "-C", str(LITE), "up", f"ENV_FILE={env_file}", *args],
                         capture_output=True, text=True, check=True).stdout
    assert re.findall(r'-e DASHBOARD_PUBLIC_URL="([^"]*)"', dry) == [address]


def test_the_stt_server_serves_no_web_page():
    dry = subprocess.run(["make", "-n", "-C", str(LITE), "up", "LOCAL_STT=1"], capture_output=True, text=True, check=True).stdout
    assert "-e ENABLE_UI=false" in dry


def _stt(*args):
    dry = subprocess.run(["make", "-n", "-C", str(LITE), "up", "LOCAL_STT=1", *args], capture_output=True, text=True, check=True).stdout
    return re.search(r'STT_IMAGE="([^"]*)"', dry).group(1), re.search(r'- < "([^"]+)"', dry).group(1)


def test_the_stt_image_is_made_from_the_repositorys_file_unless_one_is_named():
    named, made_from = _stt()
    assert named == "" and Path(made_from) == LITE / "Dockerfile.stt" and Path(made_from).is_file()
    assert _stt("WHISPER_IMAGE=example/stt:1")[0] == "example/stt:1"


def _retired(env_file, *args):
    return subprocess.run(["make", "--no-print-directory", "-C", str(LITE), "retired-settings", f"ENV_FILE={env_file}", *args],
                          capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("line,args", [("HOST_TERMINAL_PORT=3999\n", ()), ("", ("HOST_TERMINAL_PORT=3999",)),
                                       ("HOST_TERMINAL_PORT=3999\n", ("HOST_TERMINAL_PORT=3999",))])
def test_the_terminals_port_is_named_once_with_the_setting_to_use(tmp_path, line, args):
    env_file = tmp_path / ".env"
    env_file.write_text(line)
    out = _retired(env_file, *args)
    assert out.count("WARNING") == 1 and "HOST_TERMINAL_PORT is set" in out and "HOST_DASHBOARD_PORT" in out


@pytest.mark.parametrize("line", ["", "HOST_TERMINAL_PORT=\n", "# HOST_TERMINAL_PORT=3999\n", "HOST_DASHBOARD_PORT=3999\n"])
def test_nothing_is_said_when_the_terminals_port_is_not_set(tmp_path, line):
    (tmp_path / ".env").write_text(line)
    assert _retired(tmp_path / ".env") == ""


def test_the_terminals_port_is_not_taken_for_the_dashboards():
    assert "3001:3001" in _published("HOST_TERMINAL_PORT=3999")
    dry = subprocess.run(["make", "-n", "-C", str(LITE), "up"], capture_output=True, text=True, check=True).stdout
    assert dry.count("HOST_TERMINAL_PORT is set") == 1
