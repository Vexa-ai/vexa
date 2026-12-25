"""The edge assembles its route table from the domains it fronts, and owns none of it.

  1. the published table is exactly the routes the app serves;
  2. without an optional domain the table lacks exactly that domain's rows;
  3. an absent domain's routes are absent from the APP too, so a request 404s rather than 403s;
  4. the refusals that make the assembly safe to compose from files.
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

import pytest
from fastapi.routing import APIRoute
from starlette.testclient import TestClient

from vexa_gateway import ROUTE_SCOPES, UNSCOPED_ROUTES, create_app, undeclared_routes
from vexa_gateway.route_table import manifest as routes_manifest
from vexa_gateway.route_table.manifest import ManifestError

from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis
from test_scope_matrix import CASES

#: The routes that need no key's scope, by name. The others are the scope matrix's own list, `CASES`.
OPEN = {("GET", "/health"), ("GET", "/status"), ("GET", "/version"), ("GET", "/auth/me"), ("POST", "/connect"),
        ("POST", "/internal/mcp/taint"), ("POST", "/calls/{room}/look"), ("POST", "/calls/{room}/guest"),
        ("POST", "/calls/{room}/choice")}
REVIEWED = {(method, template) for method, _, template in CASES}
CORE = {"gateway", "meetings", "identity", "mcp"}


def _app(**kw):
    return create_app(FakeAuthorizer(), FakeDownstream(), FakeRedis(), **kw)


# ── 1 · the full profile is unchanged ────────────────────────────────────────────────────────────

def test_the_published_table_is_the_list_the_scope_matrix_tries():
    """A route is published only when somebody wrote it into the matrix, or into OPEN."""
    assert (set(ROUTE_SCOPES), set(UNSCOPED_ROUTES)) == (REVIEWED, OPEN)


def test_the_assembled_table_matches_the_app_exactly():
    """Every declared row is a route, and every route is declared. This is the anchor: it ties the
    manifests to the thing they describe, so a row that drifts is caught by the routes themselves
    rather than by a copy of the table living in a test."""
    app = _app()
    registered = {(m, r.path) for r in app.routes if isinstance(r, APIRoute)
                  for m in (r.methods or ()) if m != "HEAD"}
    declared = set(ROUTE_SCOPES) | set(UNSCOPED_ROUTES)
    assert registered == declared, {
        "declared but not registered": sorted(declared - registered),
        "registered but not declared": sorted(registered - declared)}


def test_every_domain_declares_its_own_and_only_its_own():
    a = routes_manifest.load(CORE | {"account"})
    assert a.domains == {"account": 9, "gateway": 5, "identity": 32, "mcp": 12, "meetings": 94}
    # The EDGE declares five routes and they are its own: they forward nothing.
    assert {k for k, d in a.owner_of.items() if d == "gateway"} == {
        ("GET", "/health"), ("GET", "/status"), ("GET", "/version"), ("GET", "/auth/me"),
        ("POST", "/internal/mcp/taint")}


# ── 2 · without an optional domain the table lacks exactly its rows ─────────────────────────────

def test_without_the_account_domain_the_table_lacks_exactly_its_own_rows():
    full, lean = routes_manifest.load(CORE | {"account"}), routes_manifest.load(CORE)
    assert set(full.scopes) - set(lean.scopes) == {k for k, d in full.owner_of.items() if d == "account"}
    assert set(lean.scopes) - set(full.scopes) == set()
    assert lean.unscoped == full.unscoped
    assert undeclared_routes(_app(), lean.scopes, lean.unscoped) == []


# ── 3 · absent is 404, not 401 and not 403 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/account/balance", "/account/anything", "/agent/chat"])
def test_a_request_to_an_absent_domain_is_404_not_401(path):
    """404 is the only honest answer: this deployment does not serve it. 401 would say "sign in and
    it will work" and 403 would say "you may not" — both describe a route that exists, and a client
    told either one retries, escalates, or asks for a scope nobody can grant."""
    client = TestClient(_app())
    for headers in ({}, {"x-api-key": VALID_KEY}):
        assert client.get(path, headers=headers).status_code == 404, (path, headers)


# ── 4 · the refusals that make composing from files safe ─────────────────────────────────────────

def _doc(domain, rows):
    return {"contract": "routes.v1", "domain": domain, "routes": rows}


def test_two_domains_claiming_one_route_refuse_to_boot():
    with pytest.raises(ManifestError) as e:
        routes_manifest.assemble([
            _doc("meetings", [{"method": "GET", "path": "/x", "scopes": ["bot"]}]),
            _doc("identity", [{"method": "GET", "path": "/x", "scopes": ["tx"]}]),
        ])
    assert "meetings" in str(e.value) and "identity" in str(e.value), \
        "the refusal must name BOTH files, or the operator has two to find"


def test_a_scope_outside_the_vocabulary_refuses_to_boot():
    """An unknown scope is a set no key can hold — a deny that reads like a decision somebody made."""
    with pytest.raises(ManifestError) as e:
        routes_manifest.assemble([_doc("identity", [{"method": "GET", "path": "/x",
                                                  "scopes": ["bot", "amin"]}])])
    assert "amin" in str(e.value)


@pytest.mark.parametrize("row", [
    {"method": "FETCH", "path": "/x", "scopes": ["bot"]},
    {"method": "GET", "path": "x/y", "scopes": ["bot"]},
])
def test_a_row_that_is_not_a_route_refuses_to_boot(row):
    with pytest.raises(ManifestError):
        routes_manifest.assemble([_doc("identity", [row])])


def test_a_manifest_of_the_wrong_contract_refuses_to_boot(tmp_path):
    p = tmp_path / "routes.v1.json"
    p.write_text('{"contract": "mcp.tools.v1", "domain": "identity", "routes": []}')
    with pytest.raises(ManifestError) as e:
        routes_manifest.read(p)
    assert "routes.v1" in str(e.value)


def test_a_deployed_domain_with_no_manifest_refuses_to_boot():
    with pytest.raises(ManifestError):
        routes_manifest.load({"gateway", "billing"})


# ── 5 · a domain this CUT does not ship ──────────────────────────────────────────────────────────
#
# Absence has two layers: a DEPLOYMENT without an optional domain (its URL unset; the manifest is on
# disk, unused) and a CHECKOUT without it (no manifest on disk). Module scope publishes CANDIDATES, so
# importing the package tolerates the second. A running app's table is a PROMISE: `create_app`
# assembles with the strict `load`, and a named domain it cannot describe refuses to boot.

#: The domains a checkout without the account door carries.
_CUT = ("gateway", "meetings", "identity", "mcp")

_PACKAGE = pathlib.Path(__file__).resolve().parents[2]
#: Resolved ONCE, at import. Two tests below monkeypatch `_repo_root` to point the module at a cut,
#: and `_cut` calling it would then build the cut out of itself.
_REAL_ROOT = routes_manifest._repo_root()


# --- one key does everything its owner may do (#1922, one_key_scope) ------------------------------

#: The only rows that take ``bot`` alone. Every other scoped row takes either key.
BOT_ONLY = {("PUT", "/user/participant-audio"), ("DELETE", "/user/participant-audio")}


def test_every_scoped_row_in_every_carried_manifest_takes_bot_and_tx_but_for_the_named_two():
    """The bot/tx split must not come back: every scoped row but BOT_ONLY declares exactly ["bot","tx"]."""
    import json
    carried = {d: p for d, p in routes_manifest.manifest_paths(_REAL_ROOT).items() if p.is_file()}
    assert {"meetings", "identity"} <= set(carried), carried
    wrong = [(domain, row.get("method"), row.get("path"), row["scopes"])
             for domain, path in carried.items()
             for row in json.loads(path.read_text()).get("routes", [])
             if row.get("scopes") and sorted(row["scopes"]) != (
                 ["bot"] if (row.get("method"), row.get("path")) in BOT_ONLY else ["bot", "tx"])]
    assert not wrong, wrong


def test_the_assembled_table_has_one_scope_set_but_for_the_named_two():
    assert {k for k, v in ROUTE_SCOPES.items() if v == frozenset({"bot"})} == BOT_ONLY
    assert {v for k, v in ROUTE_SCOPES.items() if v and k not in BOT_ONLY} == {frozenset({"bot", "tx"})}


def _cut(tmp_path, domains):
    """A repo root carrying only `domains`' manifests, copied from the real ones."""
    root = _REAL_ROOT
    real = routes_manifest.manifest_paths(root)
    for d in domains:
        dst = tmp_path / real[d].relative_to(root)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(real[d].read_text())
    return tmp_path


def test_a_domain_this_checkout_does_not_ship_is_simply_absent(tmp_path):
    a = routes_manifest.load_carried(_CUT + ("account",), repo_root=_cut(tmp_path, _CUT))
    assert (set(a.scopes), set(a.unscoped)) == (REVIEWED, OPEN)
    assert set(a.domains) == set(_CUT)


def test_a_domain_name_this_module_never_heard_of_is_a_typo_not_a_cut(tmp_path):
    """A MISSING FILE is a cut; a name with no entry in `manifest_paths` is a misspelling, and
    tolerating it would let one silently shrink the published table with nothing left to read."""
    with pytest.raises(ManifestError) as e:
        routes_manifest.load_carried(("gateway", "acount"), repo_root=_cut(tmp_path, ("gateway",)))
    assert "acount" in str(e.value)


def test_importing_the_package_without_an_optional_manifest_raises_nothing(tmp_path):
    """A real `import vexa_gateway` from a tree with no account manifest. The package is copied into it so
    `_repo_root()`, which walks up from `__file__`, lands there and not on this checkout."""
    root = _cut(tmp_path, _CUT)
    src = root / "meetings/gateway"
    shutil.copytree(_PACKAGE, src / "vexa_gateway", dirs_exist_ok=True)
    r = subprocess.run(
        [sys.executable, "-c",
         "import vexa_gateway as g; print(len(g.ROUTE_SCOPES), len(g.UNSCOPED_ROUTES))"],
        cwd=str(root), env={"PYTHONPATH": f"{src}:{_REAL_ROOT}/meetings/shared/library", "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == [str(len(REVIEWED)), str(len(OPEN))]


def test_an_app_that_names_a_domain_it_cannot_describe_refuses_to_build(tmp_path, monkeypatch):
    """The app would otherwise register the domain's prefix and serve routes no manifest scopes. The
    same tree builds when the deployment names no such domain."""
    cut = _cut(tmp_path, _CUT)
    monkeypatch.setattr(routes_manifest, "_repo_root", lambda: cut)
    with pytest.raises(ManifestError):
        _app(account_api_url="http://account-api")
    client = TestClient(_app())
    assert client.get("/health").status_code == 200
    assert client.get("/account/balance", headers={"x-api-key": VALID_KEY}).status_code == 404
