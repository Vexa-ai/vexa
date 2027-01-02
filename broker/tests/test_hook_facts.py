"""Hook facts (broker.v1 "Events in"): a declared hook's verified events reach the brain as one hook fact each,
written as the broker's own identity, with only the declared fields; nothing is lost while the core is away
and nothing is written twice. The core is an httpx MockTransport; nothing reaches a network."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import OWNER
from vexa_broker.connections import catalog as cx
from vexa_broker.hooks import facts as hf
from vexa_broker.hooks import receive as routes_hooks
from vexa_broker.app import create_app
from vexa_broker.broker import Broker
from vexa_broker.config_preflight import ConfigError
from test_config import env_for
from test_hooks import STRIPE_SECRET, hook, stripe_header  # noqa: F401 (hook: the fixture)

NODE = "01a21230-0000-7000-8000-00000000c0de"
CONN_NODE = "01a21230-0000-7000-8000-00000000c011"
TOKEN = "fixture-broker-identity-token"
# what a billing package's automations read
KEEP = ["id", "type", "created", "data.object.id", "data.object.customer", "data.object.name", "data.object.status",
        "data.object.amount.monetary.currency", "data.object.amount.monetary.value", "data.object.metadata.purpose",
        "data.object.metadata.effect_id", "data.object.voided_at", "data.object.expires_at"]


class Core:
    """The brain core's POST /v1/fact: one hook fact per (node, event_id, writer), a replay 409 "already exists"."""

    def __init__(self):
        self.facts, self.calls, self.down = [], [], False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        assert request.url.path == "/v1/fact" and request.headers["authorization"] == "Bearer " + TOKEN
        d = json.loads(request.content)
        if any(f["node"] == d["node"] and f["body"]["event_id"] == d["body"]["event_id"] for f in self.facts):
            return httpx.Response(409, json={"error": "already exists"})
        self.facts.append(d)
        return httpx.Response(201, json={"id": len(self.facts)})


@pytest.fixture
def core():
    return Core()


@pytest.fixture
def token_file(tmp_path):
    p = tmp_path / "core.token"
    p.write_text(TOKEN + "\n")
    return str(p)


@pytest.fixture
def clock():
    return [time.time()]


def block(keep=KEEP):
    """the `hook` block a package declares on its Connection: the fields its facts hold"""
    return {"path": "/hooks/stripe", "signature": "t-v1", "keep": list(keep)}


class Conns:
    """connections.Connections as hook facts use it: whether the brain's declaration is current, the Connection, its node"""

    def __init__(self, keep=KEEP):
        self.up = True
        self.by = {"stripe": {"kind": "Connection", "name": "stripe", "hook": block(keep)}}

    def current(self):
        return self.up

    def get(self, name):
        return self.by.get(name)

    def node_of(self, name):
        return CONN_NODE if name in self.by else None


@pytest.fixture
def conns(monkeypatch):
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "stripe": {"host": "api.stripe.com", "key_header": None, "hook": cx.digest(block())}})
    return Conns()


@pytest.fixture
def wire(broker, core, token_file, clock, conns):
    def make(hook_id, b=None):
        b = b or broker
        routes = hf.parse(json.dumps({hook_id: {"connection": "stripe", "node": NODE}}))
        b.hook_facts = hf.HookFacts(b, routes, hf.CoreFacts("http://core.test", token_file, httpx.MockTransport(core)),
                                    now=lambda: clock[0])
        b.hook_facts.connections = conns
        return b.hook_facts
    return make


@pytest.fixture
def stripe_hook(hook):
    return hook("stripe", secret=STRIPE_SECRET)


def grant_event(eid="evt_1Grant", gid="credgr_1", **obj):
    return {"id": eid, "object": "event", "type": "billing.credit_grant.created", "created": 1764150001, "livemode": False,
            "request": {"id": "req_1", "idempotency_key": "ik"},
            "data": {"object": dict({"object": "billing.credit_grant", "id": gid, "customer": "cus_A",
                                     "name": "Top-up $5.00", "category": "paid",
                                     "amount": {"type": "monetary", "monetary": {"currency": "usd", "value": 500}},
                                     "metadata": {"purpose": "topup-credit", "admin_user_id": "7"}}, **obj)}}


def post(client, h, event):
    raw = json.dumps(event).encode()
    return client.post(h["path"], content=raw, headers={"Stripe-Signature": stripe_header(STRIPE_SECRET, raw)})


def queued(broker):
    return broker.sql("SELECT hook, event_id, state, attempts FROM hook_facts ORDER BY queued", rows=True)


# ── the fact ──────────────────────────────────────────────────────────────────────────────────
def test_a_verified_event_becomes_one_hook_fact_with_only_the_declared_fields(client, stripe_hook, wire, core, broker):
    facts = wire(stripe_hook["hook_id"])
    assert post(client, stripe_hook, grant_event()).status_code == 200
    assert [r["state"] for r in queued(broker)] == ["pending"]
    assert facts.run_once() == 1
    assert core.facts == [{"node": NODE, "source": "broker:stripe", "body": {
        "kind": "hook", "connection": "stripe", "event_id": "evt_1Grant",
        "body": {"id": "evt_1Grant", "type": "billing.credit_grant.created", "created": 1764150001,
                 "data": {"object": {"id": "credgr_1", "customer": "cus_A", "name": "Top-up $5.00",
                                     "amount": {"monetary": {"currency": "usd", "value": 500}},
                                     "metadata": {"purpose": "topup-credit"}}}}}}]
    sent = core.calls[0].content.decode()
    for absent in ("admin_user_id", "idempotency_key", "livemode", "category", STRIPE_SECRET, TOKEN):
        assert absent not in sent
    assert queued(broker) == []                               # written: nothing left to send
    # the event itself is kept for the sensors read, as before
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events", one=True)["n"] == 1


def test_a_missing_path_stays_absent_so_missing_tests_hold(client, stripe_hook, wire, core):
    facts = wire(stripe_hook["hook_id"])
    ev = grant_event()
    del ev["data"]["object"]["name"]
    ev["data"]["object"]["metadata"] = {}
    post(client, stripe_hook, ev)
    facts.run_once()
    obj = core.facts[0]["body"]["body"]["data"]["object"]
    assert "name" not in obj and "metadata" not in obj


def test_a_redelivery_queues_and_writes_nothing_more(client, stripe_hook, wire, core, broker):
    facts = wire(stripe_hook["hook_id"])
    for _ in range(3):
        assert post(client, stripe_hook, grant_event()).status_code == 200
    facts.run_once()
    assert post(client, stripe_hook, grant_event()).status_code == 200
    facts.run_once()
    assert len(core.calls) == 1 and len(core.facts) == 1


def test_an_undeclared_hook_and_a_refused_signature_queue_nothing(client, hook, stripe_hook, wire, core, broker):
    facts = wire(stripe_hook["hook_id"])
    other = hook("stripe", secret=STRIPE_SECRET)
    assert post(client, other, grant_event("evt_other")).status_code == 200
    raw = json.dumps(grant_event("evt_forged")).encode()
    assert client.post(stripe_hook["path"], content=raw,
                       headers={"Stripe-Signature": stripe_header("whsec_wrong", raw)}).status_code == 401
    assert queued(broker) == [] and facts.run_once() == 0 and core.calls == []


def test_without_a_declaration_nothing_is_queued(client, stripe_hook, broker):
    assert broker.hook_facts is None
    assert post(client, stripe_hook, grant_event()).status_code == 200
    assert queued(broker) == []


# ── nothing lost, nothing twice ────────────────────────────────────────────────────────────────
def test_core_away_the_event_waits_with_a_doubling_bounded_wait(client, stripe_hook, wire, core, broker, clock):
    facts = wire(stripe_hook["hook_id"])
    core.down = True
    post(client, stripe_hook, grant_event())
    waits = []
    for _ in range(8):
        assert facts.run_once() == 0
        r = broker.sql("SELECT attempts, next_try FROM hook_facts", one=True)
        waits.append(round(r["next_try"] - clock[0]))
        clock[0] = r["next_try"]
    assert waits == [5, 10, 20, 40, 80, 160, 320, 600]
    clock[0] -= 1
    assert facts.run_once() == 0 and len(core.calls) == 8          # not before its time
    core.down = False
    clock[0] += 600
    assert facts.run_once() == 1 and len(core.facts) == 1 and queued(broker) == []


def test_a_queued_event_is_never_pruned_until_the_core_took_it(client, stripe_hook, wire, core, broker, monkeypatch):
    facts = wire(stripe_hook["hook_id"])
    monkeypatch.setattr(routes_hooks, "KEEP_EVENTS", 1)
    core.down = True
    post(client, stripe_hook, grant_event("evt_a", "credgr_a"))
    broker.sql("UPDATE hook_events SET received=?", (time.time() - 30 * 86400,))
    post(client, stripe_hook, grant_event("evt_b", "credgr_b"))
    post(client, stripe_hook, grant_event("evt_c", "credgr_c"))
    kept = [r["event_id"] for r in broker.sql("SELECT event_id FROM hook_events ORDER BY seq", rows=True)]
    assert kept == ["evt_a", "evt_b", "evt_c"]                       # age and count pruning both skip them
    core.down = False
    broker.sql("UPDATE hook_facts SET next_try=0")
    assert facts.run_once() == 3
    assert [f["body"]["event_id"] for f in core.facts] == ["evt_a", "evt_b", "evt_c"]   # oldest first
    post(client, stripe_hook, grant_event("evt_d", "credgr_d"))
    kept = [r["event_id"] for r in broker.sql("SELECT event_id FROM hook_events ORDER BY seq", rows=True)]
    assert kept == ["evt_d"]                                         # written ones prune as before (d waits)


def test_a_restart_delivers_what_was_queued_and_a_repeat_is_counted_written(client, stripe_hook, wire, core, broker,
                                                                         settings, store):
    wire(stripe_hook["hook_id"])
    core.down = True
    post(client, stripe_hook, grant_event("evt_1"))
    post(client, stripe_hook, grant_event("evt_2", "credgr_2"))
    broker.hook_facts.run_once()
    # the core took evt_1 but its answer was lost: the core holds it, the broker still has it queued
    core.facts.append({"node": NODE, "source": "broker:stripe", "body": {"kind": "hook", "event_id": "evt_1"}})
    core.down = False
    again = Broker(settings, store)                                   # a broker restart over the same state
    facts = wire(stripe_hook["hook_id"], b=again)
    again.sql("UPDATE hook_facts SET next_try=0")
    assert facts.run_once() == 2
    assert [f["body"]["event_id"] for f in core.facts] == ["evt_1", "evt_2"]   # evt_1 once (409 counted)
    assert queued(again) == []


def test_after_max_attempts_a_row_is_stuck_kept_and_retried_at_start(client, stripe_hook, wire, core, broker,
                                                                    monkeypatch, capsys):
    facts = wire(stripe_hook["hook_id"])
    core.down = True
    post(client, stripe_hook, grant_event())
    for _ in range(hf.MAX_ATTEMPTS):
        broker.sql("UPDATE hook_facts SET next_try=0")
        facts.run_once()
    assert [(r["state"], r["attempts"]) for r in queued(broker)] == [("stuck", hf.MAX_ATTEMPTS)]
    assert "hook_fact_stuck" in capsys.readouterr().out
    broker.sql("UPDATE hook_facts SET next_try=0")
    facts.run_once()
    assert len(core.calls) == hf.MAX_ATTEMPTS                        # stuck: not retried by the loop
    monkeypatch.setattr(routes_hooks, "KEEP_EVENTS", 0)
    broker.sql("UPDATE hook_events SET received=?", (time.time() - 30 * 86400,))
    post(client, stripe_hook, grant_event("evt_next", "credgr_next"))
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events WHERE event_id='evt_1Grant'", one=True)["n"] == 1
    core.down = False
    facts.unstick()
    assert facts.run_once() == 2 and len(core.facts) == 2


@pytest.mark.parametrize("status,body", [(403, {"error": "forbidden"}), (409, {"error": "stale"}), (500, {})])
def test_any_other_answer_is_retried_never_counted_written(client, stripe_hook, broker, token_file, clock, conns, status, body):
    routes = hf.parse(json.dumps({stripe_hook["hook_id"]: {"connection": "stripe", "node": NODE}}))
    broker.hook_facts = hf.HookFacts(broker, routes, hf.CoreFacts(
        "http://core.test", token_file, httpx.MockTransport(lambda r: httpx.Response(status, json=body))), now=lambda: clock[0])
    broker.hook_facts.connections = conns
    post(client, stripe_hook, grant_event())
    assert broker.hook_facts.run_once() == 0
    assert [(r["state"], r["attempts"]) for r in queued(broker)] == [("pending", 1)]


@pytest.mark.parametrize("never", (400, 413))
def test_an_event_the_brain_can_never_take_is_asked_once_and_holds_up_no_other(never, client, stripe_hook, broker, token_file, clock, conns, capsys):
    """It is not in a form the brain takes, one nested too deep for instance, or is too large, and never will be otherwise."""
    routes, asked = hf.parse(json.dumps({stripe_hook["hook_id"]: {"connection": "stripe", "node": NODE}})), []
    def core(r):
        asked.append(json.loads(r.content)["body"]["event_id"])
        return httpx.Response(never, json={"error": "invalid"}) if asked[-1] == "evt_deep" else httpx.Response(201, json={})
    broker.hook_facts = hf.HookFacts(broker, routes, hf.CoreFacts("http://core.test", token_file, httpx.MockTransport(core)), now=lambda: clock[0])
    broker.hook_facts.connections = conns
    post(client, stripe_hook, grant_event("evt_deep", "credgr_1"))
    post(client, stripe_hook, grant_event("evt_next", "credgr_2"))
    broker.hook_facts.run_once()
    assert asked == ["evt_deep", "evt_next"] and queued(broker) == []
    assert "hook_fact_refused" in capsys.readouterr().out
    broker.hook_facts.unstick()
    broker.hook_facts.run_once()
    assert len(asked) == 2


def test_a_revoke_drops_what_its_hook_had_queued(client, signed, stripe_hook, wire, core, broker):
    facts = wire(stripe_hook["hook_id"])
    core.down = True
    post(client, stripe_hook, grant_event())
    assert signed("human", "POST", f"/api/hooks/{stripe_hook['hook_id']}/revoke").status_code == 200
    assert queued(broker) == []
    core.down = False
    assert facts.run_once() == 0 and core.facts == []


# ── the declaration ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("decl,needle", [
    ("nope", "not JSON"), ("{}", "JSON object of hook ids"),
    ('{"hk_1": {"connection": "stripe", "node": "%s"}}' % NODE, "hook id"),
    ('{"hk_%s": {"connection": "stripe"}}' % ("0" * 32), "exactly connection and node"),
    ('{"hk_%s": {"connection": "stripe", "node": "%s", "extra": 1}}' % ("0" * 32, NODE), "exactly connection and node"),
    ('{"hk_%s": {"connection": "Stripe!", "node": "%s"}}' % ("0" * 32, NODE), "connection is a name"),
    ('{"hk_%s": {"connection": "stripe", "node": "x"}}' % ("0" * 32), "node"),
])
def test_a_bad_declaration_is_refused(decl, needle):
    with pytest.raises(ValueError) as e:
        hf.parse(decl)
    assert needle in str(e.value)


@pytest.mark.parametrize("keep", [["id"], [], "id"])
def test_a_keep_in_the_deployment_is_refused_by_name(keep):
    """the hookFacts keep list in the deployment goes away: a stale chart that still sets one cannot win"""
    with pytest.raises(ValueError) as e:
        hf.parse(json.dumps({"hk_" + "0" * 32: {"connection": "stripe", "node": NODE, "keep": keep}}))
    assert "keep is not the deployment's" in str(e.value)


def test_the_boot_refuses_a_deployment_that_still_sets_keep(tmp_path, token_file):
    decl = json.dumps({"hk_" + "0" * 32: {"connection": "stripe", "node": NODE, "keep": ["id"]}})
    env, _ = env_for(tmp_path, VEXA_BROKER_HOOK_FACTS=decl, VEXA_BROKER_CORE_URL="http://brain-api:8080",
                     VEXA_BROKER_CORE_TOKEN_FILE=token_file)
    from vexa_broker import main
    with pytest.raises(ConfigError) as e:
        main.build_app(env)
    assert "keep" in str(e.value)


def test_the_boot_refuses_a_declaration_without_the_core(tmp_path):
    decl = json.dumps({"hk_" + "0" * 32: {"connection": "stripe", "node": NODE}})
    env, _ = env_for(tmp_path, VEXA_BROKER_HOOK_FACTS=decl)
    from vexa_broker import main
    with pytest.raises(ConfigError) as e:
        main.build_app(env)
    assert "VEXA_BROKER_CORE_URL" in str(e.value)


def test_the_boot_wires_a_declaration_with_the_core(tmp_path, token_file, monkeypatch):
    from vexa_broker import main
    started = []
    monkeypatch.setattr(hf.HookFacts, "start", lambda self, every=hf.FIRST_WAIT: started.append(self) or self.own_connections())
    decl = json.dumps({"hk_" + "0" * 32: {"connection": "stripe", "node": NODE}})
    env, _ = env_for(tmp_path, VEXA_BROKER_HOOK_FACTS=decl, VEXA_BROKER_CORE_URL="http://brain-api:8080",
                     VEXA_BROKER_CORE_TOKEN_FILE=token_file)
    app = main.build_app(env)
    assert TestClient(app).get("/health").status_code == 200
    # with no request door, the hook facts read the Connections themselves, from the same core, when first needed
    c = started[0].connections
    assert isinstance(c, cx.Connections) and c.base == "http://brain-api:8080"
    monkeypatch.setattr(cx.Connections, "read", lambda self: (_ for _ in ()).throw(cx.Failed("core_unavailable", 30)))
    assert c.current() is False                          # never read and the core does not answer: nothing declared is used


# ── the hook's fields are its Connection's, read from the brain ─────────────────────────────────────────
def test_the_fields_kept_are_the_connections_hook_keep(client, stripe_hook, wire, core, conns, monkeypatch):
    facts = wire(stripe_hook["hook_id"])
    conns.by["stripe"]["hook"] = block(["id", "type"])
    monkeypatch.setitem(cx.PINS["stripe"], "hook", cx.digest(block(["id", "type"])))
    post(client, stripe_hook, grant_event())
    assert facts.run_once() == 1
    assert core.facts[0]["body"]["body"] == {"id": "evt_1Grant", "type": "billing.credit_grant.created"}


def test_the_brain_down_holds_every_event_and_writes_it_once_the_declaration_is_read(client, stripe_hook, wire, core, conns, broker,
                                                                                    clock):
    facts = wire(stripe_hook["hook_id"])
    conns.up = False
    post(client, stripe_hook, grant_event("evt_a", "credgr_a"))
    post(client, stripe_hook, grant_event("evt_b", "credgr_b"))
    for _ in range(hf.MAX_ATTEMPTS + 2):                                # far longer than a write would be retried
        broker.sql("UPDATE hook_facts SET next_try=0")
        assert facts.run_once() == 0
    assert core.calls == []                                             # nothing written with no declaration
    assert [(r["state"], r["attempts"]) for r in queued(broker)] == [("pending", 0), ("pending", 0)]   # never an attempt, never stuck
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events", one=True)["n"] == 2
    conns.up = True
    clock[0] += hf.PAUSE_WAIT
    assert facts.run_once() == 2 and [f["body"]["event_id"] for f in core.facts] == ["evt_a", "evt_b"]


def test_a_hook_block_that_differs_from_its_pin_writes_nothing_and_the_others_run(client, hook, stripe_hook, wire, core, conns, broker,
                                                                                  capsys, clock):
    facts = wire(stripe_hook["hook_id"])
    other = hook("stripe", secret=STRIPE_SECRET)
    facts.routes[other["hook_id"]] = {"connection": "billing-other", "node": NODE}
    conns.by["billing-other"] = {"kind": "Connection", "name": "billing-other", "hook": block(["id"])}
    cx.PINS["billing-other"] = {"host": "api.stripe.com", "key_header": None, "hook": cx.digest(block(["id"]))}
    conns.by["stripe"]["hook"] = block(KEEP + ["data.object.metadata.admin_user_id"])   # an edit in the brain, not reviewed
    post(client, stripe_hook, grant_event("evt_a", "credgr_a"))
    post(client, other, grant_event("evt_o", "credgr_o"))
    assert facts.run_once() == 1
    assert [(f["body"]["connection"], f["body"]["body"]) for f in core.facts] == [("billing-other", {"id": "evt_o"})]
    out = capsys.readouterr().out
    assert "hook_declaration" in out and "hook_changed" in out
    assert [(r["event_id"], r["attempts"]) for r in queued(broker)] == [("evt_a", 0)]      # kept, waiting for a reviewed pin
    conns.by["stripe"]["hook"] = block()
    clock[0] += hf.PAUSE_WAIT
    assert facts.run_once() == 1 and core.facts[-1]["body"]["event_id"] == "evt_a"


@pytest.mark.parametrize("why", ["no pin", "no hook block", "not running"])
def test_a_hook_with_no_pinned_declaration_writes_nothing(client, stripe_hook, wire, core, conns, broker, why):
    facts = wire(stripe_hook["hook_id"])
    if why == "no pin":
        cx.PINS["stripe"].pop("hook")
    elif why == "no hook block":
        conns.by["stripe"].pop("hook")
    else:
        conns.by.clear()
    post(client, stripe_hook, grant_event())
    assert facts.run_once() == 0 and core.calls == [] and [r["attempts"] for r in queued(broker)] == [0]


def test_a_connection_made_hook_writes_its_connections_keep_on_the_node_it_was_read_from(client, broker, wire, core, conns):
    facts = wire("hk_" + "f" * 32)                                      # no deployment route for this one
    who = {"actor": OWNER, "session": "", "role": "broker"}
    hook_id, _, _ = routes_hooks.make_hook(broker, who, "hmac", "connection:stripe", STRIPE_SECRET,
                                           {"format": "t-v1", "signature_header": "stripe-signature", "id_field": "id"}, "stripe")
    post(client, {"path": routes_hooks.hook_path(hook_id)}, grant_event())
    assert facts.run_once() == 1
    f = core.facts[0]
    assert f["node"] == CONN_NODE and f["body"]["connection"] == "stripe" and "category" not in json.dumps(f)
