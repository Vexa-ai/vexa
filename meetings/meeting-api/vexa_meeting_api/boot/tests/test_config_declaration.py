"""config.v1 (ADR-0026) — meeting-api's declaration, boot preflight, capability tri-state,
/health rows, and the CANONICAL capability gate: the spawn-time STT 503 driven by the declared
`stt` capability instead of ad-hoc os.getenv checks.

All offline: the STT live probe is monkeypatched where a test exercises it (`run_probe` is the
seam); env-level tri-state tests pass explicit env dicts (pure, no monkeypatching).
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.machinery.infra import declared_settings as cp
from vexa_shared.settings_check import probes
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

HEADERS = {"x-user-id": "7"}


@pytest.fixture(autouse=True)
def _required_keys(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "admin-key-for-tests-0123456789abcdef")
    monkeypatch.setenv("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE", "/run/vexa-identity/public/key.pem")
    monkeypatch.setenv("BOT_REDIS_PASSWORD_SECRET", "bot-redis-key-for-tests-0123456789abcdef")
    monkeypatch.setenv("RUNTIME_API_TOKEN", "runtime-caller-token-for-tests-0123456789abcdef")
    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", "runtime-callback-key-for-tests-0123456789abcdef")
    monkeypatch.setenv("DB_PASSWORD", "db-password-for-tests-0123456789abcdef")


@pytest.fixture(autouse=True)
def _fresh_probe_cache():
    cp.forget_probes()
    yield
    cp.forget_probes()


def _client(repo=None):
    return TestClient(create_app(meeting_repo=repo or InMemoryMeetingRepo(), runtime=FakeRuntimeClient()))


# ── the declaration itself ───────────────────────────────────────────────────────────────────────


def test_declaration_loads_and_is_internally_consistent():
    decl = cp.declaration
    assert decl["service"] == "meeting-api"
    caps = decl["capabilities"]
    assert set(caps) == {"stt", "object_storage", "calls", "bot_accounts", "subject_tickets"}
    # the canonical capability carries the live auth probe (the silent-401 incident's fix)
    assert caps["stt"]["probe"]["kind"] == "http"
    # every capability-classed key resolves (load_declaration raises otherwise) and stt's members
    # are exactly the two keys the original ad-hoc guard checked
    stt_keys = {k["key"] for k in decl["keys"] if k.get("capability") == "stt"}
    assert stt_keys == {"TRANSCRIPTION_SERVICE_URL", "TRANSCRIPTION_SERVICE_TOKEN"}
    # required-explicit is exactly the A4 boot bar, gateway-identity.v1's verification key, the
    # runtime caller credential every spawn presents, and the database password
    required = {k["key"] for k in decl["keys"] if k["class"] == "required-explicit"}
    assert required == {"MEETING_TOKEN_SECRET", "BOT_REDIS_PASSWORD_SECRET", "RUNTIME_CALLBACK_SECRET", "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE", "RUNTIME_API_TOKEN",
                        "DB_PASSWORD"}
    assert "ADMIN_TOKEN" not in {k["key"] for k in decl["keys"]}  # the administrator's key is not this service's


def test_preflight_refuses_a_boot_without_a_real_database_password(monkeypatch):
    """No default database password: unset, the boot refuses naming DB_PASSWORD; `postgres` — the
    published value every unconfigured stack once shared, which compose now refuses too — refuses
    the boot as a placeholder."""
    decl = {k["key"]: k for k in cp.declaration["keys"]}
    assert "default" not in decl["DB_PASSWORD"] and decl["DB_PASSWORD"]["secret"] is True
    assert "postgres" in decl["DB_PASSWORD"]["forbidden_values"]
    monkeypatch.delenv("DB_PASSWORD")
    with pytest.raises(cp.ConfigError) as ei:
        cp.preflight()
    assert "DB_PASSWORD" in str(ei.value)
    monkeypatch.setenv("DB_PASSWORD", "postgres")
    with pytest.raises(cp.ConfigError) as ei:
        cp.preflight()
    assert "DB_PASSWORD" in str(ei.value) and "PLACEHOLDER" in str(ei.value)
    assert "postgres" not in str(ei.value)  # the refusal never echoes the value


def test_preflight_refuses_a_boot_that_cannot_reach_the_runtime(monkeypatch):
    """Every bot spawn presents the runtime caller credential; without it the runtime refuses every
    spawn, so the boot refuses instead."""
    monkeypatch.delenv("RUNTIME_API_TOKEN")
    with pytest.raises(cp.ConfigError) as ei:
        cp.preflight()
    assert "RUNTIME_API_TOKEN" in str(ei.value)
    monkeypatch.setenv("RUNTIME_API_TOKEN", "changeme")
    with pytest.raises(cp.ConfigError):
        cp.preflight()


def test_preflight_refuses_a_boot_that_cannot_verify_identity(monkeypatch):
    """gateway-identity.v1 — meeting-api believes an x-user-* header only with the gateway's signature
    beside it; with no key to check it, nobody can be authenticated, so the boot refuses."""
    monkeypatch.delenv("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE")
    with pytest.raises(cp.ConfigError) as ei:
        cp.preflight()
    assert "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE" in str(ei.value)


def test_db_pool_keys_declared_defaulted():
    # #635: DB_POOL_SIZE / DB_MAX_OVERFLOW are read in vexa_meeting_api.machinery.infra.db.engine_pool_kwargs (an env read
    # scanned by gate:config-contract), so they must be declared — class defaulted, defaults 5/10
    # matching meetings/shared/deploy/db-budget.json (the contract leg of the triangle for the db-budget values).
    decl = cp.declaration
    by_key = {k["key"]: k for k in decl["keys"]}
    for key, default in (("DB_POOL_SIZE", "5"), ("DB_MAX_OVERFLOW", "10")):
        assert key in by_key, f"{key} must be declared (it is read in vexa_meeting_api.machinery.infra.db)"
        assert by_key[key]["class"] == "defaulted"
        assert by_key[key]["default"] == default


# ── boot preflight (A4, now declaration-driven) ──────────────────────────────────────────────────


BOT_KEYS = ("MEETING_TOKEN_SECRET", "BOT_REDIS_PASSWORD_SECRET")


@pytest.mark.parametrize("key", [*BOT_KEYS, "RUNTIME_CALLBACK_SECRET"])
def test_preflight_refuses_to_boot_without_a_key_bots_depend_on(monkeypatch, key):
    monkeypatch.delenv(key, raising=False)
    with pytest.raises(cp.ConfigError) as ei:
        cp.preflight()
    assert key in str(ei.value), "the boot error must NAME the missing required key"


#: Every value this repository has shipped for the admin key, on any surface: compose's .env.example
#: (dev-admin-token) and its old fallbacks, the chart's values (CHANGE_ME) and test values, CI, the
#: dashboard harness, the dashboard's placeholders and the old docs' examples. Held here by hand, so a
#: value dropped from the declaration fails this test rather than booting.
PUBLISHED_ADMIN_TOKENS = (
    "vexa-internal-secret", "lite-internal-secret", "changeme", "change-me", "CHANGE-ME", "default",
    "secret", "dev-admin-token", "CHANGE_ME", "ci-admin-token", "gate-admin-token", "test-admin-token",
    "test-admin-token-t3", "vexa-admin-token", "vexa-admin-token-2024", "token", "strong-random-token",
    "your-secret", "your-secret-token", "your-secret-admin-token", "your-secure-admin-token",
    "your-admin-token", "your-admin-api-token", "your_admin_api_token", "your_admin_api_key",
    "your_admin_api_key_here", "YOUR_ADMIN_KEY", "YOUR_ADMIN_API_KEY", "YOUR_ADMIN_TOKEN_FROM_DOTENV",
    "admin-secret", "admin-key", "test-admin-key",
)


@pytest.mark.parametrize("key", BOT_KEYS)
def test_a_bot_key_declaration_forbids_every_published_value(key):
    decl = {k["key"]: k for k in cp.declaration["keys"]}
    assert set(PUBLISHED_ADMIN_TOKENS) <= set(decl[key]["forbidden_values"])


@pytest.mark.parametrize("key", BOT_KEYS)
@pytest.mark.parametrize("published", PUBLISHED_ADMIN_TOKENS)
def test_preflight_refuses_every_published_value(monkeypatch, published, key):
    """An upgrade gives these two keys the admin key's value: one this repository published is no secret,
    so the boot refuses it by name — with surrounding whitespace too — and never echoes it."""
    for value in (published, f" {published} "):
        monkeypatch.setenv(key, value)
        with pytest.raises(cp.ConfigError) as ei:
            cp.preflight()
        said = str(ei.value)
        assert key in said and "PLACEHOLDER" in said
        if published not in ("token", "secret", "default"):  # words the refusal's own prose uses
            assert published not in said, "a refusal must never echo the value"


def test_the_keys_bots_depend_on_may_all_hold_one_value(monkeypatch):
    """An upgrade first gives every new key the value in use, so nothing refuses equal values."""
    for key in (*BOT_KEYS, "RUNTIME_CALLBACK_SECRET", "RUNTIME_API_TOKEN"):
        monkeypatch.setenv(key, "one-value-for-every-key-0123456789abcdef")
    cp.preflight()


def test_a_short_callback_secret_starts_with_a_warning(monkeypatch, caplog):
    """An installation that brings a short key of an earlier release still starts; the warning names the
    setting and the advised length, never the value or how long it is."""
    from vexa_meeting_api.boot.settings import runtime_callback_secret

    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", "s" * 32)
    assert runtime_callback_secret() == "s" * 32
    assert not caplog.records
    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", "s" * 13)
    assert runtime_callback_secret() == "s" * 13
    (record,) = caplog.records
    said = record.getMessage()
    assert record.levelname == "WARNING" and "RUNTIME_CALLBACK_SECRET" in said and "32 bytes" in said
    assert "sss" not in said and "13" not in said


def test_preflight_reports_capability_rows(monkeypatch):
    # STT env-configured (conftest) + a passing probe → the boot report carries the rows.
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", lambda spec, env: {"ok": True, "status": 405})
    report = cp.preflight()
    assert report["service"] == "meeting-api"
    assert report["capabilities"]["stt"]["state"] == cp.CONFIGURED
    assert report["capabilities"]["stt"]["probe"]["ok"] is True
    assert "object_storage" in report["capabilities"]


# ── the capability tri-state (env-level, pure) ───────────────────────────────────────────────────


def test_stt_tri_state():
    both = {"TRANSCRIPTION_SERVICE_URL": "http://stt", "TRANSCRIPTION_SERVICE_TOKEN": "t"}
    assert cp.capability_states(both)["stt"] == cp.CONFIGURED
    assert cp.capability_states({})["stt"] == cp.NOT_CONFIGURED
    # SOME-but-not-all set is its own state — a half-configured deploy must not look unconfigured
    url_only = {"TRANSCRIPTION_SERVICE_URL": "http://stt"}
    assert cp.capability_states(url_only)["stt"] == cp.MISCONFIGURED
    # empty string counts as unset (compose `${VAR:-}` defaults absent vars to "")
    blank = {"TRANSCRIPTION_SERVICE_URL": "http://stt", "TRANSCRIPTION_SERVICE_TOKEN": "  "}
    assert cp.capability_states(blank)["stt"] == cp.MISCONFIGURED


def test_unknown_capability_fails_loud():
    with pytest.raises(cp.ConfigError):
        cp.capability_state("no_such_capability", {})


# ── the live probe (incident 2: SET-but-rejected credentials must show as misconfigured) ─────────


def test_probe_rejection_demotes_health_row_to_misconfigured(monkeypatch):
    env = {"TRANSCRIPTION_SERVICE_URL": "http://stt", "TRANSCRIPTION_SERVICE_TOKEN": "bad-token"}
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe",
        lambda spec, env: {"ok": False, "status": 401,
                           "reason": "unauthorized — the configured token was REJECTED by the endpoint"},
    )
    rows = cp.capability_health(env)
    assert rows["stt"]["state"] == cp.MISCONFIGURED, (
        "a SET-but-rejected STT token must surface as misconfigured on /health, not as a silent "
        "transcription-less meeting"
    )
    assert rows["stt"]["probe"]["status"] == 401


def test_probe_result_is_cached_per_ttl(monkeypatch):
    env = {"TRANSCRIPTION_SERVICE_URL": "http://stt", "TRANSCRIPTION_SERVICE_TOKEN": "t"}
    calls = []
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", lambda spec, e: (calls.append(1), {"ok": True, "status": 405})[1])
    cp.capability_health(env)
    cp.capability_health(env)
    assert len(calls) == 1, "within ttl_s the cached probe verdict is reused (no probe per health poll)"


def test_env_only_state_never_probes():
    # the spawn guard's oracle is pure — no probe I/O may ride the request path
    env = {"TRANSCRIPTION_SERVICE_URL": "http://stt", "TRANSCRIPTION_SERVICE_TOKEN": "t"}
    assert cp.capability_state("stt", env) == cp.CONFIGURED
    assert cp.settings._probes == {}


# ── /health rows (ADDITIVE) ──────────────────────────────────────────────────────────────────────


def test_health_carries_capability_rows_additively(monkeypatch):
    monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", lambda spec, env: {"ok": True, "status": 405})
    r = _client().get("/health")
    assert r.status_code == 200
    body = r.json()
    # the pre-existing consumers' keys are untouched
    assert body["status"] == "ok"
    assert body["service"] == "meeting-api"
    # the additive config.v1 rows (conftest sets the STT pair → configured)
    assert body["capabilities"]["stt"]["state"] == cp.CONFIGURED
    assert body["capabilities"]["stt"]["probe"]["ok"] is True
    assert "state" in body["capabilities"]["object_storage"]


# ── the spawn gate: POST /bots trusts the transcription RESOLVER, not the env tri-state ─────────
# (#502 C1 / PR #504): the `stt` capability tri-state still drives boot preflight + /health, but
# the spawn path now gates on what request_bot actually resolves (Settings backend > env) — the
# env-only capability check could never be satisfied by wizard-written Settings config.


def test_spawn_accepts_url_without_token(monkeypatch):
    """Semantics shift from the old capability gate: a URL with no token is a SPAWNABLE backend
    (the token belongs to the backend and may legitimately be empty — e.g. an unauthenticated
    self-hosted STT). /health's `stt` row still reads `misconfigured` for the env pair; the spawn
    gate no longer refuses on it."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test/transcribe")
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_TOKEN", raising=False)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "half-stt"})
    assert r.status_code == 201, f"{r.status_code} {r.text}"


def test_spawn_503_when_stt_fully_unset(monkeypatch):
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_URL", raising=False)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("ADMIN_API_URL", raising=False)  # no Settings backend either
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "google_meet", "native_meeting_id": "no-stt"})
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert detail == ("The bot was not started: transcription is not set up on this server. "
                      "Whoever runs this server has to fix it.")
    # #504: the refusal fires BEFORE the meeting-row write — a refused spawn
    # leaves no orphaned `requested` row, so the post-config retry cannot 409 on the dedup guard.
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test/transcribe")
    r2 = _client(repo).post("/bots", headers=HEADERS,
                            json={"platform": "google_meet", "native_meeting_id": "no-stt"})
    assert r2.status_code == 201, f"retry after configuring must not 409/503: {r2.status_code} {r2.text}"


# ── C1/C4 (#511): the probe's ORACLE — a wrong URL must not prove a working backend ──────────────
# These exercise the REAL _http_probe against a local HTTP server (not the run_probe monkeypatch
# seam above), because the defect under test IS the status→verdict mapping and the URL it builds.


class _ProbeServer:
    """A local HTTP server that answers a scripted status per request path, and records the paths
    it was asked for (so a double-pathed URL is visible, not merely inferred from a 404)."""

    def __init__(self, routes: dict, default_status: int = 404):
        self.routes = routes
        self.default_status = default_status
        self.paths: list = []
        self.headers: list = []
        self.model_body = b'{"data":[{"id":"local-model"}]}'
        self.requests = []
        self.agents: list = []
        self._server = None
        self._thread = None

    def __enter__(self):
        import http.server
        import threading

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.requests.append((self.command, self.headers.get("Authorization"), self.path))
                self.send_response(outer.routes.get(self.path, outer.default_status))
                self.end_headers()
                self.wfile.write(outer.model_body)

            def do_POST(self):  # noqa: N802 — BaseHTTPRequestHandler's interface
                outer.requests.append((self.command, self.headers.get("Authorization"), self.path))
                outer.audio = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.paths.append(self.path)
                outer.headers.append(dict(self.headers))
                outer.agents.append(self.headers.get("User-Agent"))
                self.send_response(outer.routes.get(self.path, outer.default_status))
                self.end_headers()

            def log_message(self, *a):  # keep the test output clean
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


_STT_PATH = "/v1/audio/transcriptions"


def _stt_probe_spec():
    return cp.declaration["capabilities"]["stt"]["probe"]


def test_probe_url_accepts_both_declared_url_shapes():
    """C4: the ONE rule — append the path only when the configured URL does not already carry it.
    Same rule as the bot's client (whisper/src/config.ts)."""
    assert probes.probe_url("https://api.openai.com", _STT_PATH) == f"https://api.openai.com{_STT_PATH}"
    assert probes.probe_url("https://api.openai.com/", _STT_PATH) == f"https://api.openai.com{_STT_PATH}"
    # the full endpoint URL — appending blindly here is the double-path 404 this closes
    full = f"https://api.openai.com{_STT_PATH}"
    assert probes.probe_url(full, _STT_PATH) == full
    assert probes.probe_url(full + "/", _STT_PATH) == full
    # a base that already carries /v1 (e.g. https://api.groq.com/openai/v1) — appending
    # /v1/audio/transcriptions would double-path into /v1/v1/... → 404
    assert probes.probe_url("https://api.groq.com/openai/v1", _STT_PATH) == "https://api.groq.com/openai/v1/audio/transcriptions"


def test_probe_404_is_misconfigured_not_ok():
    """C1 (A1): a URL whose transcriptions path answers 404 is the WRONG address — it must not
    probe green. A real OpenAI-compatible endpoint answers 400/401 to an empty body, never 404."""
    with _ProbeServer(routes={}, default_status=404) as srv:  # every path 404s
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        result = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
    assert result["ok"] is False, "404 must NOT count as proof of a reachable transcriptions endpoint"
    assert result["status"] == 404
    assert "URL shape" in result["reason"]


def test_probe_404_demotes_the_health_row():
    """C1 (A1), at the surface an operator actually reads: /health's stt row goes misconfigured."""
    with _ProbeServer(routes={}, default_status=404) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        rows = cp.capability_health(env)
    assert rows["stt"]["state"] == cp.MISCONFIGURED
    assert rows["stt"]["probe"]["status"] == 404


def test_probe_400_and_401_verdicts_unchanged():
    """C1 no-regression: 400 stays proof-of-life (green); 401 stays a rejected credential (red)."""
    with _ProbeServer(routes={_STT_PATH: 400}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        ok = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
    assert ok["ok"] is True and ok["status"] == 400, "an empty-body 400 proves a live endpoint"

    with _ProbeServer(routes={_STT_PATH: 401}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "bad"}
        rejected = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
    assert rejected["ok"] is False and rejected["status"] == 401
    assert "REJECTED" in rejected["reason"]


def test_audio_probe_carries_a_fresh_idempotency_key():
    """The hosted transcription API answers 400 to a transcription request without an
    `Idempotency-Key` of 1..255 characters — before it prices the audio, so a probe without one
    can never see the 402 it exists to catch. Each probe is its own request: a fresh key each time."""
    with _ProbeServer(routes={_STT_PATH: 200}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
        probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
        keys = [h.get("Idempotency-Key") for h in srv.headers]
    assert all(k and 1 <= len(k) <= 255 for k in keys), f"probe must send a valid key, got {keys}"
    assert keys[0] != keys[1], f"two probes must not share a key, got {keys}"


def test_probe_accepts_a_full_path_url_without_double_pathing():
    """C4 (A5): the SAME URL that works in a meeting must probe green. Configured as the full
    endpoint, the probe must request that path once — not append a second copy into a 404."""
    with _ProbeServer(routes={_STT_PATH: 400}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base + _STT_PATH,
               "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        result = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
        requested = list(srv.paths)
    assert result["ok"] is True, f"full-path URL must not double-path: requested {requested}"
    assert requested == [_STT_PATH], f"expected exactly one un-doubled request, got {requested}"


# ── C3 (#511): a spawn against a SET-but-BROKEN backend refuses with one sentence ─────────────────


def _seed_stt_verdict(result: dict):
    """Put a verdict in the probe cache the way boot preflight / a /health poll would."""
    import time as _t
    cp.settings._probes["stt"] = {"at": _t.monotonic(), "result": result}


@pytest.mark.parametrize("kind,status", [("unauthorized", 401), ("exhausted", 402), ("invalid_endpoint", 404)])
def test_spawn_503_when_the_probe_says_the_backend_is_broken(monkeypatch, capsys, caplog, kind, status):
    """Set env + a cached FAILING verdict ⇒ 503 with the same fixed sentence, the log has the kind and the
    status, and NO meeting row (the refusal precedes the write, so the retry after a fix cannot 409)."""
    url = "http://stt.test/k/planted-key/v1"
    caplog.set_level("DEBUG")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", url)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "bad-token")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)  # no Settings backend → env is the resolved one
    _seed_stt_verdict({"ok": False, "status": status, "kind": kind, "reason": f"{kind} at {url} with bad-token"})
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "google_meet", "native_meeting_id": "broken-stt"})
    assert r.status_code == 503, f"{r.status_code} {r.text}"
    assert r.json() == {"detail": "The bot was not started: transcription is not working on this server. "
                                  "Whoever runs this server has to fix it."}
    out = capsys.readouterr().out
    (line,) = [x for x in map(json.loads, out.splitlines()) if x["event"] == "bot_spawn_stt_backend_unhealthy"]
    assert line["fields"] == {"kind": kind, "status": status}
    assert not any(s in r.text + out + caplog.text for s in ("planted-key", "bad-token", "stt.test"))
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_spawn_proceeds_when_the_probe_says_the_backend_works(monkeypatch):
    """A3 no-regression: a passing verdict must not interfere with the spawn."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "good-token")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    _seed_stt_verdict({"ok": True, "status": 400})
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "working-stt"})
    assert r.status_code == 201, f"{r.status_code} {r.text}"


def test_spawn_proceeds_when_no_verdict_has_been_cached(monkeypatch):
    """An UNPROBED capability is not a broken one — absence of a verdict must never refuse."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    assert cp.settings._probes == {}
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "unprobed-stt"})
    assert r.status_code == 201, f"{r.status_code} {r.text}"


def test_stale_verdict_does_not_block_a_fixed_backend(monkeypatch):
    """The stale-red fork the issue names: past the probe's ttl the cache holds no actionable
    opinion, so an operator who just fixed the endpoint is not locked out by the old red."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "now-fixed")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    import time as _t
    cp.settings._probes["stt"] = {"at": _t.monotonic() - 3600,
                              "result": {"ok": False, "kind": "unauthorized",
                                         "reason": "unauthorized — ...", "status": 401}}
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "stale-red"})
    assert r.status_code == 201, f"a verdict older than the ttl must not refuse: {r.text}"


def test_settings_backend_is_not_blocked_by_the_env_backends_verdict(monkeypatch):
    """The claim-together fork (#502 C1): the cached verdict describes the ENV endpoint. When the
    user's Settings backend is what we resolved, the env backend's health is irrelevant — blocking
    on it would refuse a spawn against a perfectly good endpoint."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://env-stt.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "env-token")
    _seed_stt_verdict({"ok": False, "status": 401, "kind": "unauthorized",
                       "reason": "unauthorized — env backend is broken"})

    async def _settings_backend(user_id):
        return {"transcription": {"url": "http://user-stt.test", "token": "user-token"}}

    from vexa_meeting_api.bots.spawn import bot_context
    monkeypatch.setattr(bot_context, "fetch_bot_context", _settings_backend)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "settings-stt"})
    assert r.status_code == 201, f"the env verdict must not gate a Settings backend: {r.text}"


def test_unreachable_backend_does_not_refuse_spawns(monkeypatch):
    """A DOWN endpoint is not a MISCONFIGURED one. Refusing on `unreachable` would couple every
    spawn to STT liveness — an STT restart or a DNS blip would 503 the whole deployment for a
    minute, while the bot's own transcription client already retries. Only a fault an operator
    must FIX (rejected token / wrong path) may refuse."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    _seed_stt_verdict({"ok": False, "kind": "unreachable",
                       "reason": "unreachable: URLError: <urlopen error [Errno -2] Name or "
                                 "service not known>"})
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "stt-down"})
    assert r.status_code == 201, f"a down backend must not refuse the spawn: {r.text}"


@pytest.mark.parametrize("token", ["tok", ""])
def test_a_redirecting_backend_is_named_on_health_and_does_not_refuse_spawns(monkeypatch, token):
    """A redirect can pass (a maintenance page) and the bot's own client follows one, so the row says what is
    wrong and the bot still starts, with a key or without."""
    with _ProbeServer(routes={_STT_PATH: 307}) as srv:
        monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", srv.base)
        monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", token)
        result = probes._http_probe(_stt_probe_spec()["http"],
                                    {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": token},
                                    timeout=5)
    assert (result["ok"], result["kind"]) == (False, "redirected")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)
    _seed_stt_verdict(result)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "stt-redirects"})
    assert r.status_code == 201, f"a redirect must not refuse the spawn: {r.text}"


def test_probe_failure_kinds_are_classified():
    """The kind is what lets a consumer tell 'fix your config' from 'the endpoint is down'."""
    spec = _stt_probe_spec()["http"]
    with _ProbeServer(routes={}, default_status=404) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "t"}
        assert probes._http_probe(spec, env, timeout=5)["kind"] == "invalid_endpoint"
    with _ProbeServer(routes={_STT_PATH: 401}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "t"}
        assert probes._http_probe(spec, env, timeout=5)["kind"] == "unauthorized"
    # nothing listening on a closed port — a liveness fault, never a config fault
    env = {"TRANSCRIPTION_SERVICE_URL": "http://127.0.0.1:1", "TRANSCRIPTION_SERVICE_TOKEN": "t"}
    down = probes._http_probe(spec, env, timeout=2)
    assert down["kind"] == "unreachable"
    assert down["kind"] not in cp.CONFIG_FAULT_KINDS
    assert {"unauthorized", "invalid_endpoint", "exhausted"} == set(cp.CONFIG_FAULT_KINDS)
    assert {"unauthorized", "invalid_endpoint", "exhausted"} == set(cp.START_REFUSING_KINDS)


def test_probe_402_is_exhausted_config_fault():
    """The 2026-07-19 recurrence: a token that AUTHENTICATES but 402s every transcription probed
    green (the old empty-body probe could never even elicit the 402). The declared
    exhausted_statuses turn it into a refusable CONFIG fault with the consequence in the reason."""
    spec = _stt_probe_spec()["http"]
    with _ProbeServer(routes={_STT_PATH: 402}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "t"}
        result = probes._http_probe(spec, env, timeout=5)
    assert result["ok"] is False and result["kind"] == "exhausted"
    assert result["kind"] in cp.CONFIG_FAULT_KINDS, "spawn must refuse on an exhausted token"
    assert "no transcript" in result["reason"].lower()


def test_probe_sends_real_audio_so_a_metered_backend_can_price_it():
    """The declaration says payload: audio — assert the request BODY actually carries a WAV in
    multipart form-data. An empty POST is answered 400/422 for funded and worthless credentials
    alike, which is exactly how the exhausted token used to probe green."""
    spec = _stt_probe_spec()["http"]
    assert spec.get("payload") == "audio", "stt must declare the audio round-trip"
    assert 402 in (spec.get("exhausted_statuses") or []), "stt must declare 402 as exhausted"
    bodies: list = []

    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            bodies.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {"TRANSCRIPTION_SERVICE_URL": f"http://127.0.0.1:{server.server_address[1]}",
               "TRANSCRIPTION_SERVICE_TOKEN": "t"}
        assert probes._http_probe(spec, env, timeout=10)["ok"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert len(bodies) == 1 and b"RIFF" in bodies[0] and b"probe.wav" in bodies[0]


def test_probe_declares_a_long_ttl_because_the_round_trip_is_metered():
    probe = _stt_probe_spec()
    assert float(probe.get("ttl_s") or 0) >= 600, (
        "the audio probe COSTS a fraction of a minute per run — /health must not re-bill it "
        "every 60s")


def _discovery_env(url):
    return {"TRANSCRIPTION_SERVICE_URL": url, "TRANSCRIPTION_SERVICE_TOKEN": "test",
            "TRANSCRIPTION_HEALTH_PROBE": "models", "TRANSCRIPTION_MODEL": "local-model"}


@pytest.mark.parametrize("suffix", ["", "/", _STT_PATH, _STT_PATH + "/"])
def test_model_refresh_preserves_auth_cache_and_forced_audio(suffix):
    with _ProbeServer({_STT_PATH: 200, "/v1/models": 200}) as srv:
        env = _discovery_env(srv.base + suffix)
        assert cp.capability_health(env, force_probe=True)["stt"]["probe"]["ok"]
        assert b"local-model" in srv.audio and b"RIFF" in srv.audio
        cp.settings._probes["stt"]["at"] -= 61
        for _ in range(2):
            row = cp.capability_health(env)["stt"]
            assert row["state"] == cp.CONFIGURED and row["probe"]["check"] == "models"
        assert srv.requests == [("POST", "Bearer test", _STT_PATH), ("GET", "Bearer test", "/v1/models")]
        cp.capability_health(env, force_probe=True)
        assert srv.requests[-1][0] == "POST"


@pytest.mark.parametrize("status,body", [
    (200, b"{}"), (200, b"not JSON"), (200, b'{"data":[{"id":"wrong"}]}'),
    (200, b"x" * 1048577), (429, b""), (503, b""),
])
def test_failed_discovery_never_submits_audio(status, body):
    with _ProbeServer({"/v1/models": status}) as srv:
        srv.model_body = body
        row = cp.capability_health(_discovery_env(srv.base))["stt"]
        assert row["state"] == cp.MISCONFIGURED and not row["probe"]["ok"]
        assert [method for method, _, _ in srv.requests] == ["GET"]


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("audio,configured", [(200, True), (401, False)])
def test_a_model_list_that_refuses_the_key_is_settled_by_audio(status, audio, configured):
    """A list behind other rights, or none at all, refuses no start by itself: audio decides, once."""
    with _ProbeServer({"/v1/models": status, _STT_PATH: audio}) as srv:
        row = cp.capability_health(_discovery_env(srv.base))["stt"]
        assert (row["state"] == cp.CONFIGURED) is configured and row["probe"]["ok"] is configured
        assert [method for method, _, _ in srv.requests] == ["GET", "POST"]


@pytest.mark.parametrize("status", [500, 502, 503])
def test_an_audio_server_error_is_unreachable_and_refuses_no_bot(status):
    """A service that answers with a fault of its own is not healthy, and may be back before the next bot asks."""
    with _ProbeServer({_STT_PATH: status}) as srv:
        env = _discovery_env(srv.base)
        del env["TRANSCRIPTION_HEALTH_PROBE"]
        row = cp.capability_health(env)["stt"]
        assert row["state"] == cp.MISCONFIGURED
        assert (row["probe"]["kind"], row["probe"]["status"]) == ("unreachable", status)
        assert "unreachable" not in cp.START_REFUSING_KINDS
        assert b"RIFF" in srv.audio


# ── #1730: the probe asks for the model the bot will ask for ─────────────────────────────────────


class _ValidatingBackend:
    """A model-validating OpenAI-compatible backend (DeepInfra, Groq, vLLM): 200 for the model it
    serves, 404 model_not_found for any other — the status that reads as invalid_endpoint."""

    def __init__(self, served: str):
        self.served = served.encode()
        self.models: list = []

    def __enter__(self):
        import http.server
        import re
        import threading

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                m = re.search(rb'name="model"\r\n\r\n([^\r\n]*)\r\n', body)
                model = m.group(1) if m else b""
                outer.models.append(model.decode())
                self.send_response(200 if model == outer.served else 404)
                self.end_headers()

            def log_message(self, *a):
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def test_stt_probe_reads_its_model_from_transcription_model():
    http_spec = _stt_probe_spec()["http"]
    assert http_spec.get("payload_model_key") == "TRANSCRIPTION_MODEL"
    declared = {k["key"] for k in cp.declaration["keys"]}
    assert "TRANSCRIPTION_MODEL" in declared


def test_probe_greens_a_validating_backend_when_the_model_is_configured():
    """The bot sends TRANSCRIPTION_MODEL; so must the probe — or a backend on which every bot
    transcribes probes invalid_endpoint and every spawn is refused."""
    with _ValidatingBackend("openai/whisper-large-v3") as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "t",
               "TRANSCRIPTION_MODEL": "openai/whisper-large-v3"}
        result = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
    assert result == {"ok": True, "status": 200}
    assert srv.models == ["openai/whisper-large-v3"]


def test_probe_without_a_model_asks_for_whisper_1_and_reds_a_validating_backend():
    """Negative control: unset TRANSCRIPTION_MODEL means the bot sends whisper-1 — a backend that
    does not serve it cannot transcribe a single chunk, and the probe must still say so."""
    with _ValidatingBackend("openai/whisper-large-v3") as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "t",
               "TRANSCRIPTION_MODEL": ""}
        result = probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)
    assert result["ok"] is False and result["kind"] == "invalid_endpoint"
    assert srv.models == ["whisper-1"]


def test_the_probe_names_itself():
    """A bot filter in front of an endpoint answers urllib's default agent 403 before it reads the
    token; that verdict is a configuration fault, and launches are refused on a token that works."""
    with _ProbeServer(routes={_STT_PATH: 200}) as srv:
        env = {"TRANSCRIPTION_SERVICE_URL": srv.base, "TRANSCRIPTION_SERVICE_TOKEN": "tok"}
        assert probes._http_probe(_stt_probe_spec()["http"], env, timeout=5)["ok"] is True
    assert srv.agents == [probes.PROBE_USER_AGENT]
    assert "urllib" not in probes.PROBE_USER_AGENT.lower()
