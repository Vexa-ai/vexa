"""The owner's sensor lists the owner's own live hooks (POST /api/internal/sensor/hook-list): id, label,
scheme and creation time only. Never a secret, never another actor's hook, never a revoked one."""
import pytest

from conftest import OWNER, SENDERS

LIST = "/api/internal/sensor/hook-list"


def make(signed, scheme="vexa", actor=OWNER, label="Fixture hook", secret=None):
    body = {"label": label, **SENDERS[scheme]}
    if secret is not None:
        body["secret"] = secret
    r = signed("human", "POST", "/api/hooks", body, actor=actor)
    assert r.status_code == 200, r.text
    return r.json()


def listing(signed, owner=OWNER, actor=OWNER, role="sensors"):
    return signed(role, "POST", LIST, {"owner": owner}, actor=actor)


def test_lists_only_the_callers_own_live_hooks_newest_first(signed):
    a = make(signed, label="First")
    b = make(signed, scheme="stripe", secret="whsec_fixture", label="Second")
    other = make(signed, actor="someone-else", label="Theirs")
    r = listing(signed)
    assert r.status_code == 200, r.text
    hooks = r.json()["hooks"]
    ids = [h["hook_id"] for h in hooks]
    assert set(ids) == {a["hook_id"], b["hook_id"]} and other["hook_id"] not in ids
    assert ids[0] == b["hook_id"] or hooks[0]["created_at"] == hooks[1]["created_at"]
    for h in hooks:
        assert set(h) == {"hook_id", "label", "scheme", "created_at"}
    by_id = {h["hook_id"]: h for h in hooks}
    assert by_id[a["hook_id"]]["scheme"] == "hmac" and by_id[a["hook_id"]]["label"] == "First"
    assert by_id[b["hook_id"]]["scheme"] == "hmac"


def test_no_secret_in_the_answer(signed):
    h = make(signed)
    r = listing(signed)
    assert h["secret"] not in r.text and "whsec" not in r.text and "secret" not in r.text


def test_another_actor_is_refused(signed):
    make(signed)
    assert listing(signed, owner=OWNER, actor="intruder").status_code == 403
    # signed for the intruder, naming the intruder: their own (empty) list, never the owner's
    r = listing(signed, owner="intruder", actor="intruder")
    assert r.status_code == 200 and r.json() == {"hooks": []}


def test_a_revoked_hook_is_not_listed(signed):
    h = make(signed)
    assert signed("human", "POST", f"/api/hooks/{h['hook_id']}/revoke").status_code == 200
    assert listing(signed).json() == {"hooks": []}


@pytest.mark.parametrize("role", ["agent", "human", "git", "bots", "signals"])
def test_only_the_sensors_role_lists(signed, role):
    make(signed)
    # agent and human are refused by role (403); roles the broker no longer holds are refused at the assertion (401)
    assert listing(signed, role=role).status_code in (401, 403)


def test_the_list_is_audited_without_ids_or_secrets(signed, broker):
    h = make(signed)
    listing(signed)
    rows = broker.sql("SELECT * FROM audit WHERE action='hooks.list'", rows=True)
    assert len(rows) == 1 and rows[0]["outcome"] == "success"
    assert h["secret"] not in str(rows) and h["hook_id"] not in str(rows)


def test_old_list_audit_rows_are_pruned(signed, broker):
    import time
    make(signed)
    listing(signed)
    broker.sql("UPDATE audit SET at=? WHERE action='hooks.list'", (time.time() - 15 * 86400,))
    listing(signed)
    assert broker.sql("SELECT COUNT(*) AS n FROM audit WHERE action='hooks.list'", one=True)["n"] == 1


def test_twenty_live_hooks_all_listed(signed):
    for n in range(20):
        make(signed, label="Hook %d" % n)
    hooks = listing(signed).json()["hooks"]
    assert len(hooks) == 20 and len({h["hook_id"] for h in hooks}) == 20
