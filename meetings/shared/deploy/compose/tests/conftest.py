"""Shared fixtures for the gate:compose stack-readiness proof.

A single session-scoped `stack` fixture brings the REAL v0.12 compose stack up
(`docker compose up -d --build`), waits for every service `healthy` with a bounded poll, yields a
`Stack` handle (URLs + exec helpers), and tears it ALL down (`down -v`) in a guaranteed finally — so
a green run leaves no containers/volumes behind.

Everything is poll-with-bounded-timeout: never sleep-and-hope. `requires_docker` self-skips the whole
module when docker is absent (the green-or-skip contract the gate relies on).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import pytest

COMPOSE_DIR = Path(__file__).resolve().parent.parent
COMPOSE_FILE = COMPOSE_DIR / "docker-compose.yml"

# The 0.10 backward-compat suite (compat/) is OPT-IN via V010_COMPAT=1: without it the directory
# is not collected at all, so the default gate:compose collection is unchanged (a compat/conftest.py
# cannot own this gate — a second module named `conftest` shadows this one and breaks imports).
collect_ignore_glob = [] if os.getenv("V010_COMPAT") == "1" else ["compat/*"]
PROJECT = os.getenv("COMPOSE_PROJECT", "vexa-compose-gate")  # override on a shared host

# The built services + the host ports they publish. The ports read from the same env vars the
# compose file interpolates. Routine gates can request dynamic ports so a proof stack can run beside
# a local developer stack.
def _free_tcp_port() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return str(s.getsockname()[1])


def _host_port(name: str, default: str) -> str:
    configured = os.getenv(name)
    if configured:
        return configured
    if os.getenv("COMPOSE_DYNAMIC_PORTS") == "1":
        return _free_tcp_port()
    return default


GATEWAY_PORT = _host_port("API_GATEWAY_HOST_PORT", "18056")
ADMIN_API_HOST_PORT = _host_port("ADMIN_API_PORT", "18057")
MEETING_API_HOST_PORT = _host_port("MEETING_API_PORT", "18080")
RUNTIME_HOST_PORT = _host_port("RUNTIME_API_PORT", "18090")
AGENT_API_HOST_PORT = _host_port("AGENT_API_PORT", "18100")
DASHBOARD_HOST_PORT = _host_port("DASHBOARD_PORT", "13000")
MCP_HOST_PORT = _host_port("MCP_HOST_PORT", "18010")
FLOWS_API_HOST_PORT = _host_port("FLOWS_API_HOST_PORT", "18200")
POSTGRES_HOST_PORT = _host_port("POSTGRES_HOST_PORT", "5458")
STORAGE_HOST_PORT = _host_port("STORAGE_HOST_PORT", "18900")
GATEWAY_URL = f"http://127.0.0.1:{GATEWAY_PORT}"
ADMIN_API_URL = f"http://127.0.0.1:{ADMIN_API_HOST_PORT}"
MEETING_API_URL = f"http://127.0.0.1:{MEETING_API_HOST_PORT}"
RUNTIME_URL = f"http://127.0.0.1:{RUNTIME_HOST_PORT}"

# Env the stack boots with — pinned so the test knows the secrets it must present.
# Not `gate-admin-token`: that value shipped as the dashboard harness's fallback, and every service now
# refuses a value published for the admin key (fact admin-token-placeholders).
# Derived rather than written out: a token-shaped literal reads to secret scanners as a leaked
# provider key. It is a fixed function of a public label, so every run boots with the same value.
ADMIN_TOKEN = "compose-test-admin-" + hashlib.sha256(b"meetings/shared/deploy/compose/tests ADMIN_TOKEN").hexdigest()[:32]
INTERNAL_API_SECRET = "gate-internal-secret"
# Compose requires NEXTAUTH_SECRET for the whole file, whichever services a test brings up.
NEXTAUTH_SECRET = "gate-nextauth-secret-0123456789abcdef0123"
# gateway-identity.v1: the gateway signs the identity it resolved with an Ed25519 key the stack's
# `identity-keys` one-shot generates, and meeting-api verifies it with the public half. The
# proof calls meeting-api directly as an internal-tier caller (X-Internal-Secret beside X-User-Id),
# never as a forged identity.
MCP_DELEGATION_SECRET = "gate-delegation-signing-key"
# The runtime caller credential: the runtime answers only meeting-api, and the proof
# presents it when it reads or tears down a workload directly.
RUNTIME_API_TOKEN = "gate-runtime-caller-token-0123456789abcdef"
# postgres and redis refuse an unset or published password.
DB_PASSWORD = "gate-db-password-0123456789abcdef"
REDIS_PASSWORD = "0123456789abcdef0123456789abcdef"
MINIO_BUCKET = "vexa"

SERVICES = ["redis", "postgres", "storage", "admin-api", "runtime", "meeting-api", "gateway"]
HEALTHCHECKED = ["redis", "postgres", "storage", "admin-api", "runtime", "meeting-api", "gateway"]


def docker_available() -> bool:
    try:
        subprocess.run(["docker", "info"], capture_output=True, timeout=20, check=True)
        return True
    except Exception:
        return False


requires_docker = pytest.mark.skipif(not docker_available(), reason="docker not available")


# Registry-side 5xx (Docker Hub blips) are the one failure class where a blind retry is CORRECT:
# the command never exercised our code, so retrying cannot mask a product bug. Everything else
# still fails on the first attempt. (A registry 502 pulling redis:7-alpine killed an
# otherwise-green gates.yml run.)
_REGISTRY_FLAKE = ("registry-1.docker.io", "Bad Gateway", "Service Unavailable", "TLS handshake timeout")


# Optional overlay files (colon-separated paths), e.g. the CI build-cache overlay — appended
# after the base file so they can only ADD build options, never redefine the stack.
COMPOSE_EXTRA_FILES = [f for f in os.getenv("COMPOSE_EXTRA_FILES", "").split(":") if f]


def _compose(*args: str, env: dict | None = None, check: bool = True, timeout: int = 1200) -> subprocess.CompletedProcess:
    base = ["docker", "compose", "-p", PROJECT, "-f", str(COMPOSE_FILE)]
    for extra in COMPOSE_EXTRA_FILES:
        base += ["-f", extra]
    full_env = {**os.environ, **_stack_env(), **(env or {})}
    cmd = base + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, env=full_env, check=False, timeout=timeout)
    if result.returncode != 0:
        blob = (result.stdout or "") + (result.stderr or "")
        if any(sig in blob for sig in _REGISTRY_FLAKE):
            time.sleep(20)  # one retry, registry flakes only — see _REGISTRY_FLAKE above
            result = subprocess.run(cmd, capture_output=True, text=True, env=full_env, check=False, timeout=timeout)
    if check and result.returncode != 0:
        stdout = (result.stdout or "")[-4000:]
        stderr = (result.stderr or "")[-4000:]
        raise RuntimeError(
            "docker compose failed"
            f"\ncommand: {' '.join(cmd)}"
            f"\nexit: {result.returncode}"
            f"\nstdout tail:\n{stdout}"
            f"\nstderr tail:\n{stderr}"
        )
    return result


def _docker_gid() -> str:
    """The group the runtime (uid 10001) reaches the engine's socket through, as mint-dev-env.sh
    writes it: an explicit DOCKER_GID; on Linux the socket's own group; else 0 (Docker Desktop's
    socket belongs to group 0 inside its VM, and the host-side path says nothing about that)."""
    if os.getenv("DOCKER_GID"):
        return os.environ["DOCKER_GID"]
    sock = os.getenv("DOCKER_SOCK", "/var/run/docker.sock")
    if sys.platform.startswith("linux"):
        try:
            return str(os.stat(sock).st_gid)
        except OSError:
            pass
    return "0"


def _env_lines(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.split(" #", 1)[0].strip()
    return out


_MINTED: dict | None = None


def _minted_secrets() -> dict:
    """Every secret the stack refuses to run without, minted by the stack's own path
    (`mint-dev-env.sh`, which `make up` runs) into a throwaway copy of `.env.example`: the keys the
    script set or changed. A key a later change adds to the script is minted here too. Minted once
    per session; the values are never printed (the script names keys only)."""
    global _MINTED
    if _MINTED is None:
        example = COMPOSE_FILE.parent / ".env.example"
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            shutil.copyfile(example, env_file)
            subprocess.run(["bash", str(COMPOSE_FILE.parent / "mint-dev-env.sh"), str(env_file)],
                           capture_output=True, text=True, check=True, timeout=60)
            before, after = _env_lines(example), _env_lines(env_file)
        _MINTED = {k: v for k, v in after.items()
                   if v and before.get(k) != v and k != "DOCKER_GID" and not k.startswith("LEGACY_")}
    return _MINTED


def _stack_env() -> dict:
    return {
        # Every no-default secret, minted as `make up` mints it; the pinned values below win, because
        # the proof presents them.
        **_minted_secrets(),
        # dev = the locally-built images (the routine gate). Release CI overrides this to pin the
        # PUBLISHED :vX.Y.Z tag (with COMPOSE_NO_BUILD=1), so the proof runs against the artifacts.
        "IMAGE_TAG": os.getenv("IMAGE_TAG", "dev"),
        # Pin the project name into the interpolation env too (not just `-p`), so the compose's
        # DOCKER_NETWORK=${COMPOSE_PROJECT_NAME}_bots resolves to the SAME network compose creates —
        # the bot must be spawned onto it to reach meeting-api/redis.
        "COMPOSE_PROJECT_NAME": PROJECT,
        "ADMIN_TOKEN": ADMIN_TOKEN,
        "INTERNAL_API_SECRET": INTERNAL_API_SECRET,
        "NEXTAUTH_SECRET": NEXTAUTH_SECRET,
        "VEXA_MCP_DELEGATION_SECRET": MCP_DELEGATION_SECRET,
        "RUNTIME_API_TOKEN": RUNTIME_API_TOKEN,
        "DB_PASSWORD": DB_PASSWORD,
        "REDIS_PASSWORD": REDIS_PASSWORD,
        "MINIO_BUCKET": MINIO_BUCKET,
        "BROWSER_IMAGE": os.getenv("BROWSER_IMAGE", "vexaai/vexa-bot:v012"),
        "API_GATEWAY_HOST_PORT": GATEWAY_PORT,
        "ADMIN_API_PORT": ADMIN_API_HOST_PORT,
        "MEETING_API_PORT": MEETING_API_HOST_PORT,
        "RUNTIME_API_PORT": RUNTIME_HOST_PORT,
        "AGENT_API_PORT": AGENT_API_HOST_PORT,
        "DASHBOARD_PORT": DASHBOARD_HOST_PORT,
        # every published host port must be pinned here — a var left out falls through to
        # meetings/shared/deploy/compose/.env (a developer's live stack) and collides with its running ports
        "MCP_HOST_PORT": MCP_HOST_PORT,
        "FLOWS_API_HOST_PORT": FLOWS_API_HOST_PORT,
        "POSTGRES_HOST_PORT": POSTGRES_HOST_PORT,
        "STORAGE_HOST_PORT": STORAGE_HOST_PORT,
        # The runtime runs as uid 10001 and reaches the engine's socket through this group.
        "DOCKER_GID": _docker_gid(),
        "LOG_LEVEL": os.getenv("LOG_LEVEL", "info"),
    }


def http(method: str, url: str, *, headers: dict | None = None, body: bytes | None = None,
         timeout: float = 10.0):
    """A tiny urllib client → (status_code, parsed_json_or_text). Never raises on 4xx/5xx."""
    req = urllib.request.Request(url, method=method, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, _parse(raw)
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read())
    except Exception as e:  # connection refused while a service is still booting → caller polls
        return 0, str(e)


def _parse(raw: bytes):
    try:
        return json.loads(raw.decode())
    except Exception:
        return raw.decode(errors="replace")


def post_json(url: str, payload: dict, *, headers: dict | None = None, timeout: float = 15.0):
    h = {"Content-Type": "application/json", **(headers or {})}
    return http("POST", url, headers=h, body=json.dumps(payload).encode(), timeout=timeout)


def _service_health(project: str) -> dict[str, str]:
    """Map each compose service → its container Health (or running State when no healthcheck)."""
    out = _compose("ps", "--format", "json", check=False).stdout.strip()
    states: dict[str, str] = {}
    for line in out.splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        svc = row.get("Service")
        if not svc:
            continue
        states[svc] = row.get("Health") or row.get("State") or "unknown"
    return states


@dataclass
class Stack:
    gateway: str = GATEWAY_URL
    admin_api: str = ADMIN_API_URL
    meeting_api: str = MEETING_API_URL
    runtime: str = RUNTIME_URL
    admin_token: str = ADMIN_TOKEN
    # What meeting-api signs and checks a meeting's token with: a key of its own, as `make up` mints it.
    meeting_token_secret: str = field(default_factory=lambda: _minted_secrets()["MEETING_TOKEN_SECRET"], repr=False)
    internal_secret: str = INTERNAL_API_SECRET
    bucket: str = MINIO_BUCKET

    @property
    def runtime_auth(self) -> dict:
        """The runtime caller credential, as the headers the runtime requires."""
        return {"Authorization": f"Bearer {RUNTIME_API_TOKEN}"}

    # ---- exec helpers (the docker CLI is our DB + S3 probe; no extra client deps) ----
    def exec(self, service: str, *cmd: str, check: bool = True) -> str:
        r = _compose("exec", "-T", service, *cmd, check=check, timeout=120)
        return (r.stdout or "").strip()

    def psql(self, sql: str) -> str:
        """Run SQL, returning ONLY the result rows (the psql command-status tag — `INSERT 0 1`,
        `UPDATE 1`, … — is stripped so a `RETURNING id` yields a clean scalar)."""
        raw = self.exec("postgres", "psql", "-U", "postgres", "-d", "vexa", "-tAq", "-c", sql)
        tag = ("INSERT ", "UPDATE ", "DELETE ", "SELECT ", "BEGIN", "COMMIT")
        rows = [ln for ln in raw.splitlines() if ln and not ln.startswith(tag)]
        return "\n".join(rows).strip()

    def object_keys(self, prefix: str) -> list[str]:
        """Object keys under `prefix`, relative to it, read the way meeting-api reads them: from inside
        the meeting-api container with its own boto3 client, endpoint and credentials. That makes the
        probe storage-agnostic (the in-stack storage service, or whatever S3 MINIO_ENDPOINT/S3_ENDPOINT
        points at) instead of depending on a CLI baked into one storage server's image."""
        script = (
            "import os,sys,boto3\n"
            "ep=os.getenv('S3_ENDPOINT') or os.getenv('MINIO_ENDPOINT','')\n"
            "ep=ep if ep.startswith(('http://','https://')) else "
            "('https' if os.getenv('MINIO_SECURE','false').lower()=='true' else 'http')+'://'+ep\n"
            "c=boto3.client('s3',endpoint_url=ep,aws_access_key_id=os.getenv('S3_ACCESS_KEY') or os.getenv('MINIO_ACCESS_KEY'),"
            "aws_secret_access_key=os.getenv('S3_SECRET_KEY') or os.getenv('MINIO_SECRET_KEY'))\n"
            "p=sys.argv[1]\n"
            "for page in c.get_paginator('list_objects_v2').paginate(Bucket=sys.argv[2],Prefix=p):\n"
            "    for o in page.get('Contents',[]): print(o['Key'][len(p):])\n"
        )
        out = self.exec("meeting-api", "python", "-c", script, prefix, self.bucket, check=False)
        return [line.strip() for line in out.splitlines() if line.strip()]

    def redis_cli(self, *args: str) -> str:
        return self.exec("redis", "redis-cli", *args, check=False)

    def xadd_segment_entry(self, payload: str, meeting_id: int) -> str:
        """Append ``payload`` to ``transcription_segments`` as the meeting's own bot session would:
        signed with a MeetingToken for ``meeting_id`` by transcript.v1's signer (``_segment_entry.py``,
        vendored byte for byte). The collector drops anything else."""
        from _segment_entry import signed_entry
        from _token import mint_meeting_token

        token = mint_meeting_token(int(meeting_id), 0, "google_meet", "", secret=self.meeting_token_secret,
                                   session_uid=f"segment-writer-{meeting_id}")
        fields = signed_entry(token, payload)
        return self.redis_cli("XADD", "transcription_segments", "*",
                              *[v for kv in fields.items() for v in kv])

    def logs(self, service: str, *, tail: int = 400) -> str:
        return _compose("logs", "--no-color", "--tail", str(tail), service, check=False).stdout

    def redis_host_url(self) -> str:
        port = self.redis_host_port
        return f"redis://:{REDIS_PASSWORD}@127.0.0.1:{port}/0"

    redis_host_port: int = 0


def _wait_healthy(deadline: float, poll: float = 3.0) -> dict[str, str]:
    last: dict[str, str] = {}
    while time.time() < deadline:
        last = _service_health(PROJECT)
        # storage-init is a one-shot — it exits 0 and disappears; don't require it here.
        relevant = {s: last.get(s, "missing") for s in HEALTHCHECKED}
        if all(v == "healthy" for v in relevant.values()):
            return relevant
        time.sleep(poll)
    raise TimeoutError(f"stack did not become healthy in time: {last}")


@pytest.fixture(scope="session")
def stack():
    if not docker_available():
        pytest.skip("docker not available")
    if not COMPOSE_FILE.exists():
        pytest.skip("compose file missing (green-on-empty)")

    # Clean any prior gate run, then bring it up + build (P4 images are cached → fast on a warm host).
    _compose("down", "-v", "--remove-orphans", check=False)
    build = os.getenv("COMPOSE_NO_BUILD") != "1"
    # --no-build must be EXPLICIT: without it, compose silently falls back to building from the
    # working tree when a pinned image can't be pulled — the release validation would then "prove"
    # local layers instead of the published artifacts it exists to verify.
    up_args = ["up", "-d", "--remove-orphans"] + (["--build"] if build else ["--no-build"])
    _compose(*up_args, timeout=1800)

    s = Stack()
    # Discover the published redis host port (it isn't published by default → use an ephemeral one).
    try:
        s.redis_host_port = int(_compose("port", "redis", "6379", check=False).stdout.strip().rsplit(":", 1)[-1])
    except Exception:
        s.redis_host_port = 0

    try:
        states = _wait_healthy(time.time() + 240)
        # Cross-check: the gateway's /health actually answers over the published host port.
        _poll_http(f"{s.gateway}/health", deadline=time.time() + 60)
        print(f"\n[gate:compose] stack healthy: {states}")
        yield s
    finally:
        _cleanup(s)


def _cleanup(s: Stack) -> None:
    # Remove any bot containers the runtime spawned on the HOST daemon (outside the compose project)
    # so `down -v` leaves nothing behind. Scoped to THIS project's network: the runtime attaches every
    # bot to DOCKER_NETWORK=${COMPOSE_PROJECT_NAME}_bots, and a bare name=^vexa-mtg- would rm -f
    # ANOTHER stack's live meeting bots on a shared host (the exact shared-host scenario COMPOSE_PROJECT
    # exists for).
    try:
        names = subprocess.run(
            ["docker", "ps", "-aq", "--filter", "name=^vexa-mtg-", "--filter", f"network={PROJECT}_bots"],
            capture_output=True, text=True, timeout=30,
        ).stdout.split()
        if names:
            subprocess.run(["docker", "rm", "-f", *names], capture_output=True, timeout=60)
    except Exception:
        pass
    _compose("down", "-v", "--remove-orphans", check=False, timeout=300)


def _poll_http(url: str, *, deadline: float, want: int = 200, poll: float = 2.0):
    while time.time() < deadline:
        code, _ = http("GET", url, timeout=5.0)
        if code == want:
            return
        time.sleep(poll)
    raise TimeoutError(f"{url} never returned {want}")
