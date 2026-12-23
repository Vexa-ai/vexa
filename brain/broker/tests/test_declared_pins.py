"""The image pins hashes only.

Each pin of connection_pins.v1.json is recomputed here from the declaration it stands for: the package's own file where a package in
this repository declares the Connection, else declarations_unpackaged.json (the reviewed declaration no package carries yet). So the
migration from pinned copies to pinned hashes changed no call and no kept field that runs today. The callers (automation, mapping and
identity) need the packages compiled: installer/pkg/tests/pins_test.py recomputes those. The packages and the stand seed are the folders the
caller names in PKG_PACKAGES and PKG_SEED (as pkg.corepath reads them); a declaration not there skips, naming the variable."""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import pytest

from credential_broker import connections as cx, service_key as sk

ROOT = Path(__file__).resolve().parents[2]
#: where the declarations live: PKG_PACKAGES and PKG_SEED, else app/packages and app/stand-seed beside brain/ (the repo split's layout)
TREES = {"packages": ("PKG_PACKAGES", Path(os.environ.get("PKG_PACKAGES") or ROOT.parent / "app" / "packages")),
         "seed": ("PKG_SEED", Path(os.environ.get("PKG_SEED") or ROOT.parent / "app" / "stand-seed"))}
UNPACKAGED = json.loads((Path(__file__).with_name("declarations_unpackaged.json")).read_text(encoding="utf-8"))["connections"]


def _classes(path: Path) -> dict:
    """{name: body} of every Connection class in a package's .py file, read as literals (never run)"""
    out = {}
    for c in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(c, ast.ClassDef) and any(isinstance(b, ast.Name) and b.id == "Connection" for b in c.bases):
            d = {s.targets[0].id: ast.literal_eval(s.value) for s in c.body if isinstance(s, ast.Assign)}
            if "name" in d:
                out[d["name"]] = d
    return out


#: where each pinned Connection is declared today
PACKAGED = {
    "vexa-accounts": (("packages", "2_people/accounts.py"),),
    "stripe-payments": (("packages", "2_billing/package.py"),),
    "github-repository": (("packages", "2_people/sources.py"),),
    "github-traffic": (("packages", "2_people/sources.py"),),
    "vexa-meetings": (("seed", "meetings/vexa-meetings.connection"), ("packages", "2_meetings/vexa.py")),
    "google-calendar": (("seed", "connectors/google-calendar.connection"),),
    "posthog": (("packages", "3_website/package.py"),),
    "github-people": (("packages", "3_github/sources.py"),),
}


def declarations(name: str) -> list:
    """every declaration of a Connection in this repository (one per package tree that carries it), else the unpackaged one"""
    if name not in PACKAGED:
        return [UNPACKAGED[name]]
    out = []
    for tree, rel in PACKAGED[name]:
        var, top = TREES[tree]
        path = top / rel
        if not path.is_file():
            pytest.skip("%s is not in %s (set %s)" % (rel, top, var))
        out.append(json.loads(path.read_text(encoding="utf-8")) if path.suffix == ".connection" else _classes(path)[name])
    return out


SERVICE_CALLS = sorted((n, c) for n, p in cx.load_pins().items() if "service" in p for c in p["service"]["calls"])
HOOKS = sorted(n for n, p in cx.load_pins().items() if "hook" in p)
PERSON_CALLS = sorted((n, c) for n, p in cx.load_pins().items() if "calls" in p for c in p["calls"])


@pytest.mark.parametrize("name,call", SERVICE_CALLS)
def test_each_service_call_pin_is_the_hash_of_its_declaration(name, call):
    want = cx.load_pins()[name]["service"]["calls"][call]
    for decl in declarations(name):
        assert sk.digest(decl["calls"][call]) == want


@pytest.mark.parametrize("name,call", PERSON_CALLS)
def test_each_person_call_pin_is_the_hash_of_its_declaration(name, call):
    """every declaration of a person-key Connection (the package's and the stand seed's) is the one the image pins (call_unpinned)"""
    want = cx.load_pins()[name]["calls"][call]
    for decl in declarations(name):
        assert sk.digest(decl["calls"][call]) == want


@pytest.mark.parametrize("name", sorted(n for n, p in cx.load_pins().items() if "calls" in p))
def test_each_person_pin_pins_every_call_its_declarations_make(name):
    """no call the declarations make today is left unpinned (it would be refused), and no pin names a call none declares"""
    for decl in declarations(name):
        assert set(decl["calls"]) == set(cx.load_pins()[name]["calls"]), name


@pytest.mark.parametrize("name", HOOKS)
def test_each_hook_pin_is_the_hash_of_its_connections_hook_block(name):
    want = cx.load_pins()[name]["hook"]
    for decl in declarations(name):
        assert sk.digest(decl["hook"]) == want


def test_every_pinned_declaration_is_accounted_for():
    assert {n for n, _ in SERVICE_CALLS} | set(HOOKS) | {n for n, _ in PERSON_CALLS} <= set(PACKAGED) | set(UNPACKAGED)
    assert set(UNPACKAGED).isdisjoint(PACKAGED)          # once a package declares it, the copy here goes


def test_the_pin_file_holds_no_declaration():
    """only hashes: no call's method, path, arguments or kept fields are copied into the image"""
    for name, p in cx.load_pins().items():
        for call, pin in {**(p.get("service") or {}).get("calls", {}), **p.get("calls", {})}.items():
            assert isinstance(pin, str) and len(pin) == 64, (name, call)
        assert "hook" not in p or (isinstance(p["hook"], str) and len(p["hook"]) == 64)


@pytest.mark.parametrize("pin", [{"hook": "a"}, {"hook": {"keep": ["id"]}}, {"hook": "a" * 64, "hand_out_to": ["browser-host"]}])
def test_a_bad_hook_pin_stops_the_boot(tmp_path, pin):
    p = tmp_path / "pins.json"
    base = {"host": None, "key_header": None} if "hand_out_to" in pin else {"host": "api.example.test", "key_header": None}
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"example": dict(base, **pin)}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)
