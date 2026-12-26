"""What only the installer can judge before it sends: the release beside what the brain already has in force.

    refuse_over_limits     an automation the worker would refuse to load for its size
    refuse_crowding        columns and sections packages add to one another's lists and pages: how many, and each once
    refuse_shared_provider a person's grant store (credential.provider) that another Connection in force names already
    provider_of            the package whose catalog says what a view may hold

What the brain judges itself, from what it holds: a name another package has, a version below the one in force, a package that is
lacking or still used, a record a person made at a package's key, an automation that can never run, a closed collection that
others can read, and whose access moves.
"""
import json

from pkg.read import Refused, core_automations
from pkg.release import read_alone
from pkg.words import KIND, contributions_of, names_of
from .beside import check_beside, joined_keys

CATALOG = "view.catalog"


def refuse_over_limits(limits, parts):
    """More steps than the brain's limits allow, raised by the automation's own needs only up to their ceilings: the worker's own rule,
    asked of the worker's own code. Without this the install passes, the worker refuses the automation, and nothing it should do happens.
    A brain whose limits cannot be read is not checked here; its worker still is."""
    values, ceilings = limits.get("values"), limits.get("ceilings") or {}
    if not isinstance(values, dict):
        return
    over, core = [], core_automations()
    for path, content in sorted(parts.items()):
        if not path.startswith("automations/") or path.endswith(".seed.json"):
            continue
        body = json.loads(content)
        name = body.get("name") or path
        allowed, why = core.effective(body, values, ceilings)
        if why:
            over.append("%s: %s" % (name, why))
            continue
        for field, limit in core.RAISE.items():
            have = len(body.get(field) or [])
            if isinstance(allowed.get(limit), int) and have > allowed[limit]:
                over.append("%s has %d %s, more than %s %d%s" % (name, have, field, limit, allowed[limit],
                                                                "" if allowed[limit] == values.get(limit) else " (raised by needs)"))
    if over:
        raise Refused("the worker would refuse: " + "; ".join(over) + ": split the automation, or raise it within the Limits record's ceilings")


def refuse_shared_provider(brain, made):
    """The broker runs one Connection for each credential provider, and for a provider two running Connections name it runs neither:
    so a coming Connection may not name a provider that a Connection in force names under another name, unless that one goes with
    this request (it is one of the coming packages' own, in the release they replace); nor may two coming Connections name one provider
    under two names, whichever packages of the request they are in."""
    coming, names = {}, set()
    for _, parts in made:
        package = json.loads(parts["release.json"])["package"]
        for path, text in parts.items():
            if path.startswith("connections/") and not path.endswith(".seed.json"):
                body = json.loads(text)
                names.add(body["name"])
                provider = (body.get("credential") or {}).get("provider")
                if provider in coming and coming[provider][1] != body["name"]:
                    raise Refused("%s's Connection %s and %s's Connection %s name the same credential provider %s: the broker runs one "
                                  "Connection a provider; where both are in force already, end one of the two packages first"
                                  % (coming[provider] + (package, body["name"], provider)))
                if provider:
                    coming[provider] = (package, body["name"])
    if not coming:
        return
    for _, parts in made:
        record = brain.read("installed:" + json.loads(parts["release.json"])["package"].lower(), here=True)
        held = brain.read("release:" + record["release"], ended=True, here=True) if record and record.get("release") else None
        names |= set(((held or {}).get("names") or {}).get("Connection", ()))
    for body in brain.every("Connection"):
        provider = (body.get("credential") or {}).get("provider")
        if provider in coming and body.get("name") not in names:
            package, name = coming[provider]
            raise Refused("%s's Connection %s names the credential provider %s, which the Connection %s in force names: the broker runs "
                          "one Connection a provider; end one of the two packages first" % (package, name, provider, body.get("name")))


def refuse_crowding(brain, made):
    """made: [(name, parts)] of this request. What a package in it adds counts as it will be, any other's as it is in force."""
    coming = {json.loads(parts["release.json"])["package"]: parts for _, parts in made}
    types = {"type:" + json.loads(text)["name"]: json.loads(text) for parts in coming.values() for path, text in parts.items()
             if path.startswith("types/") and not path.endswith(".seed.json")}

    def others_of(package):
        bodies = [body for body in brain.every(KIND) if body.get("package") not in coming]
        bodies += [body for name, parts in coming.items() if name != package for body in contributions_of(parts).values()]
        out = {}
        for body in bodies:
            if isinstance(body.get("part"), dict):
                out.setdefault((body["slot"], body.get("on")), []).extend((n, body.get("package")) for n in names_of(body) or () if isinstance(n, str))
        return out

    for package, parts in coming.items():
        check_beside(json.loads(parts["release.json"]), parts, lambda package=package: others_of(package),
                     lambda on: joined_keys(types.get(on) or brain.read(on) or {}))


def provider_of(brain, files_for):
    """The installed package that says what a view may hold, read as its release in force, or as this request brings it. None while none
    says so. Two are refused: one package provides it."""
    held = sorted(body["package"] for body in brain.every("Installed") if CATALOG in (body.get("provides") or ()))
    if len(held) > 1:
        raise Refused("%s is provided by %s on this brain; one package provides it" % (CATALOG, " and ".join(held)))
    return read_alone(held[0].lower(), files_for(held[0].lower())) if held else None
