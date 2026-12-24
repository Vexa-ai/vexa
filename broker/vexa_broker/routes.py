"""The one route table (`broker-routes.v1.json`): every route this broker mounts, classed and owned.

Every send or credential hand-out route nothing owns was deleted from
the code, not switched off. What is left is listed in `broker-routes.v1.json`, each route with its class
(`send`, `credential-handout`, `other`) and its owner; a send or hand-out route also names the
ruling that allows it. `check_app` refuses an app whose route table differs from the list, or a
list with an unowned route, so a route added in code without a reviewed line here stops the boot
(and `tests/test_route_table.py` fails the build on the same). `VEXA_CONNECTIONS_ROUTES` names the
deployment and is required: unset refuses to start. A route serves the deployment `brain` unless its line lists others, and a
line's `needs` names the setting without which the route is not mounted: one for every deployment, or one for each it names.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

FILE = Path(__file__).with_name("broker-routes.v1.json")
CLASSES = ("send", "credential-handout", "other")
OWNED = ("send", "credential-handout")


def load(path: Path = FILE) -> dict:
    return json.loads(Path(path).read_text())


def problems(spec: dict) -> list:
    """Why ``spec`` may not be served: an unknown class, a route without an owner, a send or
    hand-out route without the ruling that allows it, or a route listed twice."""
    out, seen = [], set()
    for r in spec.get("routes") or ():
        pair = (r.get("method"), r.get("path"))
        name = f"{pair[0]} {pair[1]}"
        if pair in seen:
            out.append(f"{name}: listed twice")
        seen.add(pair)
        if r.get("class") not in CLASSES:
            out.append(f"{name}: class must be one of {', '.join(CLASSES)}")
        if not isinstance(r.get("owner"), str) or not r["owner"].strip():
            out.append(f"{name}: no owner")
        if r.get("class") in OWNED and (not isinstance(r.get("ruling"), str) or not r["ruling"].strip()):
            out.append(f"{name}: a {r.get('class')} route names the ruling that allows it")
    if not spec.get("routes"):
        out.append("no routes listed")
    return out


def pairs(spec: dict) -> set:
    return {(r["method"], r["path"]) for r in spec["routes"]}


def _needed(route: dict, deployment: str) -> str:
    """The setting ``route`` needs in ``deployment``; "" when it needs none."""
    needs = route.get("needs", "")
    return needs.get(deployment, "") if isinstance(needs, dict) else needs


def served(spec: dict, deployment: str, given=()) -> dict:
    """The routes of ``spec`` one broker mounts: its deployment's routes, less those whose needed setting is not in ``given``."""
    return {**spec, "routes": [r for r in spec["routes"] if deployment in r.get("deployments", ("brain",))
                               and _needed(r, deployment) in ("", *given)]}


def own_elsewhere(spec: dict, deployment: str):
    """Whether a method and path are a route of the deployment `own` that ``deployment`` does not have. Read from the list alone."""
    asked = [(r["method"], re.compile(re.sub(r"\{\w+\}", "[^/]+", r["path"]))) for r in spec["routes"]
             if "own" in r.get("deployments", ()) and deployment not in r["deployments"]]
    return lambda method, path: any(m == method and p.fullmatch(path) for m, p in asked)


def check_deployment(name: str, spec: dict) -> None:
    if name not in (spec.get("deployments") or ()):
        raise ValueError("VEXA_CONNECTIONS_ROUTES must name a deployment in broker-routes.v1.json: "
                         + ", ".join(spec.get("deployments") or ()))


def _pairs(route) -> set:
    """(method, path) per method; a route with no methods (a mount, a websocket) is recorded as
    ("*", path, kind) so it can never hide from the check. HEAD is folded into its GET only when the
    route has a GET: a HEAD-only route is a route of its own."""
    methods = getattr(route, "methods", None) or ()
    if not methods:
        return {("*", getattr(route, "path", "?"), type(route).__name__)}
    return {(m, route.path) for m in methods if not (m == "HEAD" and "GET" in methods)}


def table(app) -> set:
    """Every (method, path) the app answers, whatever the framework stores included routers as."""
    out: set = set()

    def walk(routes):
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                walk(inner.routes)
            else:
                out.update(_pairs(r))
    walk(app.router.routes)
    return out


def check_app(app, spec: dict) -> None:
    """Refuse an app whose routes are not exactly the owned list."""
    bad = problems(spec)
    served, listed = table(app), pairs(spec)
    bad += [f"{m} {p}: served but not in broker-routes.v1.json" for m, p, *_ in sorted(served - listed, key=str)]
    bad += [f"{m} {p}: listed but not served" for m, p in sorted(listed - served)]
    if bad:
        raise ValueError("route table refused: " + "; ".join(bad))
