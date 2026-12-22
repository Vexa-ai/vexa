"""pkg.identity_access · when the core's "a Identity record written or retired" moves nobody's access.

Every automation of a package runs as the package's one Identity (compiler.py, automation.v1 rule 2), whose body lists them
("shared"). Adding or renaming an automation rewrites that list, and the core's apply dry run, which cannot judge an Identity,
says access.unknown "a Identity record written or retired" (core/sql 84-apply.sql). This judges that one item, fail closed: it
says "neutral" only when every condition below holds, and then only that item is dropped from the install's words; any other
unknown, or any condition not met, stands as before and the install waits for a security review.

1. exactly one Identity is written, an edit of the package's own (one of its desired records): a new identity never qualifies;
2. only its "shared" list changes (kind, name, automation and every other field the same);
3. the apply adds no grant, membership or filing of that identity (as node or holder), and no one but the operator holds change
   on the Setup;
4/6. every automation added or changed runs as that identity, with its trigger's scope one of the package's own Collections;
4b. its trigger is on one of the package's own kinds, with no grant on the trigger;
5. every step of those automations is one that cannot move access: set_field on the trigger record of a field that names no
   access, sight, owner, group, grant or member; create of one of the package's own kinds, in (and also_in) the package's own
   Collections, with no such field in its body and every body value a literal (no copy from the trigger record). Any other action (link, unlink, grant, request, end, write_fact, ...), a step
   this cannot read, or a target it cannot name, is unknown;
7. the plan line lists every automation added or changed with its step actions (names only), for.
"""
import json
import re

IDENTITY_UNKNOWN = "a Identity record written or retired"
ACCESS_FIELD = re.compile(r"(^|[_.])(access|see|sees|seen|sight|owner|owners|owned|owned_by|group|groups|grant|grants|granted|"
                          r"member|members|membership|share|shared|holder|holders|change|changes|run_as|identity|keeps|same_as|"
                          r"audience|audiences|private|public|visibility|visible|reader|readers|writer|writers|role|roles)($|[_.])",
                          re.I)
SAFE = ("set_field", "create")


def as_dict(body):
    if isinstance(body, dict):
        return body
    try:
        out = json.loads(body)
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def record_id(item, B):
    """the id a desired item is written at (install.seed_id, its space already an id)"""
    from .install import space_key_id
    return space_key_id(item["space"], item["key"]) if item.get("space") else B.sid(item["key"])


def access_fields(body):
    return sorted(k for k in body if isinstance(k, str) and ACCESS_FIELD.search(k))


def literal_only(body):
    """every field of a create's body a plain literal (text, number, true/false, null, or a list of those): no copy, no now, no
    expression, nothing read from a record"""
    def plain(v):
        return v is None or isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and all(
            x is None or isinstance(x, (str, int, float, bool)) for x in v))
    return all(plain(v) for k, v in body.items() if k != "kind")


def step_of(s):
    """a step as automation.v1 holds it: the step itself, or {"step": ...} with a guard beside it"""
    if isinstance(s, dict) and isinstance(s.get("step"), dict):
        return s["step"]
    return s if isinstance(s, dict) else None


def step_why(step, own_kinds, own_collections):
    """None when the step cannot move access (condition 5), else why not"""
    if step is None:
        return "a step it cannot read"
    action = step.get("action")
    if action == "set_field":
        if step.get("on") != "record":
            return "set_field not on its record"
        fields = [step.get("field")] + ([step["newer"].get("field")] if isinstance(step.get("newer"), dict) else [])
        if any(not isinstance(f, str) or ACCESS_FIELD.search(f) for f in fields):
            return "set_field of an access field"
        return None
    if action == "create":
        body = step.get("body") if isinstance(step.get("body"), dict) else {}
        if not isinstance(body.get("kind"), str) or body["kind"] not in own_kinds:
            return "create of a kind the package does not ship"
        for where in ("in", "also_in"):
            if where in step and not (isinstance(step[where], str) and step[where] in own_collections):
                return "create %s a collection the package does not ship" % where
        if access_fields(body):
            return "create with an access field"
        if not literal_only(body):                      # a copy could carry a field of the trigger record into a
            return "create with a value that is not a literal"   # record a wider audience sees
        return None
    return "action %s" % json.dumps(action)[:40]


def judge(first, shown, facts, B, retire=()):
    """{neutral, why, automations: {key: [actions]}}: whether the one Identity the apply writes moves nobody's access. Anything
    it did not expect (a shape, an error) is not neutral: the unknown stands"""
    try:
        return judged(first, shown, facts, B, retire)
    except Exception as e:
        return {"neutral": False, "automations": {}, "why": "not judged: %s" % type(e).__name__}


def judged(first, shown, facts, B, retire=()):
    out = {"neutral": False, "automations": {}}

    def no(why):
        out["why"] = why
        return out

    desired = [first["apply"]["setup"]] + list(first["apply"]["desired"])
    mine = {d["key"] for d in desired}
    written = [op for op in shown if op.get("op") in ("node", "edit")]
    identities = [op for op in written if as_dict(op.get("body")).get("kind") == "Identity"]
    if len(identities) != 1:
        return no("%d Identity records written" % len(identities))
    ident = identities[0]
    if ident.get("key") not in mine:
        return no("the Identity is not one of the package's own records")
    if ident["op"] != "edit":
        return no("the Identity is new")
    current = B.read(ident["key"])
    if not current:
        return no("the Identity's current record is not readable")
    new, old = as_dict(ident["body"]), as_dict(current["body"])
    if {k: v for k, v in new.items() if k != "shared"} != {k: v for k, v in old.items() if k != "shared"}:
        return no("the Identity changes more than its shared list")
    iid = ident["id"]
    if not isinstance(retire, (list, tuple)) or any(not isinstance(r, dict) or r.get("kind") == "Identity" for r in retire):
        return no("an Identity is retired")
    access = (facts or {}).get("access") or {}
    if any(g.get("holder") == iid or g.get("node") == iid or g.get("key") == ident["key"] for g in access.get("grants") or []):
        return no("a grant of or on the Identity")
    if any(m.get("key") == ident["key"] for m in access.get("members") or []):
        return no("a membership of the Identity")
    if any(f.get("key") == ident["key"] for f in access.get("filings") or []):
        return no("a filing of the Identity")
    if access.get("setup_changed_by"):
        return no("someone besides the operator holds change on the Setup")

    by_key = {d["key"]: d for d in desired}
    own_kinds = {as_dict(d["body"]).get("name") for d in desired if as_dict(d["body"]).get("kind") == "Type"} - {None}
    own_collections = {record_id(d, B) for d in desired if as_dict(d["body"]).get("kind") == "Collection"}
    automations = [op for op in written if as_dict(op.get("body")).get("kind") == "Automation"]
    why = None
    for op in automations:
        body = as_dict(op["body"])
        steps = [step_of(s) for s in (body.get("steps") or []) + (body.get("on_fail") or [])]
        out["automations"][op["key"]] = [str(s.get("action", "?"))[:40] if isinstance(s, dict) else "?" for s in steps]
        if op["key"] not in by_key:
            why = why or "%s: not one of the package's own records" % op["key"]
        elif body.get("run_as") != iid:
            why = why or "%s: does not run as the package's identity" % op["key"]
        elif not (isinstance(body.get("trigger"), dict) and isinstance(body["trigger"].get("kind"), str)
                  and body["trigger"]["kind"] in own_kinds):
            why = why or "%s: its trigger is not on one of the package's own kinds" % op["key"]
        elif "grant" in body["trigger"]:
            why = why or "%s: its trigger carries a grant" % op["key"]
        elif not (isinstance(body.get("scope"), str) and body["scope"] in own_collections):
            why = why or "%s: its scope is not one of the package's own Collections" % op["key"]
        else:
            for s in steps:
                w = step_why(s, own_kinds, own_collections)
                if w:
                    why = why or "%s: %s" % (op["key"], w)
                    break
    if why:
        return no(why)
    out.update(neutral=True, why="only the package's identity list changes; every automation added or changed runs inside the "
                                 "package's own kinds and Collections with steps that move no access")
    return out


def unknown_left(unknown, judged):
    """the unknown access items that still stand: the Identity item drops only when judged neutral"""
    if judged and judged.get("neutral"):
        return [u for u in unknown if u != IDENTITY_UNKNOWN]
    return list(unknown)
