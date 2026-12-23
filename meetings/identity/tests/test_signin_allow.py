"""WHO MAY SIGN IN — the sign-in allow-list and `POST /internal/signin-admission` (Vexa-ai/vexa#1783).

Removing the company-layer gate removed the only thing that controlled who could sign in: every
terminal door ends in find-or-create, so anybody who could finish one got an account, an API token,
agent turns and bot launches. The rule now: an EXISTING user, an ADMIN (claimed, or named by
`VEXA_ADMIN_EMAILS`), or an address on the allow-list (`VEXA_SIGNIN_ALLOW` + the admin-edited
`signin.allow` setting) — and, on an instance nobody has claimed and nothing has been configured for,
the next sign-in, because that sign-in is the claim. Who may CLAIM is decided here too.

Offline, no docker: the rule is pure (`signin/admission.py`), and the two doors are driven through
the real FastAPI app with the DB dependency replaced by an in-memory double that answers exactly the
three reads the admission makes (the user row, the `signin` settings row, "is there an admin").
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from vexa_identity.signin import admin_claim
from vexa_identity import allow_list
from vexa_identity import db as app_db
from vexa_identity.signin import claim_code
from vexa_identity.signin import admission
from vexa_identity.app import create_app

SECRET = "internal-secret-for-the-signin-test"
ADMIN = "admin-token-for-the-signin-test"


# ── the rule, pure ──────────────────────────────────────────────────────────────────────────────

def _decide(email, *, users=(), admins=(), admin_exists=True, allow=(), admin_emails=(), code=False):
    e = email.lower()
    return admission.decide(email, user_exists=e in users or e in admins, is_admin=e in admins,
                     admin_claimed=admin_exists, allow=allow, admins=admin_emails, claim_code_ok=code)


def test_an_unknown_address_is_refused_once_an_admin_exists():
    assert _decide("stranger@example.com") == (False, admission.WHY_NOT_ALLOWED)


def test_an_existing_user_is_admitted_whatever_the_list_says():
    """Upgrading must lock out nobody who already has an account — the list is empty here."""
    assert _decide("member@example.com", users={"member@example.com"}) == (True, admission.WHY_EXISTING_USER)
    assert _decide("Member@Example.COM", users={"member@example.com"}) == (True, admission.WHY_EXISTING_USER)


def test_the_claimed_admin_is_admitted():
    assert _decide("boss@example.com", admins={"boss@example.com"}) == (True, admission.WHY_ADMIN)


def test_a_domain_entry_admits_exactly_that_domain():
    allow = ["@bank.example"]
    assert _decide("anna@bank.example", allow=allow) == (True, admission.WHY_ALLOW_LIST)
    assert _decide("ANNA@BANK.EXAMPLE", allow=allow) == (True, admission.WHY_ALLOW_LIST)
    # lookalikes and subdomains are not that domain
    for other in ("anna@sub.bank.example", "anna@evil-bank.example", "anna@bank.example.evil.com",
                  "bank.example@evil.com", "anna@bank.examplex"):
        assert _decide(other, allow=allow) == (False, admission.WHY_NOT_ALLOWED), other


def test_an_exact_entry_admits_that_address_only():
    allow = ["alice@example.org"]
    assert _decide("alice@example.org", allow=allow) == (True, admission.WHY_ALLOW_LIST)
    assert _decide("bob@example.org", allow=allow) == (False, admission.WHY_NOT_ALLOWED)
    # no plus-address folding: an exact entry is exact
    assert _decide("alice+x@example.org", allow=allow) == (False, admission.WHY_NOT_ALLOWED)


def test_an_unclaimed_instance_admits_nobody_new_without_the_claim_code():
    """M7: the first visitor to an exposed instance is a stranger, not its owner."""
    assert _decide("first@anywhere.net", admin_exists=False) == (False, admission.WHY_NOT_ALLOWED)


def test_an_unclaimed_instance_admits_the_sign_in_that_holds_the_claim_code():
    assert _decide("first@anywhere.net", admin_exists=False, code=True) == (True, admission.WHY_CLAIM_CODE)
    # …and the code opens nothing once the instance is claimed or a list is configured
    assert _decide("first@anywhere.net", admin_exists=True, code=True) == (False, admission.WHY_NOT_ALLOWED)
    assert _decide("first@anywhere.net", admin_exists=False, code=True,
                   allow=["@bank.example"]) == (False, admission.WHY_NOT_ALLOWED)
    assert _decide("first@anywhere.net", admin_exists=False, code=True,
                   admin_emails=["owner@example.com"]) == (False, admission.WHY_NOT_ALLOWED)


def test_an_address_in_admin_emails_is_admitted_as_an_admin():
    assert _decide("owner@example.com", admin_emails=["owner@example.com"]) == (True, admission.WHY_ADMIN_EMAIL)
    assert _decide("Owner@Example.com", admin_emails=["owner@example.com"]) == (True, admission.WHY_ADMIN_EMAIL)


def test_a_configured_admin_list_closes_the_unclaimed_door():
    """VEXA_ADMIN_EMAILS names the admins: a stranger on an unclaimed instance is refused."""
    assert _decide("stranger@anywhere.net", admin_exists=False,
                   admin_emails=["owner@example.com"]) == (False, admission.WHY_NOT_ALLOWED)


def test_a_configured_allow_list_closes_the_unclaimed_door():
    """VEXA_SIGNIN_ALLOW (or the settings half) is set: only those addresses, claimed or not."""
    assert _decide("stranger@anywhere.net", admin_exists=False,
                   allow=["@bank.example"]) == (False, admission.WHY_NOT_ALLOWED)
    assert _decide("anna@bank.example", admin_exists=False, allow=["@bank.example"]) == (True, admission.WHY_ALLOW_LIST)


def test_who_may_claim_the_admin_role():
    # nothing configured, nobody claimed: the claim is open — to the claim code, and only to it
    assert admin_claim.may_claim("first@anywhere.net", admin_claimed=False, allow=[]) == (False, admin_claim.CLAIM_BAD_CODE)
    assert admin_claim.may_claim("first@anywhere.net", admin_claimed=False, allow=[], code_ok=True) == (True, admin_claim.CLAIMED)
    # somebody holds it
    assert admin_claim.may_claim("first@anywhere.net", admin_claimed=True, allow=[],
                        code_ok=True) == (False, admin_claim.CLAIM_ADMIN_EXISTS)
    # VEXA_ADMIN_EMAILS names the admins: nobody claims, not even an allowed address with the code
    assert admin_claim.may_claim("anna@bank.example", admin_claimed=False, allow=["@bank.example"],
                        admins=["owner@example.com"], code_ok=True) == (False, admin_claim.CLAIM_ADMIN_EXISTS)
    # an allow-list is configured: only an address on it, and still only with the code
    assert admin_claim.may_claim("stranger@anywhere.net", admin_claimed=False, allow=["@bank.example"],
                        code_ok=True) == (False, admin_claim.CLAIM_NOT_ALLOWED)
    assert admin_claim.may_claim("anna@bank.example", admin_claimed=False, allow=["@bank.example"]) == (False, admin_claim.CLAIM_BAD_CODE)
    assert admin_claim.may_claim("anna@bank.example", admin_claimed=False, allow=["@bank.example"],
                        code_ok=True) == (True, admin_claim.CLAIMED)


def test_the_admin_test_is_the_claimed_role_or_the_named_list():
    assert admin_claim.is_admin("boss@example.com", {"is_admin": True}, []) is True
    assert admin_claim.is_admin("Owner@Example.com", {}, ["owner@example.com"]) is True
    assert admin_claim.is_admin("member@example.com", {}, ["owner@example.com"]) is False
    assert admin_claim.is_admin("member@example.com", None, []) is False


def test_admin_emails_are_addresses_never_domains(monkeypatch):
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", " Owner@Example.com, @example.com, not-an-address ")
    valid, problems = admin_claim.admin_emails()
    assert valid == ["owner@example.com"]
    assert len(problems) == 2 and any("@example.com" in p and "domain" in p for p in problems)
    monkeypatch.delenv("VEXA_ADMIN_EMAILS")
    assert admin_claim.admin_emails() == ([], [])


def test_a_non_address_is_refused_even_on_an_unclaimed_instance():
    for junk in ("", "   ", "no-at-sign", "@example.com", "a@b", "a b@example.com"):
        assert _decide(junk, admin_exists=False) == (False, admission.WHY_NOT_ALLOWED), junk


def test_the_env_and_the_settings_lists_merge(monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example, alice@example.com")
    env_valid, problems = allow_list.env_entries()
    assert env_valid == ["@bank.example", "alice@example.com"] and problems == []
    allow = allow_list.effective(env_valid, "bob@example.net\n@partner.example, alice@example.com")
    assert allow == ["@bank.example", "alice@example.com", "bob@example.net", "@partner.example"]
    for ok in ("x@bank.example", "alice@example.com", "bob@example.net", "y@partner.example"):
        assert _decide(ok, allow=allow)[0] is True, ok
    assert _decide("carol@example.com", allow=allow) == (False, admission.WHY_NOT_ALLOWED)


def test_an_invalid_env_entry_never_matches_and_is_reported(monkeypatch):
    """`bank.example` without the @ is a typo, not a domain: guessing it into one would widen the list
    the operator wrote. It is reported instead."""
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "bank.example,ok@example.com")
    env_valid, problems = allow_list.env_entries()
    assert env_valid == ["ok@example.com"]
    assert len(problems) == 1 and "@bank.example" in problems[0]
    assert _decide("anna@bank.example", allow=env_valid) == (False, admission.WHY_NOT_ALLOWED)


def test_unset_env_is_an_empty_list(monkeypatch):
    monkeypatch.delenv("VEXA_SIGNIN_ALLOW", raising=False)
    assert allow_list.env_entries() == ([], [])


def test_a_settings_write_is_canonicalised_and_all_or_nothing():
    assert allow_list.normalize_setting(" Alice@Example.com ,\n@BANK.example;alice@example.com ") == \
        "alice@example.com, @bank.example"
    assert allow_list.normalize_setting("") == ""
    assert allow_list.normalize_setting(["a@b.co", "@c.co"]) == "a@b.co, @c.co"
    with pytest.raises(allow_list.InvalidAllowList) as bad:
        allow_list.normalize_setting("ok@example.com, bank.example, @nodot, x@@y.z, *")
    # every problem at once — one per bad entry, the good one not among them. `*` is one of them
    # here: in the admin-edited list it is refused as the operator's opt-in (wildcard tests below).
    assert len(bad.value.problems) == 4
    assert allow_list.WILDCARD_OPERATOR_ONLY in bad.value.problems
    assert not any("ok@example.com" in p for p in bad.value.problems)


# ── the doors, through the real app with an in-memory DB double ────────────────────────────────

class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self.first()


class FakeDB:
    """Answers the admission's three reads, and holds platform_settings rows for the settings door."""

    def __init__(self, *, users=(), admins=(), admin_exists=True, signin_allow=""):
        self.users = {u: SimpleNamespace(id=i, email=u, data={}) for i, u in enumerate(users, 1)}
        for a in admins:
            self.users[a] = SimpleNamespace(id=len(self.users) + 1, email=a, data={"is_admin": True})
        self.admin_exists = admin_exists or bool(admins)
        self.rows = {}
        if signin_allow:
            self.rows["signin"] = SimpleNamespace(key="signin", value={"allow": signin_allow})
        self.asked_admin_exists = 0

    async def execute(self, stmt, params=None):
        if not hasattr(stmt, "selected_columns"):          # the claim's advisory lock
            return _Result([])
        if len(stmt.selected_columns) == 1:                 # _admin_exists: select(User.id)…
            self.asked_admin_exists += 1
            return _Result([(1,)] if self.admin_exists else [])
        params = stmt.compile(dialect=postgresql.dialect()).params
        uid = next((v for v in params.values() if isinstance(v, int) and not isinstance(v, bool)), None)
        if uid is not None and not any(isinstance(v, str) for v in params.values()):   # load_user
            user = next((u for u in self.users.values() if u.id == uid), None)
            return _Result([user] if user else [])
        email = next((v for v in params.values() if isinstance(v, str)), "")
        user = self.users.get(email)
        return _Result([user] if user else [])


    async def get(self, _model, key):
        return self.rows.get(key)

    def add(self, row):
        if hasattr(row, "key"):                              # a platform_settings row
            self.rows[row.key] = row
        elif isinstance(getattr(row, "data", None), dict) and row.data.get("is_admin") is True:
            self.admin_exists = True                         # a user row the claim just promoted

    async def commit(self):
        pass


@pytest.fixture()
def make_client(monkeypatch):
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN)
    monkeypatch.setenv("INTERNAL_API_SECRET", SECRET)
    monkeypatch.delenv("VEXA_SIGNIN_ALLOW", raising=False)
    monkeypatch.delenv("VEXA_ADMIN_EMAILS", raising=False)
    clients = []

    def _make(db: FakeDB) -> TestClient:
        app = create_app()

        async def _db():
            yield db

        app.dependency_overrides[app_db.get_db] = _db
        c = TestClient(app)
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.close()


def _ask(client, email, secret=SECRET):
    headers = {"X-Internal-Secret": secret} if secret is not None else {}
    return client.post("/internal/signin-admission", headers=headers, json={"email": email})


def test_admission_refuses_an_unknown_address(make_client):
    r = _ask(make_client(FakeDB(users={"member@example.com"})), "stranger@example.com")
    assert r.status_code == 200
    assert r.json() == {"admitted": False, "why": "not-allowed"}


def test_admission_admits_an_existing_user_and_the_admin(make_client):
    c = make_client(FakeDB(users={"member@example.com"}, admins={"boss@example.com"}))
    assert _ask(c, "Member@Example.com").json() == {"admitted": True, "why": "existing-user"}
    assert _ask(c, "boss@example.com").json() == {"admitted": True, "why": "admin"}


def test_admission_reads_the_env_and_the_settings_lists_together(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example")
    c = make_client(FakeDB(signin_allow="alice@example.com"))
    assert _ask(c, "anna@bank.example").json() == {"admitted": True, "why": "allow-list"}
    assert _ask(c, "alice@example.com").json() == {"admitted": True, "why": "allow-list"}
    assert _ask(c, "bob@example.com").json() == {"admitted": False, "why": "not-allowed"}


def _new_account(client, email, key=ADMIN):
    return client.post("/admin/signin-admission", headers={"X-Admin-API-Key": key}, json={"email": email})


def test_a_new_account_is_answered_yes_or_no_by_the_list(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example")
    c = make_client(FakeDB(signin_allow="alice@example.com"))
    for listed in ("anna@bank.example", "alice@example.com"):
        assert _new_account(c, listed).json() == {"admitted": True, "list_set": True}
    assert _new_account(c, "bob@example.com").json() == {"admitted": False, "list_set": True}


def test_the_new_account_answer_tells_neither_the_list_nor_whether_an_account_exists(make_client, monkeypatch):
    c = make_client(FakeDB(users={"member@example.com"}, admins={"boss@example.com"}))
    for allow in ("", "listed-entry@bank.example"):
        monkeypatch.setenv("VEXA_SIGNIN_ALLOW", allow)
        answers = [_new_account(c, e) for e in
                   ("member@example.com", "boss@example.com", "stranger@example.com")]
        assert len({a.text for a in answers}) == 1
        assert set(answers[0].json()) == {"admitted", "list_set"}


def test_without_a_list_the_new_account_answer_says_so(make_client):
    """The dashboard then goes by its own ALLOW_REGISTRATIONS, as an installation without a list always did."""
    assert _new_account(make_client(FakeDB()), "bob@example.com").json() == {
        "admitted": False, "list_set": False}


def test_asking_about_a_new_account_writes_nothing(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example")
    db = FakeDB(users={"member@example.com"})

    def written(*_a, **_k):
        raise AssertionError("the question wrote to the database")

    for verb in ("add", "add_all", "delete", "flush", "commit", "merge"):
        monkeypatch.setattr(db, verb, written, raising=False)
    c = make_client(db)
    for email in ("anna@bank.example", "member@example.com", "bob@example.com"):
        assert _new_account(c, email).status_code == 200


def test_the_new_account_answer_needs_the_admin_key_and_one_address(make_client):
    c = make_client(FakeDB())
    assert _new_account(c, "bob@example.com", key="wrong").status_code in (401, 403)
    assert c.post("/admin/signin-admission", json={"email": "bob@example.com"}).status_code in (401, 403)
    assert _new_account(c, ["a@example.com", "b@example.com"]).status_code == 422


def _live_code(db: FakeDB, code: str = "ABCD-EFGH-JKMN-PQRS") -> str:
    """Put a live claim code in the fake's admin_claim row, as the boot hook would."""
    from datetime import datetime, timezone
    db.rows[claim_code.ROW_KEY] = SimpleNamespace(
        key=claim_code.ROW_KEY,
        value=claim_code.record(code, host="boot-host", now=datetime.now(timezone.utc)))
    return code


def _ask_with(client, email, code):
    return client.post("/internal/signin-admission", headers={"X-Internal-Secret": SECRET},
                       json={"email": email, "claim_code": code})


def test_admission_on_an_unclaimed_instance_needs_the_claim_code(make_client):
    db = FakeDB(admin_exists=False)
    code = _live_code(db)
    c = make_client(db)
    assert _ask(c, "first@anywhere.net").json() == {"admitted": False, "why": "not-allowed"}
    assert _ask_with(c, "first@anywhere.net", "WRONG-CODE-0000-0000").json() == \
        {"admitted": False, "why": "not-allowed"}
    assert _ask_with(c, "first@anywhere.net", code.lower().replace("-", " ")).json() == \
        {"admitted": True, "why": "claim-code"}


def test_admission_on_a_claimed_instance_ignores_the_code(make_client):
    db = FakeDB(admin_exists=True)
    code = _live_code(db)
    assert _ask_with(make_client(db), "first@anywhere.net", code).json() == \
        {"admitted": False, "why": "not-allowed"}


def test_admission_admits_an_address_the_deployment_names_as_admin(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "Owner@Example.com")
    assert _ask(make_client(FakeDB()), "owner@example.com").json() == {"admitted": True, "why": "admin-email"}


def test_admission_on_an_unclaimed_instance_with_an_allow_list_admits_only_the_list(make_client, monkeypatch):
    """The security requirement on #1784: a configured list closes the unclaimed door."""
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example")
    c = make_client(FakeDB(admin_exists=False))
    assert _ask(c, "stranger@anywhere.net").json() == {"admitted": False, "why": "not-allowed"}
    assert _ask(c, "anna@bank.example").json() == {"admitted": True, "why": "allow-list"}


def test_admission_on_an_unclaimed_instance_with_admin_emails_admits_only_them(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "owner@example.com")
    c = make_client(FakeDB(admin_exists=False))
    assert _ask(c, "stranger@anywhere.net").json() == {"admitted": False, "why": "not-allowed"}
    assert _ask(c, "owner@example.com").json() == {"admitted": True, "why": "admin-email"}


def test_the_instance_has_an_admin_when_the_deployment_names_one(make_client, monkeypatch):
    c = make_client(FakeDB(admin_exists=False))
    headers = {"X-Internal-Secret": SECRET}
    assert c.get("/internal/instance", headers=headers).json() == {"admin_exists": False}
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "owner@example.com")
    assert c.get("/internal/instance", headers=headers).json() == {"admin_exists": True}


@pytest.fixture()
def plain_rows(monkeypatch):
    """The claim flags its JSONB column modified; the fake's rows are plain objects."""
    from sqlalchemy.orm import attributes
    monkeypatch.setattr(attributes, "flag_modified", lambda *_a, **_k: None)


def _claim(client, user_id, code=None):
    body = {"user_id": user_id}
    if code is not None:
        body["claim_code"] = code
    return client.post("/internal/bootstrap-admin", headers={"X-Internal-Secret": SECRET},
                       json=body).json()


def test_the_claim_is_decided_here_with_the_same_lists(make_client, monkeypatch, plain_rows):
    db = FakeDB(users={"stranger@anywhere.net", "anna@bank.example"}, admin_exists=False)
    code = _live_code(db)
    c = make_client(db)
    ids = {u.email: u.id for u in db.users.values()}
    # an allow-list is configured: the first admin is one of its people, code or not
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example")
    assert _claim(c, ids["stranger@anywhere.net"], code) == \
        {"claimed": False, "admin_exists": False, "why": "not-allowed"}
    # VEXA_ADMIN_EMAILS names the admins: nobody claims
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "owner@example.com")
    assert _claim(c, ids["anna@bank.example"], code) == \
        {"claimed": False, "admin_exists": True, "why": "admin-exists"}
    monkeypatch.delenv("VEXA_ADMIN_EMAILS")
    r = _claim(c, ids["anna@bank.example"], code)
    assert r == {"claimed": True, "admin_exists": True, "why": "claimed"}
    assert db.users["anna@bank.example"].data == {"is_admin": True}


def test_no_code_no_claim(make_client, plain_rows):
    db = FakeDB(users={"first@anywhere.net"}, admin_exists=False)
    _live_code(db)
    c = make_client(db)
    uid = db.users["first@anywhere.net"].id
    assert _claim(c, uid) == {"claimed": False, "admin_exists": False, "why": "bad-code"}
    assert _claim(c, uid, "WRONG-CODE-0000-0000") == {"claimed": False, "admin_exists": False, "why": "bad-code"}
    assert db.users["first@anywhere.net"].data == {}


def test_the_claim_code_works_once(make_client, plain_rows):
    db = FakeDB(users={"first@anywhere.net", "second@anywhere.net"}, admin_exists=False)
    code = _live_code(db)
    c = make_client(db)
    first, second = db.users["first@anywhere.net"].id, db.users["second@anywhere.net"].id
    assert _claim(c, first, code)["claimed"] is True
    assert not claim_code.is_live(db.rows[claim_code.ROW_KEY].value), "the claim retires the code"
    # even with the role released again, the spent code opens nothing
    db.admin_exists = False
    db.users["first@anywhere.net"].data = {}
    assert _claim(c, second, code) == {"claimed": False, "admin_exists": False, "why": "bad-code"}


def test_the_claim_screen_can_check_a_code_before_a_sign_in_carries_it(make_client, monkeypatch):
    db = FakeDB(admin_exists=False)
    code = _live_code(db)
    c = make_client(db)

    def check(value):
        return c.post("/internal/admin-claim/check", headers={"X-Internal-Secret": SECRET},
                      json={"claim_code": value}).json()
    assert check(code) == {"valid": True}
    assert check("oops") == {"valid": False}
    assert check("") == {"valid": False}
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "owner@example.com")
    assert check(code) == {"valid": False}, "no claim is open while the deployment names the admins"
    assert c.post("/internal/admin-claim/check", json={"claim_code": code}).status_code == 403


def test_the_claim_row_is_not_a_settings_key(make_client):
    """The code's digest is never readable or writable through the generic settings door."""
    c = make_client(FakeDB())
    h = {"X-Internal-Secret": SECRET}
    assert c.get(f"/internal/settings/{claim_code.ROW_KEY}", headers=h).status_code == 404
    assert c.put(f"/internal/settings/{claim_code.ROW_KEY}", headers=h, json={"sha256": "x"}).status_code == 404


def test_admission_does_not_ask_about_the_admin_when_the_answer_is_already_yes(make_client):
    db = FakeDB(users={"member@example.com"}, admin_exists=False)
    assert _ask(make_client(db), "member@example.com").json()["admitted"] is True
    assert db.asked_admin_exists == 0


def test_admission_is_internal_tier_with_no_dev_mode_escape(make_client, monkeypatch):
    """The answer says whether an address has an account here — exactly what the sign-in form is
    built not to reveal. Never open without the secret, dev mode included."""
    c = make_client(FakeDB(users={"member@example.com"}))
    assert _ask(c, "member@example.com", secret=None).status_code == 403
    assert _ask(c, "member@example.com", secret="wrong").status_code == 403
    monkeypatch.setenv("DEV_MODE", "true")
    monkeypatch.delenv("INTERNAL_API_SECRET")
    assert _ask(c, "member@example.com", secret=None).status_code == 503


def test_the_old_company_layer_door_is_still_gone(make_client):
    c = make_client(FakeDB())
    r = c.post("/internal/signin-allowed", headers={"X-Internal-Secret": SECRET}, json={"email": "x@y.z"})
    assert r.status_code in (404, 405)


def test_the_instance_state_is_served_on_the_internal_tier_only(make_client):
    """`GET /internal/instance` is the one door for "does this instance have an admin"."""
    c = make_client(FakeDB(admin_exists=False))
    assert c.get("/internal/instance", headers={"X-Internal-Secret": SECRET}).json() == {
        "admin_exists": False}


def test_the_admin_instance_read_keeps_the_0_12_flows_engine_running(make_client):
    """Upgrade compatibility: a 0.12 flows engine (still deployed beside a 0.13 identity tier) gates
    every reaction on `GET /admin/instance` with the admin key and reads `global_setup`. It gets the
    0.12 document computed by the 0.12 rule from the row the instance already stores, so an
    upgraded instance keeps doing exactly what it did; a fresh one (no row) reads `missing`."""
    db = FakeDB(admin_exists=True)
    c = make_client(db)
    assert c.get("/admin/instance").status_code in (401, 403)
    assert c.get("/admin/instance", headers={"X-Admin-API-Key": "wrong"}).status_code in (401, 403)
    assert c.get("/admin/instance", headers={"X-Admin-API-Key": ADMIN}).json() == {
        "admin_exists": True, "global_setup": "missing", "company": None}
    db.rows["global_setup"] = SimpleNamespace(key="global_setup",
                                              value={"state": "completed", "company": "Example"})
    assert c.get("/admin/instance", headers={"X-Admin-API-Key": ADMIN}).json() == {
        "admin_exists": True, "global_setup": "completed", "company": "Example"}
    db.rows["global_setup"].value = {"state": "complete"}  # anything but the exact word
    r = c.get("/admin/instance", headers={"X-Admin-API-Key": ADMIN}).json()
    assert r["global_setup"] == "missing"

def test_the_settings_door_canonicalises_the_list(make_client):
    db = FakeDB()
    c = make_client(db)
    r = c.put("/internal/settings/signin", headers={"X-Internal-Secret": SECRET},
              json={"allow": "Alice@Example.com\n@BANK.example"})
    assert r.status_code == 200, r.text
    assert r.json()["value"] == {"allow": "alice@example.com, @bank.example"}
    # …and the admission reads what was written
    assert _ask(c, "anna@bank.example").json()["admitted"] is True
    # clearing it is the empty string, as for every other settings field
    r = c.put("/internal/settings/signin", headers={"X-Internal-Secret": SECRET}, json={"allow": ""})
    assert r.json()["value"] == {}


def test_the_settings_door_refuses_a_bad_entry_and_stores_nothing(make_client):
    db = FakeDB(signin_allow="keep@example.com")
    c = make_client(db)
    r = c.put("/internal/settings/signin", headers={"X-Internal-Secret": SECRET},
              json={"allow": "new@example.com, bank.example"})
    assert r.status_code == 422
    assert "@bank.example" in r.json()["detail"]
    assert db.rows["signin"].value == {"allow": "keep@example.com"}


def test_the_settings_read_shows_the_env_half_and_its_problems(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "@bank.example,typo.example")
    c = make_client(FakeDB(signin_allow="alice@example.com"))
    body = c.get("/internal/settings/signin", headers={"X-Internal-Secret": SECRET}).json()
    assert body["value"] == {"allow": "alice@example.com"}
    assert body["env"] == {"allow": "@bank.example"}
    assert len(body["env_problems"]) == 1 and "typo.example" in body["env_problems"][0]


# ── the wire is signin.v1: the reasons are the contract's ─────────────────────────────────────────

def test_every_reason_the_rule_can_give_is_in_the_contract():
    """signin/wire.py is generated from meetings/shared/contracts/signin.v1 — the same file the
    terminal's signinWire.ts comes from. A reason the rule returns that the contract does not know
    would be refused by the terminal without anyone saying why."""
    from vexa_identity.signin import wire as signin_wire
    admitted = {admission.WHY_ADMIN, admission.WHY_ADMIN_EMAIL, admission.WHY_ADMIN_ACCOUNT, admission.WHY_EXISTING_USER, admission.WHY_ALLOW_LIST, admission.WHY_CLAIM_CODE,
                admission.WHY_INVITED}
    assert admitted == set(signin_wire.ADMITTED_REASONS)
    assert {admission.WHY_NOT_ALLOWED} == set(signin_wire.REFUSED_REASONS)
    assert {admin_claim.CLAIMED, admin_claim.CLAIM_ADMIN_EXISTS, admin_claim.CLAIM_BAD_CODE, admin_claim.CLAIM_NOT_ALLOWED} == set(signin_wire.CLAIM_REASONS)


def test_a_reason_outside_the_contract_fails_the_response_loudly(make_client, monkeypatch):
    """The route serves the sealed shape: a reason the schema does not know is a 500 here, not a
    body the terminal reads as a refusal."""
    monkeypatch.setattr(admission, "decide", lambda *a, **k: (True, "unclaimed-instance"))
    c = make_client(FakeDB())
    with pytest.raises(Exception):
        _ask(c, "anyone@example.com")


def test_the_routes_take_the_contract_request_shapes(make_client):
    c = make_client(FakeDB(users={"member@example.com"}))
    h = {"X-Internal-Secret": SECRET}
    assert c.post("/internal/signin-admission", headers=h,
                  json={"email": "member@example.com", "unexpected": 1}).status_code == 422
    assert c.post("/internal/signin-admission", headers=h, json={}).status_code == 422
    assert c.post("/internal/bootstrap-admin", headers=h, json={"claim_code": "x"}).status_code == 422
    assert c.post("/internal/admin-claim/check", headers=h, json={"claim_code": "x" * 65}).status_code == 422


# ── the explicit wildcard: `*` alone opens sign-in to everyone (dev/demo opt-in) ────────────────

def test_the_wildcard_entry_is_valid_and_admits_any_address(monkeypatch):
    assert allow_list.entry_problem("*") is None
    assert allow_list.parse("*") == (["*"], [])
    assert allow_list.matches("test@test.com", ["*"]) is True
    assert _decide("stranger@example.com", allow=["*"]) == (True, admission.WHY_ALLOW_LIST)
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "*")
    assert admission.open_to_everyone() is True
    assert admission.boot_problems() == []


def test_the_wildcard_is_never_the_default_and_never_a_pattern(monkeypatch):
    monkeypatch.delenv("VEXA_SIGNIN_ALLOW", raising=False)
    assert admission.open_to_everyone() is False
    assert _decide("stranger@example.com") == (False, admission.WHY_NOT_ALLOWED)
    # `*` is a whole entry, never a pattern inside one
    assert allow_list.matches("someone@example.com", ["*@example.com"]) is False
    assert allow_list.entry_problem("@*.example.com") is not None
    assert allow_list.matches("not-an-address", ["*"]) is False


# ── R6-2: `*` is the OPERATOR's opt-in — the admin-edited setting can neither set it nor use it ──

def test_the_settings_door_refuses_the_wildcard_as_operator_only(make_client):
    db = FakeDB(signin_allow="keep@example.com")
    c = make_client(db)
    for value in ("*", "alice@example.com, *", ["*"]):
        r = c.put("/internal/settings/signin", headers={"X-Internal-Secret": SECRET},
                  json={"allow": value})
        assert r.status_code == 422, (value, r.text)
        assert "operator-only" in r.json()["detail"] and "VEXA_SIGNIN_ALLOW" in r.json()["detail"]
        assert db.rows["signin"].value == {"allow": "keep@example.com"}
    assert _ask(c, "stranger@example.com").json() == {"admitted": False, "why": "not-allowed"}


def test_a_stored_wildcard_opens_nothing(make_client):
    """A `*` written to the setting before it was refused (or written around the door) is ignored:
    a stranger is still turned away, and the rest of the stored list still works."""
    c = make_client(FakeDB(signin_allow="*, alice@example.com"))
    assert _ask(c, "stranger@example.com").json() == {"admitted": False, "why": "not-allowed"}
    assert _ask(c, "alice@example.com").json() == {"admitted": True, "why": "allow-list"}
    assert allow_list.effective([], "*, alice@example.com") == ["alice@example.com"]
    assert allow_list.stored_wildcard("*, alice@example.com") is True
    assert allow_list.stored_wildcard("alice@example.com") is False


def test_the_operators_wildcard_still_opens_sign_in(make_client, monkeypatch):
    monkeypatch.setenv("VEXA_SIGNIN_ALLOW", "*")
    c = make_client(FakeDB())
    assert _ask(c, "stranger@example.com").json() == {"admitted": True, "why": "allow-list"}
    assert allow_list.effective(["*"], "") == ["*"]


def test_a_stored_wildcard_is_named_at_boot(monkeypatch, caplog):
    import asyncio
    import contextlib
    import logging

    from vexa_identity import boot_checks
    from vexa_identity import db as app_db

    for stored, warned in (("*, alice@example.com", True), ("alice@example.com", False)):
        fake = FakeDB(signin_allow=stored)

        @contextlib.asynccontextmanager
        async def _session(fake=fake):
            yield fake

        monkeypatch.setattr(app_db, "session", _session)
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="admin_api.boot"):
            asyncio.run(boot_checks.warn_of_stored_open_signin())
        said = "IGNORED" in caplog.text and "VEXA_SIGNIN_ALLOW" in caplog.text
        assert said is warned, (stored, caplog.text)


def test_the_wildcard_is_not_an_admin(monkeypatch):
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", "*")
    valid, problems = admin_claim.admin_emails()
    assert valid == [] and problems


# ── a mailed invite is a way in ────────────────────────────────────────────────
def test_an_invited_address_is_admitted_only_with_the_invite_and_the_switch_on():
    base = dict(user_exists=False, is_admin=False, admin_claimed=True, allow=["@vexa.ai"])
    assert admission.decide("valeriia@fresh.test", **base) == (False, admission.WHY_NOT_ALLOWED)
    assert admission.decide("valeriia@fresh.test", invited=True, **base) == (True, admission.WHY_INVITED)
    assert admission.decide("valeriia@fresh.test", invited=True, invites_admit=False, **base) == (False, admission.WHY_NOT_ALLOWED)
    # an existing user is still reported as existing, invite or not
    assert admission.decide("valeriia@fresh.test", invited=True, **{**base, "user_exists": True})[1] == admission.WHY_EXISTING_USER


@pytest.mark.parametrize("raw,on", [("", True), ("1", True), ("true", True), ("0", False), ("off", False),
                                    ("false", False)])
def test_the_invite_switch_reads_the_env(monkeypatch, raw, on):
    monkeypatch.setenv("VEXA_SIGNIN_INVITES_ADMIT", raw)
    assert admission.invites_admit() is on


def test_the_admission_route_admits_a_via_invite_sign_in(make_client, monkeypatch):
    monkeypatch.delenv("VEXA_SIGNIN_INVITES_ADMIT", raising=False)
    c = make_client(FakeDB(users={"member@example.com"}))
    r = c.post("/internal/signin-admission", headers={"X-Internal-Secret": SECRET},
               json={"email": "fresh@other.test", "via_invite": True})
    assert r.status_code == 200 and r.json() == {"admitted": True, "why": "invited"}
    assert _ask(c, "fresh@other.test").json() == {"admitted": False, "why": "not-allowed"}
    monkeypatch.setenv("VEXA_SIGNIN_INVITES_ADMIT", "0")
    r = c.post("/internal/signin-admission", headers={"X-Internal-Secret": SECRET},
               json={"email": "fresh@other.test", "via_invite": True})
    assert r.json() == {"admitted": False, "why": "not-allowed"}
