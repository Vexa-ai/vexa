"""link_hosts.py: the declared hosts are read from the operator's vouched installed record's declares[<key>], validated,
cached, and fail closed; and the reader stays a calendar-links reader (trust note at link_hosts.DECLARATION)."""
import json
import re
from pathlib import Path

import httpx
import pytest

from vexa_broker.google import link_hosts

SRC = Path(link_hosts.__file__).parents[1]
OPERATOR = "22222222-2222-4222-8222-222222222222"
NID = link_hosts.key_id(OPERATOR, "installed:platforms")
INSTALLED = {"kind": "Installed", "package": "Platforms", "version": "1.0.0",
             "declares": {"platforms": {"platforms": [
                 {"key": "a", "hosts": ["example-meet.test"]},
                 {"key": "b", "hosts": ["example-call.test", "us.example-call.test"]}],
                 "other": {"key": "other"}}}}


def reader(tmp_path, node=None, *, status=200, health=None, clock=None, calls=None):
    token = tmp_path / "core.token"
    token.write_text("core-token\n")

    def respond(req):
        if calls is not None:
            calls.append(req.url.path)
        assert req.headers["Authorization"] == "Bearer core-token"
        if req.url.path == "/v1/health":
            return httpx.Response(200, json={"operator": OPERATOR} if health is None else health)
        if status != 200:
            return httpx.Response(status, json={})
        assert req.url.path == "/v1/node/" + NID, "read by the operator's key, never found by search"
        return httpx.Response(200, json=node)
    kw = {"clock": clock} if clock else {}
    return link_hosts.LinkHosts("http://core.test", str(token), transport=httpx.MockTransport(respond), **kw)


def node(body, **over):
    return {"id": NID, "rev": 1, "by": OPERATOR, "at": "x", "can_change": False, "vouched": True, "body": json.dumps(body), **over}


def test_the_key_id_is_the_cores():
    # the same derivation as brain/installer/pkg/wire.py key_id and the Shell shim's nodeId (core_key_id, core/sql/records/ids.sql)
    import hashlib, uuid
    d = bytearray(hashlib.sha256(("4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:%s:installed:platforms" % OPERATOR).encode()).digest()[:16])
    d[6], d[8] = (d[6] & 15) | 128, (d[8] & 63) | 128
    assert NID == str(uuid.UUID(bytes=bytes(d)))


def test_the_hosts_are_the_union_of_every_entry(tmp_path):
    assert reader(tmp_path, node(INSTALLED)).hosts() == ("example-meet.test", "example-call.test", "us.example-call.test")


@pytest.mark.parametrize("bad", [
    {"status": 404},                                                         # not installed yet: fails closed
    {"node": node({k: v for k, v in INSTALLED.items() if k != "declares"})},  # a record with no declares
    {"node": node(dict(INSTALLED, declares={"other": {}}))},                  # no such key
    {"node": node(INSTALLED, vouched=False)},                                # not the operator's
    {"node": node(INSTALLED, ended=True)},
    {"node": node(INSTALLED, by="33333333-3333-4333-8333-333333333333")},  # a lookalike someone else wrote
    {"node": node(dict(INSTALLED, kind="Note"))},
])
def test_not_installed_is_no_hosts(tmp_path, bad):
    assert reader(tmp_path, bad.get("node", node(INSTALLED)), health=bad.get("health"),
                  status=bad.get("status", 200)).hosts() == ()


def test_invalid_hosts_are_left_out_and_at_most_fifty_kept(tmp_path):
    hosts = ["https://x.test", "x.test/p", "x.test:443", "*.x.test", "a..test", "UP.test", "", "a" * 254, 7, "ok.test"]
    value = {"platforms": [{"hosts": hosts}, {"hosts": ["h%d.test" % i for i in range(60)]}]}
    got = reader(tmp_path, node(dict(INSTALLED, declares={"platforms": value}))).hosts()
    assert got[0] == "ok.test" and len(got) == 50 and all(re.fullmatch(r"[a-z0-9.-]+", h) for h in got)


def test_a_single_label_or_a_hyphen_at_a_label_edge_is_dropped_the_rest_apply(tmp_path):
    hosts = ["com", "io", "localhost", "-x.com", "x-.com", "a." + "b" * 64, "zoom-like.test"]
    got = reader(tmp_path, node(dict(INSTALLED, declares={"platforms": {"platforms": [{"hosts": hosts}]}}))).hosts()
    assert got == ("zoom-like.test",)


def test_kept_five_minutes_then_read_again(tmp_path):
    now, calls = [0.0], []
    r = reader(tmp_path, node(INSTALLED), clock=lambda: now[0], calls=calls)
    r.hosts(); r.hosts()
    assert calls.count("/v1/node/" + NID) == 1
    now[0] = link_hosts.TTL + 1
    r.hosts()
    assert calls.count("/v1/node/" + NID) == 2


def test_the_declaration_is_named_once_and_overridable():
    assert link_hosts.declaration({}) == link_hosts.DECLARATION
    assert link_hosts.declaration({link_hosts.ENV: "installed:other/hosts"}) == ("installed:other", "hosts")
    with pytest.raises(ValueError):
        link_hosts.declaration({link_hosts.ENV: "no-slash"})
    record, key = link_hosts.DECLARATION
    text = "\n".join(p.read_text() for p in SRC.rglob("*") if p.suffix in (".py", ".json"))
    assert text.count(record) == 1 and text.count('("%s", "%s")' % (record, key)) == 1


def test_no_core_settings_is_no_reader():
    assert link_hosts.from_env({}) is None


IMPORTS = re.compile(r"^\s*(from\s+[.\w]*link_hosts\s+import|from\s+[.\w]*\s+import\s+[^\n]*\blink_hosts\b|import\s+[^\n]*\blink_hosts\b)"
                     r"|import_module\([^)]*link_hosts", re.M)


def test_only_calendar_sync_imports_the_reader():
    """Trust scope: the declaration is read unhashed only because it decides which calendar links are recorded. A key host or
    service routing goes through the pinned or hashed rule; so no other module of the broker may import this reader."""
    users = sorted(p.name for p in SRC.rglob("*.py")
                   if p.name != "link_hosts.py" and IMPORTS.search(p.read_text()))
    assert users == ["calendar_sync.py"]


@pytest.mark.parametrize("bad", [{"status": 403}, {"status": 401}, {"status": 503}, {"status": 500}, {"health": {}},
                                 {"node": ["not", "an", "object"]}])
def test_a_transient_failure_raises_and_is_not_kept(tmp_path, bad):
    calls = []
    r = reader(tmp_path, bad.get("node", node(INSTALLED)), health=bad.get("health"), status=bad.get("status", 200), calls=calls)
    with pytest.raises(link_hosts.Transient):
        r.hosts()
    with pytest.raises(link_hosts.Transient):
        r.hosts()                                                            # asked again at once: nothing was kept
    assert calls.count("/v1/health") == 2


def test_an_unreachable_core_is_transient(tmp_path):
    token = tmp_path / "core.token"
    token.write_text("t")

    def down(req):
        raise httpx.ConnectError("down")
    with pytest.raises(link_hosts.Transient):
        link_hosts.LinkHosts("http://core.test", str(token), transport=httpx.MockTransport(down)).hosts()


def test_a_transient_failure_after_a_good_read_serves_the_last_hosts(tmp_path):
    now, state = [0.0], {"status": 200}
    token = tmp_path / "core.token"
    token.write_text("core-token\n")

    def respond(req):
        if req.url.path == "/v1/health":
            return httpx.Response(200, json={"operator": OPERATOR})
        return httpx.Response(state["status"], json=node(INSTALLED) if state["status"] == 200 else {})
    r = link_hosts.LinkHosts("http://core.test", str(token), transport=httpx.MockTransport(respond), clock=lambda: now[0])
    good = r.hosts()
    assert good == ("example-meet.test", "example-call.test", "us.example-call.test")
    state["status"], now[0] = 503, link_hosts.TTL + 1
    assert r.hosts() == good and r.hosts() == good                        # core restarting: the last read, asked again each time
    state["status"] = 200
    assert r.hosts() == good
