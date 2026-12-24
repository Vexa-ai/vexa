"""What the runtime image and Lite install, and from where (D-4, D-5 for the runtime and Lite).

The runtime's ASGI server comes from its uv.lock (a ``production`` dependency group), never from an
unlocked ``uv pip install``; uv itself is a release past the advisories fixed in 0.11.15, and Lite
takes it as a release binary checked against a pinned SHA-256 instead of piping a remote script to a
shell. Read from the files that build the images.
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[6]
RUNTIME_DF = (ROOT / "meetings" / "runtime" / "Dockerfile").read_text()
LITE_DF = (ROOT / "meetings" / "shared" / "deploy" / "lite" / "Dockerfile.lite").read_text()
FIXED_UV = (0, 11, 15)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in text.split("."))


def test_the_runtime_image_installs_nothing_outside_its_lock():
    assert "uv pip install" not in RUNTIME_DF
    assert "uv sync --frozen --no-install-project --no-dev --group production" in RUNTIME_DF
    pyproject = (ROOT / "meetings" / "runtime" / "pyproject.toml").read_text()
    assert re.search(r'^production = \["uvicorn\[standard\]==[0-9.]+"\]$', pyproject, flags=re.M)
    lock = (ROOT / "meetings" / "runtime" / "uv.lock").read_text()
    assert 'production = [{ name = "uvicorn", extras = ["standard"]' in lock


def test_lites_runtime_venv_installs_nothing_outside_its_lock():
    block = LITE_DF.split("COPY meetings/runtime/pyproject.toml", 1)[1].split("\n# ", 1)[0]
    assert "uv pip install" not in block
    assert "--group production" in block


def test_uv_is_a_fixed_release_and_no_remote_script_runs():
    (pinned,) = re.findall(r"pip install --no-cache-dir uv==([0-9.]+)", RUNTIME_DF)
    assert _version(pinned) >= FIXED_UV
    (lite_uv,) = re.findall(r"^ARG UV_VERSION=([0-9.]+)$", LITE_DF, flags=re.M)
    assert _version(lite_uv) >= FIXED_UV
    assert not re.search(r"curl[^\n]*\|\s*(env [^|]*)?(ba)?sh\b", LITE_DF)
    assert 'sha256sum -c -' in LITE_DF.split("ARG UV_VERSION", 1)[1].split("uv --version", 1)[0]


def _final_stage(dockerfile: str) -> str:
    return re.split(r"^FROM ", dockerfile, flags=re.M)[-1]


def test_lite_ships_the_aws_cli_that_restores_a_signed_in_bots_session():
    """The bot restores its stored browser session with `aws s3` (remote-browser session/profile.ts), so
    the image that runs the bot carries the CLI, installed by the one script the bot's own image runs."""
    bot_df = (ROOT / "meetings" / "bot" / "Dockerfile").read_text()
    for dockerfile in (bot_df, LITE_DF):
        stage = _final_stage(dockerfile) if dockerfile is LITE_DF else dockerfile
        assert "awscli.amazonaws.com" not in dockerfile
        before, _, _ = stage.partition("sh /mnt/aws-cli/install.sh")
        assert before != stage
        assert "--mount=type=bind,source=meetings/shared/deploy/aws-cli,target=/mnt/aws-cli" in before
        assert all(re.search(rf"\b{tool}\b", before) for tool in ("curl", "unzip", "gpgv"))


def test_lite_carries_the_browser_policy_of_the_bots_own_image():
    line = "\nCOPY meetings/bot/browser-policy.json /etc/chromium/policies/managed/vexa.json\n"
    bot_df = (ROOT / "meetings" / "bot" / "Dockerfile").read_text()
    assert line in _final_stage(bot_df) and line in _final_stage(LITE_DF)


def test_the_aws_cli_runs_only_after_aws_signature_on_it_is_checked():
    script = (ROOT / "meetings" / "shared" / "deploy" / "aws-cli" / "install.sh").read_text()
    code = "\n".join(line for line in script.splitlines() if not line.startswith("#"))
    assert "set -eu" in code
    steps = ['"$url.sig"', "gpgv --keyring", "unzip -q", "/aws/install"]
    assert [code.index(s) for s in steps] == sorted(code.index(s) for s in steps)
    assert not re.search(r"gpgv[^\n]*(\|\||;|&\s*$)", code)


def test_the_key_it_is_checked_against_is_the_one_aws_publishes():
    """The fingerprint AWS prints beside the key: SHA-1 over the version 4 key packet (RFC 4880 12.2)."""
    armor = (ROOT / "meetings" / "shared" / "deploy" / "aws-cli" / "aws-cli-team.asc").read_text().splitlines()
    assert armor[0] == "-----BEGIN PGP PUBLIC KEY BLOCK-----" and armor[-1] == "-----END PGP PUBLIC KEY BLOCK-----"
    key = base64.b64decode("".join(l for l in armor[1:-1] if l and not l.startswith("=")), validate=True)
    assert key[0] == 0x99  # a public-key packet with a two-byte length
    packet = key[:3 + int.from_bytes(key[1:3], "big")]
    assert hashlib.sha1(packet).hexdigest().upper() == "FB5DB77FD5C118B80511ADA8A6310ACC4672475C"
    # No second key in the keyring (packet tags 6 and 14), which would be trusted as much.
    tags, at = [], 0
    while at < len(key):
        size = {0: 1, 1: 2, 2: 4}[key[at] & 3]
        tags.append((key[at] >> 2) & 15)
        at += 1 + size + int.from_bytes(key[at + 1:at + 1 + size], "big")
    assert tags == [6, 13, 2]
