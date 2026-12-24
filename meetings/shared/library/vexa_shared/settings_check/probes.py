"""One cheap live check that a setting really works: an authenticated call, or a credentials file read."""
from __future__ import annotations

import json
import os
import stat
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Mapping

#: Probe-failure kinds that mean the CONFIGURATION is wrong (true until an operator changes a
#: value), as opposed to the endpoint merely being down. A request path may refuse on these.
CONFIG_FAULT_KINDS = frozenset({"unauthorized", "invalid_endpoint", "exhausted"})

#: A ~1s 16 kHz mono WAV of a quiet tone — the smallest body that is unambiguously *audio*, so a
#: metered backend must price it and answer 200 or 402 rather than rejecting it unparsed.
_PROBE_WAV_SECONDS = 1
_PROBE_WAV_RATE = 16000

#: The client the probe says it is. An endpoint behind a bot filter can refuse urllib's default agent
#: with a 403 of its own, before the token is read, and that would report a good token as rejected.
PROBE_USER_AGENT = "vexa-config-preflight/1"


def probe_url(base: str, path: str) -> str:
    """Join a configured base URL to the probe's declared path, accepting BOTH accepted shapes:
    a bare base (``https://api.openai.com``) and a full endpoint URL that already carries the path
    (``https://api.openai.com/v1/audio/transcriptions``). Appending blindly would double-path the
    latter into a 404 — the same URL that works in a meeting. This is the ONE rule, shared with the
    bot's client (``whisper/src/transcription-client.ts``)."""
    base = (base or "").strip().rstrip("/")
    if not path:
        return base
    if base.endswith(path):
        return base
    # A base that already carries the /v1 prefix (e.g. https://api.groq.com/openai/v1)
    # would double-path into /v1/v1/... — strip the overlap before appending.
    overlap = "/v1"
    if base.endswith(overlap) and path.startswith(overlap + "/"):
        return base + path[len(overlap):]
    return base + path


def audio_probe_body(model: str = "whisper-1") -> tuple:
    """The audio round-trip's (content_type, body) — the ONE definition of "ask the STT backend the
    real question", shared with every service that tests a person's own endpoint, exactly as
    ``probe_url`` shares the URL rule. Both must ask identically, or one passes what the other
    refuses."""
    return _multipart({"model": model, "response_format": "json"}, "probe.wav", _probe_wav())


#: The header that names one transcription request. The hosted transcription API refuses (400) a
#: request without one of 1..255 characters — before it prices the audio — so an audio probe that
#: omits it can never see the 402 it exists to catch.
IDEMPOTENCY_HEADER = "Idempotency-Key"


def new_idempotency_key() -> str:
    """A fresh key for one probe: every probe is its own request, never a retry of an earlier one."""
    return str(uuid.uuid4())


def _probe_wav() -> bytes:
    """Build the probe's WAV in memory (standard library only)."""
    import math
    import struct

    frames = b"".join(
        struct.pack("<h", int(6000 * math.sin(i * 0.06)))
        for i in range(_PROBE_WAV_RATE * _PROBE_WAV_SECONDS)
    )
    data_len = len(frames)
    byte_rate = _PROBE_WAV_RATE * 2
    return (
        b"RIFF" + struct.pack("<I", 36 + data_len) + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, _PROBE_WAV_RATE, byte_rate, 2, 16)
        + b"data" + struct.pack("<I", data_len) + frames
    )


def _multipart(fields: Mapping[str, str], filename: str, payload: bytes) -> tuple:
    """Encode one file + simple fields as multipart/form-data (urllib has no encoder).
    Returns (content_type, body)."""
    boundary = "----ConfigV1Probe0dcb1f7a"
    out = bytearray()
    for k, v in fields.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
    out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"{filename}\"\r\nContent-Type: audio/wav\r\n\r\n").encode()
    out += payload + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return f"multipart/form-data; boundary={boundary}", bytes(out)


def _shown(url: str) -> str:
    """What a reason may show of an address: scheme, host and path. A login or a key can stand in the rest."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


#: As often as the bot follows a redirect of one request.
MAX_REDIRECTS = 20


class _Redirected(Exception):
    """The endpoint answered with a redirect that is not followed. The text says why, for the reason."""


def _place(parts: urllib.parse.SplitResult) -> tuple:
    """Scheme, host and port of an address; the usual port is the same as none."""
    return parts.scheme, parts.hostname, parts.port or {"http": 80, "https": 443}.get(parts.scheme)


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Follows a redirect of the audio exactly where the bot does, so that the check passes only where a meeting's
    audio would. The bot repeats a 307 or 308 with the same body and headers, at most 20 times, when the next
    address has the same scheme, host and port, or goes from http to https on the same host with the usual port on
    both sides; that second kind loses the key (`Authorization`). Another host, another port, and a 301, 302 or 303
    are not followed and fail. A proxy's own key is never repeated: the proxy of the next request, if there is
    one, is given it anew. urllib itself would not repeat a body."""

    max_redirections = max_repeats = MAX_REDIRECTS + 1      # the count below is the one that ends it

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if sum(getattr(req, "redirect_dict", {}).values()) >= MAX_REDIRECTS:
            raise _Redirected(f"redirects more than {MAX_REDIRECTS} times. Set the address it leads to")
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        upgrade = _place(old) == ("http", new.hostname, 80) and _place(new) == ("https", old.hostname, 443)
        if not (_place(old) == _place(new) or upgrade):
            raise _Redirected("redirects to another host, port or scheme; the key was not sent there. "
                              "Set the address it leads to")
        if code not in (307, 308) and req.get_method() not in ("GET", "HEAD"):
            raise _Redirected(f"redirects (HTTP {code}) in a way that drops the audio. Set the address it leads to")
        dropped = {"proxy-authorization", *(["authorization"] if upgrade else [])}
        kept = {name: value for name, value in req.headers.items() if name.lower() not in dropped}
        return urllib.request.Request(newurl.replace(" ", "%20"), data=req.data, headers=kept,
                                      method=req.get_method(), origin_req_host=req.origin_req_host,
                                      unverifiable=True)


_opener = urllib.request.build_opener(_SameHost)


def _http_probe(spec: dict, env: Mapping[str, str], timeout: float) -> dict:
    """One authenticated request against the configured endpoint.

    The oracle, in order: network failure ⇒ ``unreachable`` · declared ``unauthorized_statuses``
    (401/403) ⇒ ``unauthorized``, the token was rejected · declared ``exhausted_statuses`` (402) ⇒
    ``exhausted``, the token is authentic but cannot buy the work · declared ``invalid_statuses``
    (404 for an OpenAI-compatible transcriptions path) ⇒ ``invalid_endpoint``, the URL shape is
    wrong · a redirect that leads to no answer (another host, a loop, a place that is no web address, a lost key or body) ⇒
    ``redirected``, and so is a refusal by the place a redirect led to, and every answer but a 2xx once a redirect
    from http to https left the key behind: it says nothing of the key · 5xx ⇒ ``unreachable``. Any OTHER status proves reachability + accepted auth ⇒ ok.

    ``discover_model`` (set by ``SettingsCheck`` for a routine refresh under ``model_refresh``) asks
    ``GET /v1/models`` instead: only a 200 that lists that exact model passes.

    ``payload: "audio"`` makes the probe send the REAL thing — a ~1s WAV, the same request shape a
    bot's first chunk makes — because an empty body cannot answer the question. A metered backend
    answers an empty POST 400/422 whether the credential is funded or worthless, so the probe that
    never sends audio greens a token that will 402 on every segment of every meeting. Sending audio
    also makes the verdict independent of WHO the token belongs to: a billing-exempt account and a
    funded one both answer 200, and neither has to be named anywhere. It costs a fraction of a
    minute, so declare a long ``ttl_s`` — usability changes when an operator acts, not by the second.
    The audio asks for the model the consumer will ask for: ``payload_model_key``'s value when set,
    else ``payload_model``. A backend that validates model ids answers a model it does not serve
    with 404, which would otherwise read as ``invalid_endpoint`` for a correctly configured one.

    A failure carries ``kind`` because the classes are NOT interchangeable to a consumer:
    ``unauthorized``/``invalid_endpoint``/``exhausted`` are CONFIGURATION faults, true until an
    operator edits a value or tops up, so a request path may refuse on them; ``redirected`` is shown and refuses
    nothing: it can be a maintenance page, and a bot that is started still records; ``unreachable`` is a
    LIVENESS fault that a restart or a DNS blip produces, so refusing on it would couple this
    service's availability to the endpoint's. All demote the /health row identically — only actors
    that REFUSE need the distinction."""
    base = (env.get(spec["url_key"]) or "").strip().rstrip("/")
    path = spec.get("path") or ""
    expected = spec.get("discover_model")
    url = probe_url(base, path)
    if expected:
        url = probe_url(base.removesuffix(path), "/v1/models")
    body = b""
    content_type = None
    if not expected and spec.get("payload") == "audio":
        model_key = spec.get("payload_model_key")
        model = (env.get(model_key) or "").strip() if model_key else ""
        content_type, body = audio_probe_body(model or spec.get("payload_model") or "whisper-1")
    token = (env.get(spec["auth_key"]) or "").strip() if spec.get("auth_key") else ""
    answered_at = url
    try:
        req = urllib.request.Request(url, data=None if expected else body,
                                     method="GET" if expected else (spec.get("method") or "POST"))
        req.add_header("User-Agent", PROBE_USER_AGENT)
        if content_type:
            req.add_header("Content-Type", content_type)
            req.add_header(IDEMPOTENCY_HEADER, new_idempotency_key())
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with _opener.open(req, timeout=timeout) as r:  # noqa: S310 — declared endpoint
            status, answered_at = int(r.status), r.geturl()
            if expected and status == 200:
                # Only inspect bounded metadata. Never include response bodies in health reports.
                raw = r.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    return {"ok": False, "kind": "unreachable", "reason": "model list too large"}
                data = json.loads(raw)
                models = data.get("data") if isinstance(data, dict) else None
                if not isinstance(models, list) or not any(
                    isinstance(item, dict) and item.get("id") == expected for item in models
                ):
                    return {"ok": False, "status": status, "kind": "unreachable",
                            "reason": "configured model unavailable in model list"}
    except _Redirected as why:
        return {"ok": False, "kind": "redirected", "reason": f"the address {_shown(url)} {why}"}
    except urllib.error.HTTPError as e:
        status, answered_at = int(e.code), e.geturl() or url
    except Exception as e:  # noqa: BLE001 — a probe must never throw past here
        # The error's class only: its text can quote the key or the address (a key with a line break does).
        cause = getattr(e, "reason", None)
        inner = f" ({cause.__class__.__name__})" if isinstance(cause, Exception) else ""
        return {"ok": False, "kind": "unreachable", "reason": f"unreachable: {e.__class__.__name__}{inner}"}
    key_left_behind = token and urllib.parse.urlsplit(url).scheme != urllib.parse.urlsplit(answered_at).scheme
    if key_left_behind and not 200 <= status < 300:
        return {"ok": False, "status": status, "kind": "redirected",
                "reason": f"the address {_shown(url)} redirects to https, where the key is not carried along "
                          f"(HTTP {status}). Set the https address"}
    refusals = {*(spec.get("unauthorized_statuses") or [401, 403]), *(spec.get("exhausted_statuses") or []),
                *(spec.get("invalid_statuses") or [])}
    if answered_at != url and status in refusals:
        return {"ok": False, "status": status, "kind": "redirected",
                "reason": f"the address {_shown(url)} redirects to a place that refuses the request (HTTP {status}). "
                          f"Set the address of the service itself"}
    if status in (spec.get("unauthorized_statuses") or [401, 403]):
        return {"ok": False, "status": status, "kind": "unauthorized",
                "reason": "unauthorized — the configured token was REJECTED by the endpoint"}
    if status in (spec.get("exhausted_statuses") or []):
        return {"ok": False, "status": status, "kind": "exhausted",
                "reason": f"the token is VALID but cannot pay for the work (HTTP {status}) — every "
                          f"transcription will fail and meetings will complete with no transcript; "
                          f"top up the account or configure a token that can transcribe"}
    if status in (spec.get("invalid_statuses") or []):
        return {"ok": False, "status": status, "kind": "invalid_endpoint",
                "reason": f"endpoint path not found ({_shown(url)}) — check the URL shape; some gateways "
                          f"also answer 404 for a rejected credential"}
    if 300 <= status < 400:
        return {"ok": False, "status": status, "kind": "redirected",
                "reason": f"the address {_shown(url)} redirects and no service answers there (HTTP {status}). "
                          f"Set the address of the service itself"}
    if status >= 500:
        return {"ok": False, "status": status, "kind": "unreachable",
                "reason": f"the service answers with a fault of its own (HTTP {status})"}
    if expected and status != 200:
        return {"ok": False, "status": status, "kind": "unreachable",
                "reason": f"model list returned HTTP {status}"}
    return {"ok": True, "status": status}


def _file_probe(spec: dict, env: Mapping[str, str], timeout: float) -> dict:
    """Verify a credentials file AS VISIBLE TO THIS SERVICE (the key's own path, then any declared
    in-container mirror mounts of a docker-HOST path). A directory here is the signature of docker
    bind-mounting a MISSING host path — exactly the 'Not logged in' worker failure, caught early."""
    raw = (env.get(spec["path_key"]) or "").strip()
    if not raw:
        return {"ok": True, "skipped": f"{spec['path_key']} unset — this credential path is not in use"}
    tried = []
    for p in [raw, *(spec.get("fallback_paths") or [])]:
        path = Path(p)
        try:
            try:
                mode = path.stat().st_mode
            except (FileNotFoundError, NotADirectoryError):
                tried.append(f"{p}: not found")
                continue
            if not stat.S_ISREG(mode):
                return {"ok": False, "path": p,
                        "reason": f"{p} is not a regular file — docker bind-mounts a MISSING host path "
                                  f"as a DIRECTORY, so the host file behind {spec['path_key']} is absent"}
            data = json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            # This service runs as an unprivileged uid and the host keeps the file to its owner. The
            # workers that use the credential read it themselves; this service cannot look.
            return {"ok": True, "path": p, "unverified":
                    f"{p}: permission denied to this service (uid {os.getuid()}); not checked here"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "path": p, "reason": f"{p}: unreadable or not JSON ({e.__class__.__name__})"}
        if not data:
            return {"ok": False, "path": p, "reason": f"{p}: empty credentials JSON"}
        return {"ok": True, "path": p}
    return {"ok": False, "reason": "; ".join(tried)}


def run_probe(spec: dict, env: Mapping[str, str]) -> dict:
    """The check the declaration names, run with the settings as they stand."""
    timeout = float(spec.get("timeout_s") or 2)
    kind = spec.get("kind")
    if kind == "http":
        return _http_probe(spec["http"], env, timeout)
    if kind == "file":
        return _file_probe(spec["file"], env, timeout)
    return {"ok": False, "reason": f"unknown probe kind {kind!r}"}
