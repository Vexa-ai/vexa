"""Settings → Models "Test" buttons — the on-demand credential tests (control_plane.config_test).

Grades the exact failure modes observed live on 2026-07-09: stale Keychain export (expired
subscription file), zero-balance external transcription token (402 per segment), rejected
token, unreachable backend, and the happy paths.
"""
import json

import pytest

from control_plane import config_test as ct


@pytest.fixture(autouse=True)
def _allow_the_fixture_gateways(monkeypatch):
    """The endpoint the Test button probes now passes the SAME operator allow-list the dispatch
    applies (F84) — a button that greens a host the turn refuses is the "certifies a config the
    turn will not use" defect. These fixtures' hosts are allow-listed explicitly, which is also how
    an operator enables their own gateway."""
    monkeypatch.setenv("VEXA_MODEL_BASE_URL_ALLOW",
                       "gw.example,gw,transcription.vexa.ai,api.openai.com,t.vexa.ai,t,x")


# ── subscription file ─────────────────────────────────────────────────────────────────────────

def _write_creds(tmp_path, expires_ms):
    p = tmp_path / "creds.json"
    p.write_text(json.dumps({"claudeAiOauth": {"expiresAt": expires_ms}}))
    return str(p)


def test_subscription_missing_file(tmp_path):
    out = ct.test_subscription_credentials(str(tmp_path / "absent"))
    assert not out["ok"] and "HOST_CLAUDE_CREDENTIALS" in out["summary"]


def test_subscription_expired_carries_remedy(tmp_path):
    out = ct.test_subscription_credentials(_write_creds(tmp_path, 1_000_000), now=2_000.0)
    assert not out["ok"] and out.get("expired") is True
    assert ct.KEYCHAIN_REFRESH in out["summary"]  # the fix ships WITH the failure


def test_subscription_valid_reports_hours_left(tmp_path):
    out = ct.test_subscription_credentials(_write_creds(tmp_path, 10 * 3600 * 1000), now=0.0)
    assert out["ok"] and out["expires_in_hours"] == 10.0


def test_subscription_garbage_file(tmp_path):
    p = tmp_path / "creds.json"
    p.write_text("not json")
    out = ct.test_subscription_credentials(str(p))
    assert not out["ok"] and ct.KEYCHAIN_REFRESH in out["summary"]


def test_subscription_resolves_the_mount_per_call_not_at_import(tmp_path, monkeypatch):
    """The 32h dogfood outage (2026-08-31): the path was a module constant bound into a DEFAULT
    ARGUMENT, so it was decided once at import — and under the old single-FILE bind that also
    pinned an inode. The claude CLI refreshes a token by rename(2)-ing a NEW inode over
    .credentials.json, so this surface went on grading a token that no longer existed. Called with
    no argument it must re-resolve, and it must see the replacement."""
    from shared import host_claude as hc

    d = tmp_path / "host-claude"
    d.mkdir()
    monkeypatch.setattr(hc, "CREDENTIALS_DIR_MOUNT", str(d))
    monkeypatch.setattr(hc, "LEGACY_CREDENTIALS_MOUNT", str(tmp_path / "absent"))
    creds = d / hc.CREDENTIALS_FILENAME

    creds.write_text(json.dumps({"claudeAiOauth": {"expiresAt": 1_000_000}}))
    expired = ct.test_subscription_credentials(now=2_000.0)
    assert not expired["ok"] and expired.get("expired") is True

    # the refresh, exactly as the CLI performs it — a new inode moved over the old name
    tmp = d / ".credentials.json.tmp"
    tmp.write_text(json.dumps({"claudeAiOauth": {"expiresAt": 9 * 3600 * 1000}}))
    tmp.rename(creds)

    refreshed = ct.test_subscription_credentials(now=0.0)
    assert refreshed["ok"] and refreshed["expires_in_hours"] == 9.0, (
        "a token refreshed on the host must be visible WITHOUT recreating the container"
    )


# ── custom endpoint ───────────────────────────────────────────────────────────────────────────

def test_custom_endpoint_auth_failure():
    out = ct.test_custom_endpoint("https://gw.example", "bad-key", "m1",
                                  post=lambda u, p, h: (401, "{}"))
    assert not out["ok"] and "Authentication FAILED" in out["summary"]


def test_custom_endpoint_ok_anthropic_dialect():
    calls = []
    def post(url, payload, headers):
        calls.append(url)
        return 200, "{}"
    out = ct.test_custom_endpoint("https://gw.example/", "k", "m1", post=post)
    assert out["ok"] and calls == ["https://gw.example/v1/messages"]


def test_custom_endpoint_falls_back_to_openai_dialect():
    def post(url, payload, headers):
        return (404, "") if url.endswith("/v1/messages") else (200, "{}")
    out = ct.test_custom_endpoint("https://gw.example", "k", "m1", post=post)
    assert out["ok"]


def test_custom_endpoint_unreachable():
    def post(url, payload, headers):
        raise OSError("connection refused")
    out = ct.test_custom_endpoint("https://gw.example", "k", "m1", post=post)
    assert not out["ok"] and "unreachable" in out["summary"]


def test_run_models_test_routes_custom_vs_subscription(tmp_path):
    out = ct.run_models_test({"mode": "custom", "base_url": "https://gw", "api_key": "k",
                              "model": "m1"},
                             env={}, post=lambda u, p, h: (200, "{}"))
    assert out["mode"] == "custom" and out["ok"]
    out = ct.run_models_test({}, env={}, creds_path=str(tmp_path / "absent"))
    assert out["mode"] == "subscription" and not out["ok"]
    # secrets never echo in provenance
    out = ct.run_models_test({"mode": "custom", "base_url": "https://gw", "api_key": "SECRET",
                              "model": "m1"},
                             env={}, post=lambda u, p, h: (200, "{}"))
    assert "api_key" not in out["config"] and "SECRET" not in json.dumps(out)


# ── transcription backend ─────────────────────────────────────────────────────────────────────

def _balance(email, minutes):
    return 200, json.dumps({"email": email, "balance_minutes": minutes})


# The 2026-07-19 recurrence, as a permanent pair: two tokens, both reporting balance 0.0 —
# one exhausted (every request 402s), one billing-exempt (transcribes fine). NO balance
# threshold and NO account name can tell them apart; only the endpoint's answer to real audio
# can. Neither row names any specific account: identity must never be the oracle.

def test_transcription_exhausted_token_fails_loud_despite_valid_auth():
    out = ct.run_transcription_test(
        "https://transcription.vexa.ai", "tok", "settings",
        get=lambda u, h: _balance("someone@gmail.com", 0.0),
        probe=lambda e, t, m: (402, '{"detail":"Insufficient balance"}'))
    assert not out["ok"] and "402" in out["summary"] and out["source"] == "settings"
    assert "NO transcript" in out["summary"], "the verdict must name the consequence"


def test_transcription_zero_balance_but_transcribing_token_is_green():
    """A billing-exempt account reports 0.0 minutes and transcribes perfectly — the round-trip
    must green it where a balance threshold would condemn it."""
    out = ct.run_transcription_test(
        "https://transcription.vexa.ai", "tok", "env",
        get=lambda u, h: _balance("svc-account@example.com", 0.0),
        probe=lambda e, t, m: (200, '{"text":"probe"}'))
    assert out["ok"], "zero balance alone must never fail a token that transcribes"
    assert "svc-account@example.com" in out["summary"]


def test_transcription_funded_external_ok():
    out = ct.run_transcription_test(
        "https://transcription.vexa.ai", "tok", "env",
        get=lambda u, h: _balance("someone@gmail.com", 42.5),
        probe=lambda e, t, m: (200, '{"text":"probe"}'))
    assert out["ok"] and "someone@gmail.com" in out["summary"]


def test_transcription_rejected_token():
    out = ct.run_transcription_test("https://x", "bad", "env", get=lambda u, h: (403, ""),
                                    probe=lambda e, t, m: (403, ""))
    assert not out["ok"] and "REJECTED" in out["summary"]


def test_transcription_backend_5xx_is_red():
    out = ct.run_transcription_test("https://t", "tok", "env", get=lambda u, h: (404, ""),
                                    probe=lambda e, t, m: (503, ""))
    assert not out["ok"] and "503" in out["summary"]


def test_transcription_strips_v1_path_for_balance_probe():
    seen = []
    def get(url, headers):
        seen.append(url)
        return _balance("someone@example.com", 5.0)
    ct.run_transcription_test("https://t.vexa.ai/v1/audio/transcriptions", "tok", "env", get=get,
                              probe=lambda e, t, m: (200, "{}"))
    assert seen == ["https://t.vexa.ai/balance"]


def test_transcription_no_backend_and_no_token():
    out = ct.run_transcription_test("", "", "env")
    assert not out["ok"] and "No transcription backend" in out["summary"]
    out = ct.run_transcription_test("https://t", "", "env")
    assert not out["ok"] and "NO token" in out["summary"]


def test_transcription_unreachable():
    def boom(endpoint, token, model):
        raise OSError("timeout")
    out = ct.run_transcription_test("https://t", "tok", "env", get=lambda u, h: (404, ""),
                                    probe=boom)
    assert not out["ok"] and "unreachable" in out["summary"]


def test_transcription_balance_failure_never_blocks_the_verdict():
    """/balance is a courtesy account lookup, never the oracle — a gateway without it (or one
    that errors) must not stop the round-trip from grading the backend."""
    def boom(url, headers):
        raise OSError("no /balance here")
    out = ct.run_transcription_test("https://t", "tok", "env", get=boom,
                                    probe=lambda e, t, m: (200, "{}"))
    assert out["ok"]


# ── C2 (#511): a non-Vexa backend is graded by the endpoint BOTS use, never "reachable" ──────────
# No /balance means "not a Vexa gateway", which is not a verdict on the operator's question. The
# round-trip runs the bot's own first-chunk request (same probe body as the boot preflight), so
# the wizard's green means "a bot will transcribe" on ANY OpenAI-compatible endpoint.

_NO_BALANCE = lambda u, h: (404, "")  # noqa: E731 — the non-Vexa signature, reused by every row


def test_transcription_openai_wrong_key_is_red():
    """A1/A2: a rejected key on an OpenAI-compatible endpoint is RED at the click — it used to
    return green-unverified and fail mid-meeting."""
    out = ct.run_transcription_test("https://api.openai.com", "sk-wrong", "settings",
                                    get=_NO_BALANCE, probe=lambda e, t, m: (401, ""))
    assert not out["ok"], "a rejected key must never test green"
    assert "REJECTED" in out["summary"] and out["status"] == 401
    assert out.get("unverified") is None, "there is no longer an unverified green"


def test_transcription_openai_good_key_is_green_and_names_the_endpoint():
    out = ct.run_transcription_test("https://api.openai.com", "sk-good", "settings",
                                    get=_NO_BALANCE, probe=lambda e, t, m: (200, '{"text":""}'))
    assert out["ok"]
    assert "/v1/audio/transcriptions" in out["summary"]


def test_transcription_openai_wrong_url_is_red():
    out = ct.run_transcription_test("https://api.openai.com/wrong", "sk-good", "env",
                                    get=_NO_BALANCE, probe=lambda e, t, m: (404, ""))
    assert not out["ok"] and "URL shape" in out["summary"]


def test_transcription_probe_hits_the_transcriptions_path_once():
    """C4 (A5) at this consumer: base URL and full-path URL must hit the SAME endpoint once with
    the configured token (the /balance lookup's X-API-Key is Vexa-gateway-only)."""
    for configured in ("https://api.openai.com", "https://api.openai.com/v1/audio/transcriptions"):
        seen = []
        def probe(endpoint, token, model):
            seen.append((endpoint, token))
            return 200, "{}"
        out = ct.run_transcription_test(configured, "sk-good", "env", get=_NO_BALANCE, probe=probe)
        assert out["ok"], f"{configured} must verify green"
        assert seen == [("https://api.openai.com/v1/audio/transcriptions", "sk-good")], (
            f"{configured} → {seen}"
        )


def test_custom_endpoint_requires_a_model_and_guesses_no_vendor():
    """MODEL-AGNOSTIC: with no model named, say so — never ping someone else's endpoint with a
    guessed vendor model name (a Qwen server answering "model not found: claude-…" reads as a
    broken endpoint when the real fault is an unset field)."""
    called: list = []

    def post(url, payload, headers):
        called.append(url)
        return (200, "{}")

    out = ct.test_custom_endpoint("https://gw.example", "k", "", post=post)
    assert not out["ok"]
    assert "no model set" in out["summary"]
    assert called == [], "must not call the endpoint at all without a model"


def test_base_url_already_carrying_v1_is_not_doubled():
    """Both spellings of a base URL are common; appending a second /v1 produced /v1/v1/... — a 404
    that reads as a broken endpoint when the configuration was correct."""
    seen: list = []

    def post(url, payload, headers):
        seen.append(url)
        return (404, "") if url.endswith("/v1/messages") else (200, "{}")

    out = ct.test_custom_endpoint("https://gw.example/v1", "k", "m1", post=post)
    assert out["ok"]
    assert all("/v1/v1/" not in u for u in seen), seen


def test_transcription_probe_carries_a_fresh_idempotency_key():
    """The hosted transcription API answers 400 without an `Idempotency-Key` of 1..255
    characters — before it prices the audio — so the Test button's real request must carry one,
    fresh per click, exactly as the boot preflight does."""
    import http.server
    import threading

    keys = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — BaseHTTPRequestHandler's interface
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            keys.append(self.headers.get("Idempotency-Key"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"text": "ok"}')

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/v1/audio/transcriptions"
        assert ct._transcribe_probe(endpoint, "tok", "")[0] == 200
        assert ct._transcribe_probe(endpoint, "tok", "")[0] == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert all(k and 1 <= len(k) <= 255 for k in keys), f"probe must send a valid key, got {keys}"
    assert keys[0] != keys[1], f"two Test clicks must not share a key, got {keys}"


# ── the client the probes say they are ────────────────────────────────────────────────────────

def test_every_probe_names_itself():
    """A bot filter answers urllib's default agent 403 before it reads the key, which the button
    would then show as a rejected key."""
    import http.server
    import threading

    from control_plane.config_preflight import PROBE_USER_AGENT

    agents = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            agents.append(self.headers.get("User-Agent"))
            self.send_response(200)
            self.end_headers()

        do_GET = do_POST = _answer

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert ct._post(base, {}, {})[0] == 200
        assert ct._get(base, {})[0] == 200
        assert ct._transcribe_probe(base, "tok", "")[0] == 200
    finally:
        server.shutdown()
        server.server_close()
    assert agents == [PROBE_USER_AGENT] * 3
