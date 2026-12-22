"""A re-created connection is findable from the old id (Vexa-ai/vexa#1783, frictions 2026-10-13).

A person deleted a connection and created it again; the next call with the old id answered a bare
404 "Connection not found". A deleted connection now answers 410: naming the connection that
replaced it (same person, same kind, same name, created after it), or saying it was deleted.
Another person's id still answers 404 — nothing is revealed.

The custom-service call and its deadline tests went with the `/call` route (deleted on R21); the
410 is read here through the calendar connection's own routes.
"""


def _calendar(signed, connection, ready, label):
    cid = connection("acme_cal", label)
    ready(cid)
    return cid


def _delete(signed, cid):
    r = signed("human", "POST", f"/api/connections/{cid}/delete")
    assert r.status_code == 200, r.text


def _use(signed, cid, **kw):
    return signed("human", "POST", f"/api/connections/{cid}/authorize", **kw)


def test_a_recreated_connection_answers_the_old_id_with_410_and_the_new_id(signed, connection, ready):
    old = _calendar(signed, connection, ready, "Work calendar")
    _delete(signed, old)
    new = _calendar(signed, connection, ready, "Work calendar")
    assert new != old
    listed = {c["id"]: c for c in signed("agent", "GET", "/api/connections").json()["connections"]}
    assert listed[new]["status"] == "ready" and old not in listed
    r = _use(signed, old)
    assert r.status_code == 410
    assert new in r.json()["detail"] and "replaced" in r.json()["detail"]


def test_a_deleted_connection_without_a_successor_says_it_was_deleted(signed, connection, ready):
    old = _calendar(signed, connection, ready, "Work calendar")
    _delete(signed, old)
    _calendar(signed, connection, ready, "Unrelated")
    r = _use(signed, old)
    assert r.status_code == 410
    assert "deleted" in r.json()["detail"] and "replaced" not in r.json()["detail"]


def test_another_persons_deleted_connection_is_still_not_found(signed, connection, ready):
    old = _calendar(signed, connection, ready, "Work calendar")
    _delete(signed, old)
    _calendar(signed, connection, ready, "Work calendar")
    assert _use(signed, old, actor="other").status_code == 404


def test_the_410_is_an_error_the_contract_admits(signed, connection, ready):
    import jsonschema
    from conftest import schema
    old = _calendar(signed, connection, ready, "Work calendar")
    _delete(signed, old)
    body = _use(signed, old).json()
    defs = schema()["$defs"]
    jsonschema.validate(body, {**defs["Error"], "$defs": defs})
