"""POST /meetings/{platform}/{native_meeting_id}/annotate — the caller's OWN description.

`title` and arbitrary `metadata`, writable in ANY status. This is the surface that makes a Vexa
meeting joinable to everything else the caller knows: a CRM id, a ticket, tags, an agent's own
summary. It is REST-first — the MCP tool is a thin wrapper over exactly these routes, so anything
proven here holds for curl, the SDKs and any MCP client alike.

The split against PATCH /meetings/{platform}/{native} is by WHAT is written, not when. PATCH edits
the INSTRUCTIONS for a meeting (url, schedule, auto-join) and is refused once the FSM owns the row.
Annotations are read by nothing in the dispatch pipeline, so writing them can never re-arm or
re-route anything — and the moments a description is most worth writing (mid-meeting, and after it
ends) are exactly the ones PATCH answered 409 for.

Drives the collector ``create_app`` over the in-memory fake, OFFLINE (TestClient, no docker/DB).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
H = {"x-user-id": str(USER)}
PLAT, NID = "google_meet", "abc-defg-hij"


class _NullRedis:
    async def publish(self, channel, data):
        return None


def _client(status="active"):
    """Default status is `active` deliberately: the FSM-owned state is the one that matters."""
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NID, status=status)
    return TestClient(create_app(store, redis=_NullRedis())), store, mid


def _annotate(client, body, **params):
    return client.post(f"/meetings/{PLAT}/{NID}/annotate", json=body, headers=H, params=params)


# ---- the whole point: it works while the bot FSM owns the row ------------------------

def test_annotate_works_on_a_live_meeting():
    """PATCH answers 409 here. Annotating must not — a meeting is most worth describing while
    it is happening."""
    client, store, mid = _client(status="active")
    r = _annotate(client, {"title": "Acme renewal", "metadata": {"crm_deal": "acme-42"}})
    assert r.status_code == 200, r.text
    assert store._meetings[mid]["status"] == "active", "annotating must not touch status"


def test_patch_still_refuses_a_live_meeting():
    """The complement: dispatch parameters stay protected. This branch widens what can be
    written, not who owns the FSM."""
    client, _store, _mid = _client(status="active")
    r = client.patch(f"/meetings/{PLAT}/{NID}", json={"title": "nope"}, headers=H)
    assert r.status_code == 409


# ---- title round-trips (it lives in the data blob, not a column) ---------------------

def test_title_is_persisted_and_read_back():
    """Regression: the first implementation assigned `meeting.title`, which is not a column —
    SQLAlchemy accepted the attribute and persisted nothing, and a forwarding-only test could
    not see it. Assert the STORED value, not the request that was sent."""
    client, store, mid = _client()
    r = _annotate(client, {"title": "Fan vibration debug"})
    assert r.status_code == 200, r.text
    assert store._meetings[mid]["data"]["title"] == "Fan vibration debug"


def test_empty_title_clears_it():
    client, store, mid = _client()
    _annotate(client, {"title": "temporary"})
    _annotate(client, {"title": ""})
    assert "title" not in store._meetings[mid]["data"]


def test_title_is_capped_at_512_chars():
    client, store, mid = _client()
    _annotate(client, {"title": "x" * 900})
    assert len(store._meetings[mid]["data"]["title"]) == 512


# ---- metadata merge semantics --------------------------------------------------------

def test_metadata_merges_key_wise():
    client, store, mid = _client()
    _annotate(client, {"metadata": {"crm_deal": "acme-42", "owner": "casey"}})
    _annotate(client, {"metadata": {"stage": "discovery"}})
    assert store._meetings[mid]["data"]["metadata"] == {
        "crm_deal": "acme-42", "owner": "casey", "stage": "discovery",
    }


def test_explicit_null_deletes_one_key():
    """The only way to take back a single annotation without replacing the whole object."""
    client, store, mid = _client()
    _annotate(client, {"metadata": {"crm_deal": "acme-42", "owner": "casey"}})
    _annotate(client, {"metadata": {"owner": None}})
    assert store._meetings[mid]["data"]["metadata"] == {"crm_deal": "acme-42"}


def test_there_is_no_whole_object_replace():
    """A caller must not be able to destroy annotations it never saw. Every writer on an account
    shares one API key, so a replace would let any agent wipe keys written by another agent — or
    by the human. `replace` was removed; the flag is now inert and merge is the only behaviour."""
    client, store, mid = _client()
    _annotate(client, {"metadata": {"crm_deal": "acme-42", "owner": "casey"}})
    _annotate(client, {"metadata": {"only": "this"}}, replace="true")
    assert store._meetings[mid]["data"]["metadata"] == {
        "crm_deal": "acme-42", "owner": "casey", "only": "this",
    }, "an unknown `replace` flag must not resurrect destructive behaviour"


def test_a_writer_can_only_remove_keys_it_names():
    """The positive form of the same property: deletion is per-key and explicit."""
    client, store, mid = _client()
    _annotate(client, {"metadata": {"written_by_someone_else": "keep me", "mine": "x"}})
    _annotate(client, {"metadata": {"mine": None}})
    assert store._meetings[mid]["data"]["metadata"] == {"written_by_someone_else": "keep me"}


def test_title_and_metadata_are_independent():
    """Writing one must not clear the other — they share the same data blob."""
    client, store, mid = _client()
    _annotate(client, {"title": "Acme renewal"})
    _annotate(client, {"metadata": {"crm_deal": "acme-42"}})
    data = store._meetings[mid]["data"]
    assert data["title"] == "Acme renewal"
    assert data["metadata"] == {"crm_deal": "acme-42"}


# ---- refusals ------------------------------------------------------------------------

def test_empty_body_is_refused():
    client, _store, _mid = _client()
    r = _annotate(client, {})
    assert r.status_code == 422
    assert "title" in r.text and "metadata" in r.text


def test_non_object_metadata_is_refused():
    client, _store, _mid = _client()
    assert _annotate(client, {"metadata": ["not", "an", "object"]}).status_code == 422


def test_unknown_meeting_is_404():
    client, _store, _mid = _client()
    r = client.post(
        f"/meetings/{PLAT}/no-such-meeting/annotate", json={"title": "x"}, headers=H,
    )
    assert r.status_code == 404


def test_another_users_meeting_is_404_not_403():
    """Owner-scoped, and it must not confirm the row exists to a stranger."""
    client, _store, _mid = _client()
    r = client.post(
        f"/meetings/{PLAT}/{NID}/annotate", json={"title": "x"}, headers={"x-user-id": "999"},
    )
    assert r.status_code == 404


# ---- query by metadata: containment, in the store, not on a page ----------------------

def _seed(store, native, metadata):
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=native, status="completed")
    store._meetings[mid]["data"]["metadata"] = metadata
    return mid


def test_list_filters_by_metadata_containment():
    client, store, _mid = _client()
    _seed(store, "deal-one", {"crm_deal": "acme-42", "stage": "discovery"})
    _seed(store, "deal-two", {"crm_deal": "other-1"})
    r = client.get("/meetings", params={"metadata": '{"crm_deal":"acme-42"}'}, headers=H)
    assert r.status_code == 200, r.text
    got = [m["native_meeting_id"] for m in r.json()["meetings"]]
    assert got == ["deal-one"]


def test_metadata_filter_is_containment_not_equality():
    """Extra keys on the meeting must not disqualify it — mirrors JSONB `@>`."""
    client, store, _mid = _client()
    _seed(store, "deal-one", {"crm_deal": "acme-42", "stage": "discovery", "owner": "casey"})
    r = client.get("/meetings", params={"metadata": '{"stage":"discovery"}'}, headers=H)
    assert [m["native_meeting_id"] for m in r.json()["meetings"]] == ["deal-one"]


def test_metadata_filter_requires_every_key_to_match():
    client, store, _mid = _client()
    _seed(store, "deal-one", {"crm_deal": "acme-42"})
    r = client.get(
        "/meetings", params={"metadata": '{"crm_deal":"acme-42","stage":"closed"}'}, headers=H,
    )
    assert r.json()["meetings"] == []


def test_malformed_metadata_filter_is_422_not_a_silent_full_list():
    """A filter that silently failed to apply would be a WRONG answer, not a slow one: the caller
    would read an unfiltered list as 'these all match'."""
    client, _store, _mid = _client()
    assert client.get("/meetings", params={"metadata": "not-json"}, headers=H).status_code == 422
    assert client.get("/meetings", params={"metadata": "[1,2]"}, headers=H).status_code == 422


# ---- bounds: one caller's junk must not become everyone's cost ----------------------
# Measured on the dogfood stack BEFORE these caps: a 10 MB metadata value was accepted in 3s,
# after which GET /meetings returned 10.3 MB on EVERY call. The read side is the real blast
# radius — an MCP client feeds a list response straight into a model's context window.

def test_oversized_metadata_is_refused_with_413():
    client, store, mid = _client()
    r = _annotate(client, {"metadata": {"blob": "x" * 20000}})
    assert r.status_code == 413
    assert "too large" in r.text
    assert "metadata" not in store._meetings[mid]["data"], "nothing may be written on refusal"


def test_the_cap_is_on_the_MERGED_result_not_the_patch():
    """A cap on each write is not a cap at all when writes merge: many small writes must not add
    up past the ceiling."""
    client, store, mid = _client()
    for i in range(4):
        r = _annotate(client, {"metadata": {f"chunk{i}": "x" * 5000}})
        if r.status_code == 413:
            break
    else:
        raise AssertionError("merged growth was never refused")
    import json as _json
    assert len(_json.dumps(store._meetings[mid]["data"]["metadata"])) <= 16 * 1024


def test_too_many_keys_is_refused():
    client, _store, _mid = _client()
    r = _annotate(client, {"metadata": {f"k{i}": 1 for i in range(200)}})
    assert r.status_code == 413
    assert "too many metadata keys" in r.text


def test_overlong_key_is_refused():
    client, _store, _mid = _client()
    r = _annotate(client, {"metadata": {"k" * 300: "v"}})
    assert r.status_code == 413
    assert "key too long" in r.text


def test_a_realistic_annotation_still_fits():
    """The cap must not get in the way of what this field is FOR: join keys, tags, a short summary."""
    client, store, mid = _client()
    r = _annotate(client, {"metadata": {
        "crm_deal": "acme-42", "owner": "casey", "stage": "discovery",
        "tags": ["renewal", "technical"],
        "summary": "They want SSO before renewal. " * 40,
    }})
    assert r.status_code == 200, r.text
    assert store._meetings[mid]["data"]["metadata"]["crm_deal"] == "acme-42"


def test_bounds_hold_regardless_of_unknown_flags():
    client, _store, _mid = _client()
    assert _annotate(client, {"metadata": {"blob": "x" * 20000}}, replace="true").status_code == 413


# ---- the answer is the owner's row through the response-edge projection --------------

def test_both_annotate_routes_answer_without_the_internal_keys():
    """The owner reads back his own row, as GET /meetings/{id} gives it: never the webhook secret,
    nor which hot variant his bot got and what other accounts' launches did (bot_hot_*)."""
    store = InMemoryTranscriptStore()
    internal = {"webhook_secret": "s", "bot_hot": {"variant": "v"}, "bot_hot_ran": {"joined": True},
                "bot_hot_used": {"rev": 3}, "bot_hot_before": [{"status": "failed"}]}
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NID,
                             data={**internal, "webhook_url": "https://example.test/hook"})
    client = TestClient(create_app(store, redis=_NullRedis()))
    for r in (_annotate(client, {"title": "by native id"}),
              client.post(f"/meetings/{mid}/annotate", json={"title": "by row id"}, headers=H)):
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert not internal.keys() & data.keys(), sorted(data)
        assert data["webhook_url"] == "https://example.test/hook" and data["title"]   # the owner's own config stays
    assert internal.keys() <= store._meetings[mid]["data"].keys()                     # the stored row keeps them
