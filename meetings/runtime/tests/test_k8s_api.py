"""The K8sBackend's four API calls, without kubectl: the HTTPS request each one makes (path, method,
body, query, the ServiceAccount's token and CA) and what it does with each answer. The transport
(``requests``) is faked; tests/k8s_fake.py fakes the API server one level up for the lifecycle tests."""
from __future__ import annotations

import logging

import pytest
import requests
from k8s_fake import FakeApi

from vexa_runtime.backends.k8s import backend as k8s_backend
from vexa_runtime.backends.k8s import api_server
from vexa_runtime.backends.k8s.api_server import ApiError
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.profiles.runnable import Runnable


class _Resp:
    def __init__(self, status: int, body=None, text_only: bool = False):
        self.status_code, self._body, self._text_only = status, body, text_only

    def json(self):
        if self._text_only:
            raise ValueError("not JSON")
        return self._body


@pytest.fixture
def sa(tmp_path, monkeypatch):
    """A mounted ServiceAccount (token, CA, namespace) and the kubernetes Service env of a Pod."""
    (tmp_path / "token").write_text("tok-1\n")
    (tmp_path / "ca.crt").write_text("-----BEGIN CERTIFICATE-----\n")
    (tmp_path / "namespace").write_text("vexa-ns\n")
    monkeypatch.setattr(api_server, "SA_DIR", str(tmp_path))
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    monkeypatch.setenv("KUBERNETES_SERVICE_PORT", "443")
    return tmp_path


@pytest.fixture
def wire(monkeypatch):
    """Capture every HTTPS request; answer from a queue (default 200 {})."""
    sent, answers = [], []

    def request(session, method, url, **kw):
        sent.append({"method": method, "url": url, "trust_env": session.trust_env, **kw})
        a = answers.pop(0) if answers else _Resp(200, {})
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(requests.Session, "request", request)
    return sent, answers


# ── the transport: one HTTPS call under the ServiceAccount ──────────────────────────────────────

def test_a_call_goes_to_the_api_server_with_the_service_accounts_token_and_ca(sa, wire):
    sent, answers = wire
    answers.append(_Resp(200, {"kind": "Pod"}))
    assert api_server.call("GET", "/api/v1/namespaces/n/pods/p", params={"labelSelector": "a=b"}) == (200, {"kind": "Pod"})
    (r,) = sent
    assert r["method"] == "GET" and r["url"] == "https://10.96.0.1:443/api/v1/namespaces/n/pods/p"
    assert r["headers"]["Authorization"] == "Bearer tok-1"
    assert r["verify"] == str(sa / "ca.crt")               # the cluster CA, never verify=False
    assert r["timeout"] == api_server.API_TIMEOUT_S and r["params"] == {"labelSelector": "a=b"}


def test_the_token_is_read_for_every_call(sa, wire):
    """The kubelet rotates a projected token: a call never reuses one it read before."""
    sent, _ = wire
    api_server.call("GET", "/x")
    (sa / "token").write_text("tok-2")
    api_server.call("GET", "/x")
    assert [r["headers"]["Authorization"] for r in sent] == ["Bearer tok-1", "Bearer tok-2"]


def test_an_ipv6_service_host_is_bracketed(sa, wire, monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "fd00::1")
    api_server.call("GET", "/x")
    assert wire[0][0]["url"] == "https://[fd00::1]:443/x"


def test_outside_a_cluster_the_call_refuses_by_name(sa, wire, monkeypatch):
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST")
    with pytest.raises(RuntimeError, match="KUBERNETES_SERVICE_HOST is unset"):
        api_server.call("GET", "/x")
    assert wire[0] == []


def test_a_call_with_no_answer_raises_and_a_body_that_is_not_json_is_empty(sa, wire):
    _, answers = wire
    answers.append(requests.ConnectionError("refused"))
    with pytest.raises(RuntimeError, match="k8s API GET /x: refused"):
        api_server.call("GET", "/x")
    answers.append(_Resp(503, text_only=True))
    assert api_server.call("GET", "/x") == (503, {})


def test_the_environment_cannot_reroute_the_call_or_replace_the_token(sa, wire, monkeypatch, tmp_path):
    """HTTPS_PROXY, a ~/.netrc and REQUESTS_CA_BUNDLE are ignored: the Session does not trust the env."""
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/tmp/other-ca.pem")
    (tmp_path / ".netrc").write_text("machine 10.96.0.1 login x password stolen\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    api_server.call("GET", "/x")
    (r,) = wire[0]
    assert r["trust_env"] is False and "proxies" not in r
    assert r["headers"]["Authorization"] == "Bearer tok-1" and r["verify"] == str(sa / "ca.crt")


def test_with_no_namespace_anywhere_the_backend_refuses_by_name(sa, wire):
    (sa / "namespace").unlink()
    with pytest.raises(RuntimeError, match="no namespace given"):
        K8sBackend()._pod("p")
    (sa / "namespace").write_text("  \n")
    with pytest.raises(RuntimeError, match="is empty"):
        K8sBackend().start("mtg-1", Runnable(image="img"), {})
    assert wire[0] == []


def test_the_namespace_is_the_given_one_else_the_pods_own(sa, wire):
    K8sBackend(namespace="given")._pod("p")
    K8sBackend()._pod("p")
    assert [r["url"].split("/pods/")[0].rsplit("/", 1)[1] for r in wire[0]] == ["given", "vexa-ns"]


# ── verb create: a Pod, and its env Secret owned by it ──────────────────────────────────────────

def test_create_posts_the_pod_then_its_secret_owned_by_the_pods_uid(monkeypatch):
    api = FakeApi(uid="u-1").install(monkeypatch)
    h = K8sBackend(namespace="ns").start("mtg-1", Runnable(image="img"), {"SOME_TOKEN": "t"})
    (pod_call, secret_call) = [c for c in api.calls if c[0] == "POST"]
    assert pod_call[1] == "/api/v1/namespaces/ns/pods" and pod_call[3]["metadata"]["name"] == h._impl
    assert secret_call[1] == "/api/v1/namespaces/ns/secrets"
    (secret,) = api.secrets
    assert secret["stringData"] == {"SOME_TOKEN": "t"}
    assert secret["metadata"]["ownerReferences"] == [{"apiVersion": "v1", "kind": "Pod", "name": h._impl, "uid": "u-1"}]


def test_create_with_no_secret_env_posts_only_the_pod(monkeypatch):
    api = FakeApi().install(monkeypatch)
    K8sBackend(namespace="ns").start("mtg-1", Runnable(image="img"), {})
    assert [(c[0], c[1]) for c in api.calls] == [("POST", "/api/v1/namespaces/ns/pods")] and not api.secrets


def test_create_refused_raises_the_api_servers_reason(monkeypatch):
    FakeApi(fail={("POST", "pods"): (403, "Forbidden")}).install(monkeypatch)
    with pytest.raises(ApiError, match="403 Forbidden") as e:
        K8sBackend(namespace="ns").start("mtg-1", Runnable(image="img"), {})
    assert e.value.status == 403 and e.value.reason == "Forbidden"


def test_create_on_a_taken_name_is_answered_409_and_reads_the_pod(monkeypatch):
    api = FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns", instance="rel")
    first = be.start("mtg-1", Runnable(image="img"), {})
    api.pods[first._impl]["status"] = {"phase": "Running"}
    again = be.start("mtg-1", Runnable(image="img"), {})
    assert again._impl == first._impl and len(api.submitted) == 2 and len(api.pods) == 1
    assert [c[0] for c in api.calls] == ["POST", "POST", "GET"]


# ── verb get: one Pod ───────────────────────────────────────────────────────────────────────────

def test_get_answers_the_pod_and_none_when_it_is_not_there(monkeypatch):
    api = FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns")
    h = be.start("mtg-1", Runnable(image="img"), {})
    assert be._pod(h._impl)["metadata"]["name"] == h._impl
    assert be.find("mtg-1")._impl == h._impl
    assert be._pod("nope") is None and be.find("nope") is None
    assert ("GET", f"/api/v1/namespaces/ns/pods/{h._impl}") in [c[:2] for c in api.calls]


def test_get_refused_or_failing_is_none_and_logged_but_404_is_quiet(monkeypatch, caplog):
    api = FakeApi(fail={("GET", "pods"): (503, "ServiceUnavailable")}).install(monkeypatch)
    be = K8sBackend(namespace="ns")
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        assert be._pod("p") is None
    assert "503 ServiceUnavailable" in caplog.text
    caplog.clear()
    del api.fail[("GET", "pods")]
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        assert be._pod("p") is None
    assert caplog.text == ""


def test_get_with_no_answer_is_none_and_logged(monkeypatch, caplog):
    def broken(method, path, **kw):
        raise RuntimeError("k8s API GET: timed out")
    monkeypatch.setattr(api_server, "call", broken)
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        assert K8sBackend(namespace="ns")._pod("p") is None
    assert "timed out" in caplog.text


# ── verb list: Pods by label ────────────────────────────────────────────────────────────────────

def test_list_asks_by_label_selector_and_reads_the_items(monkeypatch):
    api = FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns", instance="rel")
    be.start("mtg-1", Runnable(image="img"), {})
    found = be.list_workload_containers()
    assert [w["workload_id"] for w in found] == ["mtg-1"] and found[0]["running"] is True
    lists = [c for c in api.calls if c[0] == "GET" and c[2]]
    assert [c[1] for c in lists] == ["/api/v1/namespaces/ns/pods"] * 2
    assert api.selectors == ["runtime.managed=true,runtime.instance=rel", "runtime.managed=true,!runtime.instance"]


def test_list_refused_is_empty_never_a_crash(monkeypatch):
    FakeApi(fail={("GET", "pods"): (403, "Forbidden")}).install(monkeypatch)
    assert K8sBackend(namespace="ns").list_workload_containers() == []


def test_running_list_tells_a_refusal_from_no_pod(monkeypatch):
    FakeApi().install(monkeypatch)
    assert K8sBackend(namespace="ns").list_workload_containers(running_only=True) == []
    FakeApi(fail={("GET", "pods"): (403, "Forbidden")}).install(monkeypatch)
    assert K8sBackend(namespace="ns").list_workload_containers(running_only=True) is None


class _Clock:
    """A monotonic clock that each call to the API server moves on by ``spent`` seconds."""

    def __init__(self, api, spent: float):
        self.now, self.api, self.spent = 100.0, api, spent
        self.calls = 0

    def monotonic(self) -> float:
        self.now += self.spent * (len(self.api.calls) - self.calls)
        self.calls = len(self.api.calls)
        return self.now


def test_a_running_list_with_a_timeout_bounds_the_whole_listing(monkeypatch):
    api = FakeApi().install(monkeypatch)
    monkeypatch.setattr(k8s_backend, "time", _Clock(api, 2.0))
    K8sBackend(namespace="ns").list_workload_containers(running_only=True, timeout_s=3.0)
    K8sBackend(namespace="ns").list_workload_containers()
    assert api.timeouts == [3.0, 1.0, None, None]


def test_a_running_list_that_runs_out_of_its_time_did_not_answer(monkeypatch):
    api = FakeApi().install(monkeypatch)
    monkeypatch.setattr(k8s_backend, "time", _Clock(api, 3.0))
    assert K8sBackend(namespace="ns").list_workload_containers(running_only=True, timeout_s=3.0) is None
    assert api.timeouts == [3.0]


# ── verb delete: graceful, forced, after an exit ────────────────────────────────────────────────

def test_terminate_deletes_with_the_stop_grace_and_kill_and_cleanup_with_zero(monkeypatch):
    api = FakeApi().install(monkeypatch)
    monkeypatch.setattr(k8s_backend, "stop_grace_sec", lambda: 25)
    be = K8sBackend(namespace="ns")
    for verb in ("terminate", "kill", "cleanup"):
        h = be.start(f"w-{verb}", Runnable(image="img"), {})
        getattr(be, verb)(h)
        assert h._impl not in api.pods
    grace = [(body or {}).get("gracePeriodSeconds") for _, body in api.deletes]
    assert grace == [25, 0, 0]
    assert all(body["kind"] == "DeleteOptions" for _, body in api.deletes)


def test_an_api_outage_is_an_unknown_state_never_an_exit(monkeypatch, caplog):
    """A 5xx or no answer while polling says nothing about the Pod: exit_code is None (still
    running, asked again), never 0; only a 404 is gone."""
    api = FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns")
    h = be.start("mtg-1", Runnable(image="img"), {})
    api.fail[("GET", "pods")] = (503, "ServiceUnavailable")
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        assert be.exit_code(h) is None
    assert "503 ServiceUnavailable" in caplog.text and h._impl in api.pods and not api.deletes

    def no_answer(method, path, **kw):
        raise RuntimeError("k8s API GET: timed out")
    monkeypatch.setattr(api_server, "call", no_answer)
    assert be.exit_code(h) is None
    api.install(monkeypatch)
    del api.fail[("GET", "pods")]
    api.pods.pop(h._impl)
    assert be.exit_code(h) not in (None, 0)              # gone, and no exit was seen: not a clean one


def test_an_observed_exit_deletes_the_pod_with_its_own_grace(monkeypatch):
    api = FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns")
    h = be.start("mtg-1", Runnable(image="img"), {})
    api.pods[h._impl]["status"] = {"phase": "Succeeded"}
    assert be.exit_code(h) == 0
    assert api.deletes == [(h._impl, None)] and not api.pods


def test_delete_of_a_gone_pod_is_quiet_and_a_refused_one_is_logged_not_raised(monkeypatch, caplog):
    FakeApi().install(monkeypatch)
    be = K8sBackend(namespace="ns")
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        be._delete_pod("gone")
    assert caplog.text == ""
    FakeApi(fail={("DELETE", "pods"): (500, "InternalError")}).install(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="vexa_runtime.k8s"):
        be._delete_pod("p", grace_sec=0)
    assert "500 InternalError" in caplog.text


def test_a_secret_refused_after_its_pod_deletes_the_pod(monkeypatch):
    api = FakeApi(fail={("POST", "secrets"): (403, "Forbidden")}).install(monkeypatch)
    with pytest.raises(ApiError):
        K8sBackend(namespace="ns").start("mtg-1", Runnable(image="img"), {"SOME_TOKEN": "t"})
    assert not api.pods and len(api.deletes) == 1
