"""public_call.py: a keyless Connection answers the status code alone, to a pinned automation, on a pinned method and path."""
import httpx
import pytest

from credential_broker import connections as cx, declared_call as dc, public_call as pc
from credential_broker.grants import Refused

AID = "db4ba254-0838-8518-9f3f-1fc54f15c71f"
OTHER = "7093dab0-2322-870b-b469-e5f69bb7d4dd"
CONN = {"kind": "Connection", "name": "trial-site", "host": "vexa.ai", "auth": "none",
        "calls": {"robots.read": {"method": "GET", "path": "/robots.txt", "money": False, "cap": {"n": 60, "per": "hour"}},
                  "other": {"method": "GET", "path": "/other"}}}
AUTO = {"kind": "Automation", "run_as": OTHER, "steps": [{"action": "request", "connection": "trial-site", "call": "robots.read", "args": {}},
                                        {"action": "request", "connection": "trial-site", "call": "other", "args": {}}]}


class Conns:
    def __init__(self, conn=CONN):
        self.conn = conn

    def current(self):
        return True

    def get(self, name):
        return self.conn if name == "trial-site" else None

    def vouched_body(self, nid):
        return AUTO if nid == AID else None


class Door:
    def __init__(self, conn=CONN):
        self.connections = Conns(conn)


def req(**k):
    r = {"v": 1, "request_id": "r", "connection": "trial-site", "call": "robots.read", "args": {}, "as": None, "run_as": OTHER,
         "cause": {"automation": AID, "rev": 1, "item": "i", "depth": 1}, "sent_at": "2026-12-17T00:00:00Z"}
    r.update(k)
    return r


@pytest.fixture
def sent(monkeypatch):
    got = []

    def handler(request):
        got.append(request)
        return httpx.Response(200, text="User-agent: *\n")
    monkeypatch.setattr(dc, "egress", lambda: httpx.MockTransport(handler))
    return got


def test_the_pin_file_holds_the_trial_pin():
    assert cx.public_pin("trial-site") == {"methods": ["GET"], "paths": ["/robots.txt"], "keep": "status", "callers": [AID]}
    assert cx.fits(CONN) == "" and cx.pinned(CONN) == ""


def test_status_only_and_no_key(sent):
    assert pc.run(Door(), req()) == {"status": 200}
    (r,) = sent
    assert (r.method, str(r.url)) == ("GET", "https://vexa.ai/robots.txt")
    assert not {"authorization", "cookie"} & {h.lower() for h in r.headers}


@pytest.mark.parametrize("change, reason", [
    ({"as": OTHER, "grant": OTHER}, "public_caller"),
    ({"cause": {"automation": OTHER, "rev": 1, "item": "i", "depth": 1}}, "public_caller"),
    ({"relay": True}, "public_caller"),
    ({"run_as": "11111111-2222-8333-8444-555555555555"}, "public_caller"),
    ({"args": {"q": "1"}}, "undeclared_argument"),
    ({"call": "other"}, "public_path"),
    ({"call": "missing"}, "public_caller"),
])
def test_refused(sent, change, reason):
    with pytest.raises(Refused) as e:
        pc.run(Door(), req(**change))
    assert e.value.reason == reason and not sent


def test_a_call_with_more_than_method_and_path_is_refused(sent):
    conn = dict(CONN, calls={"robots.read": {"method": "GET", "path": "/robots.txt", "query": {"a": "b"}}})
    with pytest.raises(Refused) as e:
        pc.run(Door(conn), req())
    assert e.value.reason == "public_call" and not sent


@pytest.mark.parametrize("public", [
    {"methods": ["POST"], "paths": ["/robots.txt"], "keep": "status", "callers": [AID]},
    {"methods": ["GET"], "paths": ["/a/{x}"], "keep": "status", "callers": [AID]},
    {"methods": ["GET"], "paths": ["/robots.txt?x=1"], "keep": "status", "callers": [AID]},
    {"methods": ["GET"], "paths": ["/a/../b"], "keep": "status", "callers": [AID]},
    {"methods": ["GET"], "paths": ["/robots.txt"], "keep": ["a"], "callers": [AID]},
    {"methods": ["GET"], "paths": ["/robots.txt"], "keep": "status", "callers": ["not-an-id"]},
])
def test_bad_public_pins_stop_the_boot(public):
    with pytest.raises(ValueError):
        cx._check_pin("x", {"host": "vexa.ai", "key_header": None, "public": public})


def test_a_public_pin_takes_no_key_header():
    with pytest.raises(ValueError):
        cx._check_pin("x", {"host": "vexa.ai", "key_header": "X-Key", "public": cx.public_pin("trial-site")})
