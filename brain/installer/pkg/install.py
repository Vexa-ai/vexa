"""pkg.install · one package -> the core's own write operations (node, edit, link, unlink, fact), run as ONE batch: all or nothing.

The idea in one paragraph
-------------------------
The compiler gives the release's parts. The install writes each one the package seeds (Types, tools, Base's collections) at its
key: created when the key is new, edited at the revision it read when it changed, left alone when it is the same. Then it
applies the data policy to what is already in the brain: a record that does not fit its Type, or whose kind no installed
Type declares, is substrate, read-only and never drawn. Substrate moves one stage per install: elaborated once a live record
supersedes it (an agent rebuilt it), then marked for deletion once nothing but what superseded it links to it. Last it writes the release (the files and their hashes) and the package's
Installed record, filed in Packages, which is how the Shell finds it. The batch ends by landing the release's own Setup on "all"
(the link "all" -110-> setup), so the core checks the Kinds it carries from then on. Nothing here writes or opens a connection:
the server runs the ops through the core's write(), so every grant and rule of the core applies unchanged.

An install is refused, and nothing is written, when the release declares a name another installed package already declares
(a Type, Kind, Flow, Connection, tool or sidebar label) or a Kind or tool a Setup the brain serves already declares, when one of its automations could never fire (its identity may not
change its scope, or the Connection that sets it off is filed in nothing in its scope), or past the 10% gate without a yes.

    plan(name, files, B) -> {"ops": [...], "report": {...}}

B is what the install may read, as the caller, through the core:
    B.caller             the caller's id
    B.read(key)          {"id", "rev", "body"} of the caller's record at a key; None when there is none
    B.sid(key)           the id the caller's record at that key has, or will have
    B.of_kind(kind)      [every record of that kind the caller can see, as get_node answers it]
    B.get(record_id)     one record as get_node answers it, or None when the caller may not see it
    B.kind_counts()      {kind: how many records of it the caller can see}
"""
import datetime
import hashlib
import json
import os
import re

from . import census, contributions, livecore
from .compiler import SPACE_REF, compile_package
from .fits import fits as fits_of, over_gate, report, unreconciled
from .automations import SEALED
from .load import Refused, load
from .wire import Refused as WireRefused, space_key_id

SEED_KEY = re.compile(r"@seed:([A-Za-z0-9_:/.\-]+)")
SEED_BRACED = re.compile(r"@seed\{([A-Za-z0-9_:/.\-]+)\}")   # @seed{<key>}: the same id, closed, for text that goes on with a ':'
                                                              # (an own_key create's key, tool:<the Tool's id>:<word>: pkg/tools.py)
IDENTITY = re.compile(r"@identity:([A-Za-z0-9_:/.\-]+)")     # a package's automation identity, named by its anchor key automations:<folder>
LANDING = 110                                             # the core's landing link: scope -110-> setup (core/sql/21-b2-rules.sql)
EVERYONE = "00000000-0000-0000-0000-000000000001"       # the core's "all" holder
PACKAGES = "collection:packages"                          # Base's Packages collection: every Installed record is filed in it


# ── Plan ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def plan(name, files, B, deps=None, accept_misfits=(), apply=False):
    """The whole install of one package as core ops; any refusal and there is no plan, so nothing is written.
    deps(name) gives a used package's sources (compiled outside, from the author's disk); without it, the files of the
    release the brain has installed. accept_misfits: the kinds approved for making substrate past the 10% gate.
    apply: the package's own records go to the core's apply (out["apply"]: manager, setup, desired) instead of as ops, read by
    nobody here: the core diffs them in its own transaction. out["ops"] is then only what apply does not write (the data stages
    of people's records, the install's facts). out["apply"] is None, with out["apply_not"] saying why, when the install also
    retires, moves or ends what apply would retire on its own: the run then plans it the old way"""
    files = {path: (content.encode() if isinstance(content, str) else content) for path, content in files.items()}
    files = stamped(name, files, B, deps)               # the version is stamped here, at install, never in the PR
    origin = getattr(getattr(B, "client", None), "origin", None)
    if origin:                                          # what the core runs is the live brain's build, not the checkout's (livecore)
        livecore.use(origin)

    line = load(name, files).line
    uses = {used.lower() for used in (line.get("uses") or {})} | {"base", "shell"}

    def files_of(folder):
        if folder == name:
            return files
        if deps and folder not in uses:     # only named (an audience's gets): its sources must exist, it need not be installed
            return deps(folder)
        return used_package(B, folder, deps, line) if deps else installed_files(B, folder)

    parts = compile_package(files_of, name, lambda: catalog_holder(B, name, files))
    manifest = json.loads(parts["release.json"])
    release = "%s@%s" % (manifest["package"], manifest["version"])
    rep = {"package": manifest["package"], "version": manifest["version"], "digest": manifest["digest"],
           "created": [], "changed": [], "unchanged": []}

    current = B.read("installed:" + name)               # read with the warm: never a round of its own
    installed = json.loads(current["body"]).get("version") if current else None
    if hasattr(B, "keys") and installed and version_key(manifest["version"]) > version_key(installed):
        B.keys.setdefault("release:" + release, None)   # a version above the installed one has no release yet: a batch writes
                                                        # a release and its Installed record together, all or none
    if hasattr(B, "prefetch"):                          # every record the plan reads by key, read at once, not one by one
        common = ["operator:limits", WORKER_AUTOMATIONS]
        if current and installed != manifest["version"] and manifest.get("setup"):
            common.extend(["setup:%s/%s" % (name, installed), "setup:" + name])
            common.extend(sorted(automation_keys(parts)))
        keys = (["installed:" + name, "release:" + release, PACKAGES, manifest.get("setup") or PACKAGES]
                   + common
                   + [resolve(json.loads(parts[p])["key"], B) for p in parts if p.endswith(".seed.json") and "space" not in json.loads(parts[p])
                      and (not apply or json.loads(parts[p]).get("once"))]   # apply (want) reads only the once-seeded: in bulk too (calls: 7 reads one by one, 2.3 s)
                   + ["type:" + t for t in manifest["types"]] + ["kind:" + t for t in manifest["types"]])
        if getattr(B, "narrow", True) is False and hasattr(B, "prefetch_whole"):
            # A full recheck already needs every one of these kinds. The
            # independent key lookup can run during their first find pages.
            B.prefetch_whole(keys, [json.loads(c)["name"] for p, c in parts.items()
                                    if p.startswith("types/") and not p.endswith(".seed.json")])
        else:
            B.prefetch(keys)
    from .declarations import check_update
    for path, data in parts.items():
        if path.startswith("types/") and not path.endswith(".seed.json"):
            proposed = json.loads(data)
            existing = B.read("type:" + proposed["name"])
            if existing:
                check_update(as_dict(existing["body"]), proposed)
    scope = data_scope(name, manifest, parts, B, accept_misfits)
    if hasattr(B, "prefetch"):
        B.of_kind_all([json.loads(c)["name"] for p, c in parts.items() if p.startswith("types/") and not p.endswith(".seed.json")
                       and scope["since"].get(json.loads(c)["name"]) is None])
    check_version(B, name, manifest)
    check_names(B, manifest)
    check_limits(B, parts)
    check_account_new(B, manifest, parts)
    old_release = B.read("release:" + release)
    if old_release and json.loads(old_release["body"]).get("digest") != manifest["digest"]:
        raise Refused("release:%s is installed with other contents: a change needs a new version" % release)
    from . import access_plan                           # what may change who sees or changes records, said for the install wrapper:
    rep["access"] = access_plan.stated(name, parts, B, files_of, compile_package, installed_files,   # after the release's own
                                       lambda: catalog_holder(B, name, files))   # reads, so a batch's unwritten release stays unread

    types = [json.loads(content) for path, content in parts.items() if path.startswith("types/") and not path.endswith(".seed.json")]
    kind_parts = {json.loads(c)["name"]: json.loads(c) for p, c in parts.items() if p.startswith("kinds/") and not p.endswith(".seed.json")}
    narrowed = {body["name"]: scope["since"][body["name"]] for body in types if scope["since"].get(body["name"]) is not None}
    if narrowed and hasattr(B, "narrow_many"):          # every kind's narrow reads at once: read_kind then asks for nothing new
        B.narrow_many(narrowed, {kind: SUBSTRATE_WHERE for kind in narrowed})
    records = {body["name"]: read_kind(B, body, scope, kind_parts.get(body["name"])) for body in types}   # every record, or only
    live = {record["id"]: record for kind in records for record in records[kind] if substrate_stage(record, B) is None}   # what changed

    def live_data(kind):
        """only live data counts toward the gate: a record already substrate is not made read-only again"""
        return [{"id": record["id"], "body": as_dict(record["body"])} for record in records[kind] if record["id"] in live]

    kinds = {json.loads(content)["name"]: (path, json.loads(content)) for path, content in parts.items()
             if path.startswith("kinds/") and not path.endswith(".seed.json")}
    refusing = {kind_name: kind for kind_name, (_, kind) in kinds.items() if kind.get("mode") == "refuse"}
    rep["compatibility"] = compatibility = report(types, live_data)
    rep["unreconciled"] = unreconciled(types, live_data)
    for kind_name, kind in refusing.items():            # what the core's own check refuses counts toward the gate too
        add_kind_misses(compatibility, kind_name, kind, live_data(kind_name), manifest["version"])
    held = [kind for kind in over_gate(compatibility) if kind not in accept_misfits]
    if held:
        raise Refused("; ".join("%s: %d of %d records do not fit %s" % (
            kind, compatibility[kind]["misfit"], compatibility[kind]["nodes"], manifest["version"]) for kind in held))

    setup_key = manifest.get("setup")
    landed = bool(setup_key) and is_landed(B, B.sid(setup_key))
    parts = dict(parts)
    for kind_name, kind in refusing.items():            # refuse lands only where every node of the kind passes, substrate too
        waiting = [r["id"] for r in records.get(kind_name, []) if kind_misses(as_dict(r["body"]), kind)]
        if waiting:
            rep.setdefault("refuse_waits", {})[kind_name] = {"nodes": len(waiting), "first": waiting[:5]}
        current = B.read("kind:" + kind_name)
        landed_warn = landed and current is not None and json.loads(current["body"]).get("mode") != "refuse"
        if waiting and not landed or landed_warn:       # written in warn until none waits; once landed, as it landed
            parts[kinds[kind_name][0]] = json.dumps({k: v for k, v in kind.items() if k != "mode"}, ensure_ascii=False).encode()
            rep.setdefault("written_warn", []).append(kind_name)
    check_automations(parts, B)
    check_closed(parts, B)
    groups_made, groups_before = check_group_members(B, manifest, deps, name)
    contributions.check_installed(B, manifest, parts)    # the merged limits against other packages' live ones

    ops, desired = [], []
    for path in seeded_in_order(parts):
        part_seed = json.loads(parts[path + ".seed.json"])
        if apply:
            ops += want(desired, resolve(part_seed["key"], B), resolve(parts[path].decode(), B), part_seed, B, rep, release)
            continue
        ops += put(resolve(part_seed["key"], B), resolve(parts[path].decode(), B), part_seed, B, rep, release=release,
                   space=B.sid(part_seed["space"]) if part_seed.get("space") else None)

    supersedes = base_link_code(files_of, "Supersedes")
    ops += advance_ops(substrate_records(records, accept_misfits, B), B, rep, release, supersedes)
    touched = set()
    ops += misfit_ops(compatibility, live, B, rep, release, touched)
    ops += unowned_ops(types, B, rep, release, touched, accept_misfits)

    ops += move_automations(B, name, manifest, parts, rep)   # unlinks from the older Setup: apply adds links only, so after it
    ops += dropped_members(B, name, manifest, rep)          # the same: an identity's membership the release no longer declares
    ops += dropped_public(B, name, manifest, parts, rep)   # the same: "all"'s see on a seeded record no longer public
    added_members(B, manifest, rep)
    for key in groups_made:                                 # (a): this install makes it, or it is not its to make
        if not apply and not any(op.get("op") == "node" and op.get("key") == key for op in ops) \
                or apply and not any(d["key"] == key for d in desired):
            raise Refused("%s: members = [\"@automation\"] on %s, which this install was to make and does not" % (manifest["package"], key))
    made = sorted(set(groups_made) | set(groups_before) | set(own_groups_made(B, name, parts)))
    if made:
        manifest = dict(manifest, groups_made=made)         # carried in its release: the Groups this package made
    retiring = retire_tools(B, name, manifest, rep) + retire_automations(B, name, manifest, parts, rep, release) \
        + contributions.retire(B, name, manifest, rep, release) + end_worker_copies(B, manifest, parts, rep, release)
    ops += retiring
    installed_seed = {"see": ["all"], "change": ["@seed:operator:group"], "in": ["@seed:" + PACKAGES]}
    installed_text = resolve(json.dumps(installed_body(manifest, release, parts), ensure_ascii=False), B)   # @seed: ids
    if not old_release:                                    # a release is history, one record per version, owned by no Setup
        body = release_body(manifest, parts, B)
        ops += put("release:" + release, body, {"see": ["all"]}, B, rep)
        ops += unpublish_superseded(B, manifest, ["release:" + release, body.get("base")], rep)
    else:                                               # the release is written already (the same version again): only
        base = as_dict(old_release["body"]).get("base")
        ops += republish(B, ["release:" + release, base], rep)   # a reinstall of an older version: "all" sees it again
        ops += unpublish_superseded(B, manifest, ["release:" + release, base], rep)
                                                        # PKG_UNPUBLISH_ALL's sweep finds anything; the installed one is this one
    ops += put("installed:" + name, installed_text, installed_seed, B, rep)   # with apply too: in the batch after it, so a
    ops += filed_ops("installed:" + name, PACKAGES, B, rep)                     # failed batch never names a release not written
    ops = list({json.dumps(op, sort_keys=True): op for op in ops}.values())   # one link once: a seed's filing and filed_ops can both name it
    if manifest.get("held"):
        rep["held"] = [{"tool": h["name"], "gap": h["gap"], "why": h["why"]} for h in manifest["held"]]
    if manifest.get("held_automations"):                 # carried in the release, written nowhere: an older one stays as it ran
        rep["held_automations"] = [{"automation": h["name"], "gap": h["gap"], "why": h["why"]} for h in manifest["held_automations"]]
    if setup_key and not landed and not apply:           # last: the kinds and tools are in the setup before it lands
        ops.append({"op": "link", "src": EVERYONE, "dst": B.sid(setup_key), "kind": LANDING})
        rep["landed"] = setup_key
    out = {"ops": ops, "report": rep, "scope": scope_said(scope, parts, rep, refusing)}
    if apply:
        setup = next((d for d in desired if d["key"] == setup_key), None)
        out["apply"] = {"manager": manifest["package"], "setup": setup,
                        "desired": [d for d in desired if d is not setup]} if setup and not retiring else None
        if out["apply"] is not None and groups_made:      # apply upserts a key made between plan and write: the batch's create
            out["apply"] = None                             # is refused by the core then (Existing), so the batch way
            out["apply_not"] = "it makes a Group its identity joins (members = [\"@automation\"]): a create the core refuses if the key is taken"
        elif out["apply"] is None:
            out["apply_not"] = "it retires, moves or ends records itself" if retiring else "it has no Setup"
        elif not landed:
            rep["landed"] = setup_key
    from . import refs
    found, own = refs.references(parts), refs.names(parts)
    out["refs"] = {"names": sorted(map(list, found), key=str), "declares": sorted(map(list, own), key=str)}   # a run orders its landings by them
    nobody, absent = owners(B, found, own, deps)
    out["refs"]["absent"] = [[sort, what, *of] for (sort, what), of in sorted(absent.items(), key=str)]     # a run of several leaves out what it brings
    said = {"unfinished": unfinished(B, name, manifest["uses"], found), "no_owner": nobody, "absent": sorted(why for _, why in absent.values())}
    return dict(out, **{k: v for k, v in said.items() if v})


# ── Planning from what changed: which records of the release's kinds a plan reads ──────────────────────────────────────────
# A plan reads every record of the release's kinds for three things: the misfit check (fits.report, kind_misses), the
# substrate records it moves along (advance_ops), and the unreconciled report. After an install of release R, every live record
# of R's kinds fits R's Types: the install made each misfit substrate, or it was refused and wrote nothing. So when a Type's
# shape (its body but its version) and its Kind are what the last install checked, a record can only misfit if it was written
# since: the plan reads the records written since that install (the core's node.at, less MARGIN), and every record that holds a
# substrate fact (find where record.facts.substrate.at exists), and nothing else. Any misfit found that way, and the kind is
# read whole after all. Every other case reads every record, as before: no fact of the last install, one that is not the
# installed release's or not an installer's, a Type or Kind changed, a refuse-mode Kind (its write mode depends on the data),
# --accept-misfits, a brain that cannot narrow (no of_kind_since), and a kind not read whole for FULL_EVERY (a record that
# became visible to the installer since keeps its old node.at).

MARGIN = 6 * 3600              # seconds before the last install's fact: its plan ran before its write
FULL_EVERY = 24 * 3600         # every kind is read whole at least this often
SUBSTRATE_WHERE = {"all": [{"path": "record.facts.substrate.at", "op": "exists"}]}


def shape_of(path, content):
    """a part's shape digest: a Type's body but its version (which moves on every bump and decides no fit), any other part whole"""
    body = json.loads(content)
    if path.startswith("types/"):
        body = {k: v for k, v in body.items() if k != "version"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]   # 64 bits: kept small


from .fits import RULES as FIT_RULES                 # what fits reads of a field's spec, declared by fits itself


def fit_fields(fields):
    """a Type's (or a Shape's) fields as fits reads them: each field's name and its FIT_RULES, nested shapes alike; a note, a label
    or a view setting decides no fit. Anything not of the shape fits reads is kept whole, so it still counts as a change"""
    if not isinstance(fields, dict):
        return fields
    out = {}
    for name, spec in fields.items():
        if not isinstance(spec, dict):
            out[name] = spec
            continue
        rules = {k: spec[k] for k in FIT_RULES if k in spec}
        shape = rules.get("shape")
        if isinstance(shape, dict):
            rules["shape"] = fit_fields(shape)
        elif isinstance(shape, list):
            rules["shape"] = [fit_fields(x) if isinstance(x, dict) else x for x in shape]
        out[name] = rules
    return out


def fit_shape_of(content):
    """a Type's fit digest: only what fits.fits and fits.unreconciled read (its name, strict and fields). A Type edit elsewhere
    (its view, columns, labels) changes no record's fit, so it does not send the plan to read the kind whole (UI/UX's fixed trial,
    17 Dec 2026: 5.4 MB in 21 reads for a Type whose fields were the same)"""
    body = json.loads(content)
    fit = {"name": body.get("name"), "strict": body.get("strict"), "fields": fit_fields(body.get("fields"))}
    return hashlib.sha256(json.dumps(fit, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


FACT_PARTS_MAX = 300           # the package_installed fact keeps per-part digests up to this many parts, else their count only


def shapes_of(parts):
    return {path: shape_of(path, content) for path, content in sorted(parts.items())
            if path.startswith(("types/", "kinds/")) and not path.endswith(".seed.json")}


def parse_at(text):
    """an ISO time as the core writes it (2026-12-13T21:58:01.123+00:00, or ...Z), aware; None when it is not one"""
    if not isinstance(text, str):
        return None
    try:
        at = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else None


def data_scope(name, manifest, parts, B, accept_misfits=(), now=None):
    """{"since": {kind: the time from which its records are read, or None: every record}, "why": {kind: why it is read whole},
    "shapes": the release's Type and Kind shapes}: see above. Fails toward None (every record) on anything it cannot prove."""
    shapes = shapes_of(parts)
    types = {json.loads(c)["name"]: p for p, c in parts.items() if p.startswith("types/") and not p.endswith(".seed.json")}
    fit_shapes = {p: fit_shape_of(parts[p]) for p in types.values()}
    scope = {"since": {k: None for k in types}, "why": {}, "shapes": shapes, "fit_shapes": fit_shapes}

    def whole(why, kinds=types):
        for kind in kinds:
            scope["why"].setdefault(kind, why)
        return scope
    if accept_misfits:
        return whole("--accept-misfits")
    if getattr(B, "narrow", True) is False:
        return whole("a whole re-plan (the recheck beside)")
    if not all(hasattr(B, m) for m in ("of_kind_since", "of_kind_where", "installed_facts")):
        return whole("this brain reads no narrower")
    if all(kind in getattr(B, "kinds", {}) for kind in types):
        return whole("held already")                    # a brain kept between installs (the hot loop) holds every record
    current = B.read("installed:" + name)
    if not current:
        return whole("not installed")
    installed = as_dict(current["body"])
    who = installers(B)
    facts = [f for f in B.installed_facts(name) if f.get("by") in who and isinstance(f.get("body"), dict)
             and f["body"].get("kind") == "package_installed"]
    last = facts[0] if facts else None
    body = (last or {}).get("body") or {}
    at = parse_at((last or {}).get("at"))
    if not last or body.get("digest") != installed.get("digest") or body.get("version") != installed.get("version"):
        return whole("no package_installed fact of the installed release")
    if not isinstance(body.get("shapes"), dict) or at is None:
        return whole("the last install kept no shapes")
    now = now or (B.now() if callable(getattr(B, "now", None)) else datetime.datetime.now(datetime.timezone.utc))
    since = (at - datetime.timedelta(seconds=MARGIN)).isoformat()
    kept_fit = body.get("fit_shapes") if isinstance(body.get("fit_shapes"), dict) else None   # an install before fit_shapes: its
    for kind, path in types.items():                                                          # whole Type shape decides, as before
        kind_path = "kinds/%s.json" % kind
        if (kept_fit.get(path) != fit_shapes[path]) if kept_fit is not None else (body["shapes"].get(path) != shapes[path]):
            whole("its Type changed", [kind])
        elif kind_path in parts and body["shapes"].get(kind_path) != shapes.get(kind_path):
            whole("its Kind changed", [kind])
        elif kind_path in parts and json.loads(parts[kind_path]).get("mode") == "refuse" and kind not in (body.get("clean") or []):
            whole("a refuse-mode Kind the last install did not find clean", [kind])
        else:
            # whole_at is written by pkg, not by the core: one counts only when no later than its own fact's at (the core sets that)
            carried = [min(w, a) for f in facts for w, a in [(parse_at((f["body"].get("whole_at") or {}).get(kind)), parse_at(f.get("at")))]
                       if w is not None and a is not None]
            full = sorted((t for t in [parse_at(f.get("at")) for f in facts if ((f["body"].get("read") or {}).get(kind)) == "all"]
                           + carried if t is not None and t <= now), reverse=True)
            if not full or (now - full[0]).total_seconds() > FULL_EVERY:
                whole("not read whole in %d h" % (FULL_EVERY // 3600), [kind])
            else:
                scope["since"][kind] = since
                scope.setdefault("whole_at", {})[kind] = full[0].strftime("%Y-%m-%dT%H:%M:%SZ")   # carried on: the newest fact alone says it
    return scope


def read_kind(B, type_body, scope, kind_body=None):
    """the records of a kind the plan reads: every one, or (scope since) the ones written since and the ones holding a substrate
    fact, the substrate ones first in find's own order. A misfit among them, or (a refuse-mode Kind) one its Kind would refuse,
    substrate or not: every record after all"""
    kind = type_body["name"]
    since = scope["since"].get(kind)
    if since is None:
        return B.of_kind(kind)
    held = {}
    for record in B.of_kind_where(kind, SUBSTRATE_WHERE) + B.of_kind_since(kind, since):
        held.setdefault(record["id"], record)
    narrowed = list(held.values())
    live = [r for r in narrowed if substrate_stage(r, B) is None]
    refuse = (kind_body or {}).get("mode") == "refuse"
    if any(fits_of(as_dict(r["body"]), type_body) for r in live) or \
            (refuse and any(kind_misses(as_dict(r["body"]), kind_body) for r in narrowed)):
        scope["since"][kind] = None
        scope["why"][kind] = "a record written since does not fit"
        return B.of_kind(kind)
    return narrowed


def scope_said(scope, parts, rep=None, refusing=()):
    """what the plan read, for the line and the package_installed fact: per kind "all" or "since <time>", the shapes, and the
    refuse-mode Kinds it found clean (no record its Kind refuses, substrate or not, and no misfit): the next install reads
    only what is written since for those (the core refuses what does not fit a landed refuse-mode Kind)"""
    rep = rep or {}
    dirty = set(rep.get("refuse_waits") or {}) | {k for k, r in (rep.get("compatibility") or {}).items() if r.get("misfit")}
    return {"read": {k: ("all" if v is None else "since") for k, v in scope["since"].items()},
            "clean": sorted(k for k in refusing if k not in dirty),
            "since": {k: v for k, v in scope["since"].items() if v is not None}, "why": scope["why"], "shapes": scope["shapes"],
            **({"fit_shapes": scope["fit_shapes"]} if "fit_shapes" in scope else {}),
            **parts_said(parts)}


def parts_said(parts):
    """the per-part digests for the fact, bounded: 16 hex each, up to FACT_PARTS_MAX parts, else only how many (the release digest
    covers them all)"""
    kept = {path: hashlib.sha256(content).hexdigest()[:16] for path, content in sorted(parts.items()) if path != "release.json"}
    return {"parts": kept} if len(kept) <= FACT_PARTS_MAX else {"parts_count": len(kept)}


def filed_ops(key, collection, B, rep):
    """an existing record the collection does not hold is filed in it: Installed records made before Packages existed are
    otherwise never read (the sidebar reads the Shell's own entries from Packages)"""
    record, held = B.read(key), B.read(collection)
    if record is None or held is None or held["id"] in filed_in(B.get(record["id"]) or {}) or record["id"] in B.members(held["id"]):
        return []                                   # an ended record keeps its link: members() skips it, the link is still there (409)
    rep.setdefault("filed", []).append(key)
    return [{"op": "link", "src": record["id"], "dst": held["id"], "kind": "in"}]


def is_landed(B, setup_id):
    """the setup is landed on "all": a landing is never taken back, so once there it stays"""
    record = B.get(setup_id)
    return bool(record) and any(link.get("kind") == LANDING and link.get("dir") == "in" and link.get("id") == EVERYONE
                                for link in record.get("links", []))


def unlanded(B, name):
    """the version the brain's Installed record names when that version's Setup is written and not landed: an install that stopped
    between its write and its landing (a run that died, a landing that failed). It is unfinished, whatever Installed says. Else None"""
    installed = B.read("installed:" + name)
    version = as_dict(installed["body"]).get("version") if installed else None
    setup = version and B.read("setup:%s/%s" % (name, version))
    return version if setup and not is_landed(B, setup["id"]) else None


UNOWNED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "unowned.json")
# {package folder: [what is said]}: the references of 15 Dec 2026 that nobody declares (Calendar, Billing, Meetings). They are printed at every
# plan and let through; any other is refused. tests/refs_test.py holds the list to what the packages still refer to, so it only gets
# shorter; when it is empty, the file and this exception go


def known_unowned(name):
    return set(json.load(open(UNOWNED)).get(name, ()))


PART_OF = {"Automation": "automations", "Mapping": "mappings", "GlobalDeclaration": "declarations", "Connection": "connections", "Kind": "kinds",
           "Collection": "collections", "Group": "groups", "Type": "types", "Tool": "tools"}


def declared_on_brain(B, package, version, installed=None):
    """{(sort, name)}: what the brain says a version declares (pkg.refs): its release's names and LinkKinds, its Installed record's
    account.new keys, and the ids of the records its Setup holds"""
    from . import refs
    name = package.lower()
    release, setup = release_meta(B, "release:%s@%s" % (package, version)) or {}, B.read("setup:%s/%s" % (name, version))
    names, out = release.get("names") or {}, set()
    for sort, what in (("kind", "Type"), ("connection", "Connection"), ("tool", "tool")):
        out |= {(sort, n) for n in names.get(what, ())}
    out |= {("link", code) for code in release.get("links") or []}
    out |= {("account", key[len("account.new:"):]) for key in (installed or {}).get("declares") or {} if key.startswith("account.new:")}
    if setup:
        out |= {("id", i) for i in [setup["id"]] + list(B.members(setup["id"])) + refs.ID.findall(json.dumps(as_dict(setup["body"]).get("holds") or []))}
    return out


def parts_on_brain(B, name, version):
    """a written version's parts, as the brain holds them: what --land reads the references of, when nothing is compiled. Its Types and
    tools, what its Setup holds, and the Mappings its automations name; a record it seeded elsewhere is not among them"""
    release = release_meta(B, "release:%s" % (as_dict((B.read("installed:" + name) or {"body": "{}"})["body"]).get("release"))) or {}
    setup, out = B.read("setup:%s/%s" % (name, version)), {}

    def take(record):
        body = as_dict(record["body"]) if record else {}
        if body:
            out["%s/%s.json" % (PART_OF.get(body.get("kind"), "records"), record["id"])] = json.dumps(body, ensure_ascii=False).encode()
        return body

    names = release.get("names") or {}
    for key in ["type:" + n for n in names.get("Type", ())] + ["tool:%s/%s" % (name, n) for n in names.get("tool", ())]:
        take(B.read(key))
    for record_id in B.members(setup["id"]) if setup else ():
        body = take(B.get(record_id))
        for step in (body.get("steps") or []) if body.get("kind") == "Automation" else ():
            if isinstance(step.get("mapping"), str):
                take(B.get(step["mapping"]))
    return out


def brain_ids(found, B):
    """{(sort, name)} with each record named by its id on this brain, as declared_on_brain holds it -> {that: the name to say}"""
    out = {}
    for sort, name in found:
        if sort == "record":
            out[("id", B.sid(name))] = (sort, name)
        elif sort == "identity":
            out[("id", B.sid("automation-identity:" + B.sid(name)))] = (sort, name)
        else:
            out[(sort, name)] = (sort, name)
    return out


def unfinished(B, name, uses, found):
    """[{package, version, landed, names, uses}] of every other package whose installed version is written and not landed, where this
    release uses it or refers to something it declares (found: pkg.refs.references). names: what it refers to, as it is said. with: this
    package's own version, when that one is not landed either and needs this one in turn: neither lands alone"""
    from . import refs
    uses, out, ids = {used.lower() for used in uses}, [], None
    for record in B.of_kind("Installed"):
        installed = as_dict(record["body"])
        package = installed.get("package")
        if not package or package.lower() == name or not unlanded(B, package.lower()) or ended_setup(B, package.lower(), installed.get("version")):
            continue                                    # an ended Setup never lands: the package is not there (owners says so)
        ids = brain_ids(found, B) if ids is None else ids
        theirs = declared_on_brain(B, package, installed["version"], installed)
        named = sorted(refs.said(*said) for key, said in ids.items() if key in theirs)
        if named or package.lower() in uses:
            setups = [as_dict(s["body"]) for s in B.of_kind("Setup") if is_landed(B, s["id"])]
            live = max((s["version"] for s in setups if s.get("name") == package and isinstance(s.get("version"), int)), default=None)
            landed = live and "%d.%d.%d" % (live // 10000, live // 100 % 100, live % 100)   # compiler.setup_version
            out.append({"package": package, "version": installed["version"], "landed": landed, "names": named or ["its uses line"]})
            if needs_back(B, name, package, installed["version"]):
                out[-1]["with"] = unlanded(B, name)
    return out


def needs_back(B, name, package, version):
    """whether a written version of another package uses, or refers to something of, this one's version that is written and not landed"""
    from . import refs
    mine = unlanded(B, name)
    if not mine:
        return False
    installed, release = as_dict(B.read("installed:" + name)["body"]), B.read("release:%s@%s" % (package, version))
    if name in {used.lower() for used in (as_dict(release["body"]) if release else {}).get("uses") or {}}:
        return True
    theirs = brain_ids(refs.references(parts_on_brain(B, package.lower(), version)), B)
    return bool(set(theirs) & declared_on_brain(B, installed["package"], mine, installed))


DECLARED = {}              # (folder, hashes of all its declaration files) -> (what its source declares, its version): read once a run


def folder_names(files_of):
    """{folder: (what its source declares, its version)} for every package of the tree; one that does not load (someone's half-written
    folder, whatever is wrong with it: from disk, its files alone cannot be listed) declares nothing here, and is read again the next time"""
    from . import refs
    from .compiler import Packages
    packages, out = Packages(files_of), {}
    for folder in getattr(files_of, "names", lambda: ())():
        out[folder] = (set(), None)
        try:
            key = (folder, tuple(sorted((path, hashlib.sha256(data).digest())
                                        for path, data in (files_of(folder) or {}).items() if path.endswith(".py"))))
            if key not in DECLARED:
                package = packages.get(folder)
                DECLARED[key] = (refs.declared(package), package.line["version"])
            out[folder] = DECLARED[key]
        except Exception:
            pass
    return out


def ended_setup(B, name, version):
    """True when a package's installed version has a Setup that is ended: the package is not there, whatever Installed says"""
    setup = version and B.read("setup:%s/%s" % (name, version))
    return bool(setup) and bool((B.get(setup["id"]) or {}).get("ended"))


def owners(B, found, own, deps):
    """(no_owner, absent) of the names this release refers to and neither it nor the core declares. no_owner: nobody is known to
    declare it, no package on this brain and none in the tree. absent, {(sort, name): (the package's folder, what is said)}: its package
    is in the tree and not installed here, the version installed here does not have it, its Setup has ended, or it is this package's own
    and this release does not make it (an automation it holds back): let through, and said. A record named by its id is not asked about"""
    from . import refs
    core = refs.core_kinds()
    left = {(sort, name) for sort, name in set(found) - set(own)
            if not (sort == "id" or sort == "kind" and name in core or sort == "record" and name in refs.CORE_RECORDS)}
    if not left:
        return [], {}
    here = {str(i.get("package")).lower(): i for i in (as_dict(record["body"]) for record in B.of_kind("Installed"))}
    absent, mine = {}, next((name.split(":", 1)[1] for sort, name in own if sort == "identity"), None)
    key_of = {x: x[1] if x[0] == "record" else "automation-identity:" + B.sid(x[1]) for x in left
              if x[0] in ("record", "identity") and any(refs.in_folder(x[1], folder) for folder in {*here, mine})}
    if key_of:                                          # a key says whose record it is, not that the version here has it: the brain does
        B.prefetch(list(key_of.values()))
    missing = {x for x, key in key_of.items() if not B.read(key)}

    def theirs(names, folder):
        return {x for x in left if x in names or x[0] in ("record", "identity") and refs.in_folder(x[1], folder)}

    for folder, installed in here.items():
        if folder == mine:                              # what its older version declared, this one may have dropped: own says what it has
            continue
        release = release_meta(B, "release:%s" % installed.get("release")) or {}
        of, names = release.get("names") or {}, set()
        for sort, what in (("kind", "Type"), ("connection", "Connection"), ("tool", "tool")):
            names |= {(sort, n) for n in of.get(what, ())}
        names |= {("account", k[len("account.new:"):]) for k in installed.get("declares") or {} if k.startswith("account.new:")}
        names |= {("link", code) for code in release.get("links") or []}
        ended = ended_setup(B, folder, installed.get("version"))
        got = theirs(names, folder) - (set() if ended else missing)
        if ended:
            absent.update({x: (folder, "%s of %s: its Setup has ended" % (refs.said(*x), installed["package"])) for x in got})
        left -= got
    for folder, (names, version) in (folder_names(deps) if left and deps else {}).items():
        got = theirs(names, folder) if folder != mine else set()
        for x in got:
            if folder not in here:
                absent[x] = (folder, "%s of %s: not installed here" % (refs.said(*x), folder))
            elif x[0] != "record" or not B.read(x[1]):  # a record the brain has is not missing
                package, has = here[folder]["package"], here[folder].get("version")
                absent[x] = (folder, "%s: no such record of %s %s here" % (refs.said(*x), package, has) if x not in names else
                             "%s declares %s from %s in the tree; %s is installed here" % (package, refs.said(*x), version, has)
                             if not has or version_key(version) > version_key(has) else
                             "%s declares %s in the tree's %s; %s, installed here, does not" % (package, refs.said(*x), version, has))
        left -= got
    for x in [x for x in left if x in key_of]:          # this package's own, or of one that is here and not in the tree
        own_one = bool(mine) and refs.in_folder(x[1], mine)
        if x in missing:
            absent[x] = (mine if own_one else None, "%s: %s" % (refs.said(*x), "this release does not make it" if own_one else "no such record of its package here"))
        left.discard(x)
    return sorted(refs.said(*x) for x in left), absent


def waits_for(planned, run=()):
    """why a plan may not go in yet, or None. One that writes anything, landing or not: it refers to what nobody declares. One that lands:
    it uses, or refers to something of, a package that is written and not landed and that this run does not land itself (run: the
    packages it lands)"""
    if not planned["ops"]:
        return None
    name = planned["report"]["package"]
    lands = any(op.get("op") == "link" and op.get("kind") == LANDING for op in planned["ops"])
    why = ["%s needs %s %s (%s), which is written and not landed: finish %s first: %s" % (
        name, u["package"], u["version"], ", ".join(u["names"][:5]) + (" and %d more" % (len(u["names"]) - 5) if len(u["names"]) > 5 else ""),
        u["package"], "they need each other, so both at once: pkg install --land %s@%s %s@%s" % (u["package"].lower(), u["version"], name.lower(), u["with"])
        if u.get("with") else "install it, or pkg install --land %s@%s" % (u["package"].lower(), u["version"]))
        for u in planned.get("unfinished", ()) if lands and u["package"].lower() not in run]
    new = sorted(set(planned.get("no_owner") or ()) - known_unowned(name.lower()))
    if new:
        why.append("%s refers to %s, which neither a package nor the core declares: declare it, or take the reference out" % (name, ", ".join(new)))
    return "; ".join(why) or None


def add_kind_misses(compatibility, kind_name, kind, nodes, version):
    """a node the core's check of a refuse-mode Kind/2 refuses is a misfit, as fits() finds them: types too, not only fields"""
    entry = compatibility.setdefault(kind_name, {"version": version, "nodes": len(nodes), "misfit": 0, "share": 0.0, "misfits": []})
    found = {misfit["id"]: misfit for misfit in entry["misfits"]}
    for node in nodes:
        misses = kind_misses(node["body"], kind)
        if not misses:
            continue
        if node["id"] in found:
            found[node["id"]]["why"] += [m for m in misses if m not in found[node["id"]]["why"]]
        else:
            found[node["id"]] = {"id": node["id"], "why": misses}
            entry["misfits"].append(found[node["id"]])
    entry["misfit"] = len(entry["misfits"])
    entry["share"] = round(entry["misfit"] / entry["nodes"], 4) if entry["nodes"] else 0.0


def check_names(B, manifest):
    """no Type, Kind, Flow, Connection, tool or sidebar label another installed package already declares, and no Kind or tool
    a Setup the brain serves already declares: its keys and its tools' names are the brain's, one each, so a second package
    would take the first one's over"""
    mine = manifest["names"]
    brain_wide_alone(B, manifest)
    for record in B.of_kind("Installed"):
        installed = as_dict(record["body"])
        if installed.get("package") == manifest["package"]:
            continue
        theirs = names_declared(release_meta(B, "release:%s" % installed.get("release")) or {}, installed)
        for what, names in sorted(mine.items()):
            clash = sorted(set(names) & set(theirs.get(what, ())))
            if clash:
                raise Refused("%s: %s %s is already %s's" % (manifest["package"], what, ", ".join(clash), installed.get("package")))
    wanted = {"Kind": set(mine.get("Kind", ())) | set(mine.get("Type", ())), "tool": set(mine.get("tool", ()))}
    installed = B.read("installed:" + manifest["package"].lower())
    own = B.read("setup:%s/%s" % (manifest["package"].lower(), as_dict(installed["body"]).get("version"))) if installed else None
    held = setup_names(as_dict(own["body"])) if own else {"Kind": set(), "tool": set()}
    if not any(wanted[w] - held[w] for w in wanted):      # every name is one its own landed Setup already holds: nobody else's
        return
    for record in (B.every_setup() if hasattr(B, "every_setup") else B.of_kind("Setup")):                     # a name new to it: every Setup ever written, a dropped Kind's frozen one included
        setup = as_dict(record["body"])
        if setup.get("name") == manifest["package"]:      # this package's own Setups, an older release's included
            continue
        theirs = setup_names(setup)
        for what, names in (("Kind", wanted["Kind"]), ("tool", wanted["tool"])):
            clash = sorted(set(names) & theirs[what])
            if clash:
                raise Refused("%s: %s %s is already declared by the Setup %s (%s): the package starts beside it under a name "
                              "of its own" % (manifest["package"], what, ", ".join(clash), json.dumps(setup.get("name")), record["id"]))


def brain_wide_alone(B, manifest):
    """under a shared brain lock (installs of other packages run beside this one) a plan adds or removes no brain-wide name
    (Type, Kind, Flow, Connection, tool, label) and no provides role: two installs adding the same new name would each pass
    check_names against a brain holding neither. One that does is refused before anything is written,
    and the caller plans it again holding the brain lock alone"""
    from .hot import brain_lock_mode, BRAIN_WIDE
    if brain_lock_mode() != "shared":
        return
    if manifest.get("provides"):                        # a role every other compile reads (view.catalog): never beside others,
        raise Refused("%s: %s (it provides %s)" % (manifest["package"], BRAIN_WIDE, ", ".join(manifest["provides"])))   # even unchanged
    norm = lambda names: {k: sorted(set(v)) for k, v in (names or {}).items() if v}
    record = B.read("installed:" + manifest["package"].lower())
    body = as_dict(record["body"]) if record else {}
    before = names_declared(release_meta(B, "release:%s" % body.get("release")) or {}, body) if record else {}
    if norm(manifest["names"]) != norm(before) or sorted(manifest.get("provides") or ()) != sorted(body.get("provides") or ()):
        raise Refused("%s: %s (its plan adds or removes a brain-wide name or role)" % (manifest["package"], BRAIN_WIDE))


def core_constant(name, path=("api", "connections.py")):
    """a number the pinned core sets (brain/core, as bin/materialise writes it), read from its source, never copied here: None
    when that core does not set it. A core file that cannot be read is refused (fail-closed), never read as 'no cap'"""
    import ast
    from .corepath import core_path
    try: tree = ast.parse(open(core_path(*path)).read())
    except OSError as e: raise Refused("pkg reads %s from the pinned core's %s, and cannot read it (%s): run bin/materialise" % (name, "/".join(path), e.strerror or e))
    for node in tree.body:
        if not isinstance(node, ast.Assign): continue
        for target in node.targets:
            names = [t.id for t in target.elts] if isinstance(target, ast.Tuple) else [getattr(target, "id", None)]
            values = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
            if name in names and len(values) == len(names) and isinstance(values[names.index(name)], ast.Constant):
                return values[names.index(name)].value
    return None


def landed_declarations(B, package):
    """{key: [packages]} of every GlobalDeclaration filed in a Setup landed on "all", this package's own Setups left out (the
    release's Setup takes their place)"""
    out, setups = {}, {}
    for record in B.of_kind("GlobalDeclaration"):
        body = as_dict(record.get("body"))
        for setup_id in filed_in(record):
            if setup_id not in setups:
                setup = B.get(setup_id)
                setups[setup_id] = as_dict(setup.get("body")).get("name") if setup and is_landed(B, setup_id) else None
            if setups[setup_id] and setups[setup_id] != package and isinstance(body.get("key"), str):
                out.setdefault(body["key"], []).append(setups[setup_id])
    return out


def key_givers(B, names, landing=()):
    """{package: {others of these packages whose landed version still holds a key this one declares}}: the key moves between them, and the
    core lands the taker only after the giver's version without it. names: folders, written or planned; landing: the Setups about to land"""
    declares = {n: set(as_dict((B.read("installed:" + n) or {"body": "{}"})["body"]).get("declares") or {}) for n in names}
    if not any(declares.values()):
        return {}
    landed = {}                                         # each one's newest landed Setup
    for setup in B.of_kind("Setup"):
        body = as_dict(setup["body"])
        name, version = str(body.get("name")).lower(), body.get("version")
        if name in declares and setup["id"] not in landing and isinstance(version, int) and version > landed.get(name, (0, None))[0] and is_landed(B, setup["id"]):
            landed[name] = (version, setup["id"])
    holds = {}
    for name, (_, setup_id) in landed.items():
        records = [as_dict(r["body"]) for r in B.get_many(B.members(setup_id)) if r]
        holds[name] = {r["key"] for r in records if r.get("kind") == "GlobalDeclaration" and isinstance(r.get("key"), str)}
    givers = {n: {o for o in holds if o != n and holds[o] & declares[n]} for n in names}
    return {n: g for n, g in givers.items() if g}


def check_account_new(B, manifest, parts):
    """what a new account gets is every account.new:<key> declared on the brain, at most the core's NEW_ACCOUNT_MAX of them; past it
    the core gives every new account nothing at all (connections.new_account answers ()). So a release whose account.new keys,
    with the ones other packages have landed, would pass the pinned core's cap is refused, and nothing is written. And a declared key,
    of any sort, is one package's: the core refuses the second one's landing, so it is refused here, before its records are written"""
    said = {resolve(key, B): key for key in release_declares(parts)}     # as the brain holds it, account.right:accounts:<id> -> as the source says it
    mine = set(said)
    for record in B.of_kind("Installed") if mine else ():   # written or landed, and those this run writes before this one
        other = as_dict(record["body"])
        both = mine & set(other.get("declares") or {})
        if both and other["package"] != manifest["package"] and not ended_setup(B, other["package"].lower(), other.get("version")):
            raise Refused("%s declares %s, which %s %s declares already: a key is one package's (one that gives it up goes in first)" % (
                manifest["package"], ", ".join(sorted(said[k] for k in both)), other["package"], other.get("version")))
    mine = {k for k in mine if k.startswith("account.new:")}
    if not mine: return
    cap = core_constant("NEW_ACCOUNT_MAX")
    if cap is None: return                              # a core that gives new accounts nothing declared has no such cap
    theirs = {k: v for k, v in landed_declarations(B, manifest["package"]).items() if k.startswith("account.new:")}
    keys = mine | set(theirs)
    if len(keys) > cap:
        raise Refused("%s: account.new would hold %d keys, past the core's cap of %d (NEW_ACCOUNT_MAX), so every new account "
                      "would get nothing: this release declares %s; landed: %s" % (manifest["package"], len(keys), cap,
                      ", ".join(sorted(mine)), ", ".join("%s (%s)" % (k, "/".join(sorted(set(v)))) for k, v in sorted(theirs.items())) or "none"))


def setup_names(setup):
    """the Kinds and tools a Setup the brain serves declares, in every shape it holds them: pkg's own (top-level kinds and
    tools), and Setup/1 and Setup/2 (declares.kinds as {name: spec} or as a list of names or of {kind or name, ...}; tools
    top-level or under declares). Every Setup the caller sees counts, landed or not: the core serves an older Setup's kinds and
    tools by visibility, and its landing link from "all" is not readable to every caller."""
    declares = setup.get("declares") if isinstance(setup.get("declares"), dict) else {}

    def named(value):
        if isinstance(value, dict):
            return {k for k in value if isinstance(k, str)}
        out = set()
        for item in value if isinstance(value, list) else ():
            if isinstance(item, str):
                out.add(item)
            elif isinstance(item, dict) and isinstance(item.get("kind") or item.get("name"), str):
                out.add(item.get("kind") or item.get("name"))
        return out
    return {"Kind": named(setup.get("kinds")) | named(declares.get("kinds")),
            "tool": named(setup.get("tools")) | named(declares.get("tools"))}


def release_meta(B, key):
    """another package's release as a plan reads it (wire.LiveBrain.release_meta: names, uses, types, links, not its files)"""
    if hasattr(B, "release_meta"):
        return B.release_meta(key)
    record = B.read(key)
    if not record:
        return None
    from . import refs
    body = as_dict(record["body"])
    meta = {k: body.get(k) for k in ("package", "version", "names", "uses", "types")}
    meta["links"] = sorted(refs.link_codes((body.get("files") or {}).get("package.py") or ""))
    return meta


def names_declared(release, installed):
    """the names an installed release declares: its own list, or for a release written before there was one, its Types (and
    their Kinds) and its sidebar labels"""
    if isinstance(release.get("names"), dict):
        return release["names"]
    types = release.get("types") or []
    labels = [e.get("label") for section in installed.get("sidebar") or [] for e in section.get("entries") or []]
    return {"Type": types, "Kind": types, "label": labels}


def check_automations(parts, B):
    """an automation that could never fire is refused: its identity may change its scope (the install gives it that right on the
    package's own Collection, or the brain already holds it), and a Connection that sets it off is filed in that scope"""
    seeds = {seed_ref(json.loads(parts[path])): json.loads(parts[path]) for path in parts if path.endswith(".seed.json")}
    for path in sorted(parts):
        if not (path.startswith("automations/") and not path.endswith(".seed.json")):
            continue
        body = json.loads(parts[path])
        where = "%s (%s)" % (body.get("name"), path)
        scope, identity = body.get("scope"), body.get("run_as")
        own = isinstance(scope, str) and scope in seeds and identity in seeds[scope].get("change", [])
        if not own:
            scope_id, holder = resolve(scope, B), resolve(identity, B)
            if not B.get(scope_id):
                raise Refused("%s: its scope %s (%s) is no record this brain holds and this install makes none, so it could never "
                              "write there" % (where, scope, scope_id))
            made_here = holder in {seed_id(sd, B) if sd.get("space") else B.sid(resolve(sd["key"], B)) for sd in seeds.values() if sd.get("key")}
            if not made_here and not B.get(holder):
                raise Refused("%s: its identity %s (%s) is no record this brain holds and this install makes none"
                              % (where, identity, holder))
            if not holds_change(B, scope_id, holder, groups=not made_here or bool(B.get(holder))):
                raise Refused("%s: its identity %s may not change its scope %s, so it could never write there"
                              % (where, identity, scope))
        from .automations import hook_connection
        hooked, connection = hook_connection(body)
        if not hooked:
            continue
        if connection is None:
            raise Refused("%s: set off by a Connection, it names none (when fact.connection == <its name>)" % where)
        filed = scope in (seeds.get("@seed:connection:" + connection) or {}).get("in", [])
        if not filed:
            record = B.get(B.sid("connection:" + connection))
            filed = bool(record) and resolve(scope, B) in filed_in(record)
        if not filed:
            raise Refused("%s: the Connection %s is filed in nothing in its scope, so its events never reach it" % (where, connection))


def check_closed(parts, B):
    """a Collection declared closed = {group id: [member ids]} is refused, the whole install with it, while anyone else could read
    it: it may be held by whoever installs it, the package's own identity (the seed names it) and those groups; a group only with
    those members, by its own history of who joined; and it is filed in no other collection, whose holders would read it too.
    A holder declared with no members ({id: []}) is one Person who holds it alone, not a group: the installer may not read a Person
    (its node is that person's), so it is not read when the core says so (its grant here is marked readable: false); one that can be
    read must show no member at all. Anything else about it refuses, as for a group (closed_person)."""
    for path in sorted(parts):
        if not path.endswith(".seed.json"):
            continue
        part_seed = json.loads(parts[path])
        if "closed" not in part_seed:
            continue
        key, closed = part_seed["key"], part_seed["closed"]
        record = B.get(seed_id(part_seed, B))
        if not record:
            continue
        refuse = lambda why: Refused("%s is closed: %s" % (key, why))
        allowed = {B.caller} | set(closed) | {holder_of(h, B) for h in part_seed.get("change", [])}
        others = sorted({g.get("holder") or g.get("src") for g in record.get("grants") or []} - allowed)
        if others or record.get("grants_hidden"):
            raise refuse("held by %s" % (", ".join(others) or "someone this sign-in may not see"))
        if filed_in(record):
            raise refuse("it is filed in another collection, whose holders would read it")
        held = {(g.get("holder") or g.get("src")): g for g in record.get("grants") or []}
        for group, members in closed.items():
            if not members:
                closed_person(group, held, B, refuse)
                continue
            known = B.full(group) if hasattr(B, "full") else B.get(group)   # its member facts are counted: read whole
            if not known and group not in {g.get("holder") or g.get("src") for g in record.get("grants") or []}:
                continue                                           # not made yet, or it holds nothing here
            if not known:
                raise refuse("its group %s is not to be read" % group)
            # kind 1 is the core's member link, dst the group's own side. A member added by hand reads as added by whoever added it,
            # so the count says it too
            joined = [f for f in known.get("facts") or [] if f.get("source") == "core" and isinstance(f.get("body"), dict)
                      and f["body"].get("op") == "link.add" and f["body"].get("kind") == 1 and f["body"].get("side") == "dst"]
            if len(joined) > len(members) or {f.get("by") for f in joined} - set(members):
                raise refuse("its group %s has a member it does not name" % group)


def closed_person(holder, held, B, refuse):
    """check_closed: a holder declared as one Person ({id: []}). Not holding the record: nothing to judge. Holding it: either the core
    marks it unreadable to the installer (a Person's node is its own; the grant's readable is exactly false), or it reads and has
    no member joined to it (a group named as a Person refuses). Unknown (no readable field and not readable here) refuses."""
    g = held.get(holder)
    if g is None:
        return
    known = B.full(holder) if hasattr(B, "full") else B.get(holder)
    if not known:
        if g.get("readable") is False:
            return                                                 # the core says: not the installer's to read, as a Person is
        raise refuse("its holder %s is named as a person but is not to be read, and the core does not say why" % holder)
    if any(f.get("source") == "core" and isinstance(f.get("body"), dict) and f["body"].get("op") == "link.add"
           and f["body"].get("kind") == 1 and f["body"].get("side") == "dst" for f in known.get("facts") or []):
        raise refuse("its holder %s is named as a person but has members" % holder)


def filed_in(record):
    """the collections a record is filed in: get_node's filed_in ({dst}), and `in` links where a reader lists them as links"""
    return ({f.get("dst") for f in record.get("filed_in") or []}
            | {l.get("id") for l in record.get("links") or [] if l.get("kind") == "in" and l.get("dir") == "out"})


def missing_grant_ops(part_seed, record, B):
    """what a part's seed names that an existing record lacks: an adopted record (a Group, a Collection kept at the running
    brain's key) gets the grants and filing its package needs, as a created one does. Never ends anything. A change its holder
    already has through a Group it is a member of (one hop, as the core reads it: holds_change) is held, not missing: Billing's
    identity changes billing:accounts through billing:group, and a direct grant there could only be written by a member of that
    group, so the install was refused for a right the identity already had (Billing 1.8.0, 14 Dec 2026)."""
    have = {((g.get("holder") or g.get("src")), g.get("kind")) for g in record.get("grants") or [] if not g.get("until")}
    filed = filed_in(record)
    ops = []
    for op in grant_ops(part_seed, record["id"], B):
        if op["kind"] == "in":
            if op["dst"] not in filed:
                ops.append(op)
        elif op["kind"] == "member":
            if op["dst"] not in set(B.groups_of(record["id"])):
                ops.append(op)
        elif op["kind"] == "change" and holds_change(B, record["id"], op["src"]):
            continue
        elif (op["src"], op["kind"]) not in have and not (op["kind"] == "see" and (op["src"], "change") in have):
            ops.append(op)
    return ops


def check_group_members(B, manifest, files_of=None, name=None):
    """a Group's members = ["@automation"] puts the package's identity only in a Group this
    package made. An allow list, decided by the folder:
      (a) the Group's key holds no record yet: this install makes it (and the batch's node op is refused by the core if the key is
          taken by the time it is written: Existing, the whole batch rolled back), and the release records the key as made; or
      (b) the Group is there and this package made it: its key is the folder's default (group:<folder>/<name>), or one the
          installed release of this folder lists as made (`groups_made`, carried forward release to release). That release is read
          only through installed:<folder> at the installer's own keys, with installed:<folder>, its release and its Setup
          (setup:<folder>/<version>, landed on "all") each last written by an installer (installers(): the operator side);
          a Setup's `owns` or `holds` never counts as made (it lists adopted keys too).
    Refused also, whatever the case: any other package's Setup ever written (ended ones included, find ended=1) owns or holds
    the key or the identity (fail closed: a stray Setup only refuses more); another package of the tree declares a Group at the
    key; the Group is no Group, filed in a collection, or itself a member of another Group (sight passes through it); the package's
    name is not its folder's (the compiler refuses it too). Run in plan(), before the ops and apply's input, so both paths have it.
    Returns the keys (a) makes now and the keys made before, for the release's groups_made."""
    pairs = manifest.get("members") or []
    if not pairs:
        return [], []
    said = manifest["package"]
    if name is None or str(said).lower() != name:
        raise Refused('%s: members = ["@automation"] needs the package named as its folder (%s): what it owns is read by the folder'
                      % (said, name))
    before = made_before(B, name)
    setups = [r for r in ever_of_kind(B, "Setup") if r]

    def claims(key, record_id):
        """{Setup name} of every Setup, ended ones too, whose owns lists key or whose holds lists record_id, but this folder's own
        (own_setup: at setup:<folder>/<its version>): a Setup another folder wrote under this package's name claims too"""
        out = set()
        for setup in setups:
            body = as_dict(setup.get("body"))
            if own_setup(B, name, setup):
                continue
            if key in (body.get("owns") or []) or record_id and record_id in (body.get("holds") or []):
                out.add("%s (%s)" % (body.get("name"), setup["id"]))
        return out
    tree = tree_groups(files_of, name) if files_of else {}
    made_now, proven = [], []
    for identity_key, group in pairs:
        identity = B.read(resolve(identity_key, B))
        other = claims(resolve(identity_key, B), identity and identity["id"])
        if other:
            raise Refused("%s: its automation identity %s is held by the Setup of %s: a package puts only its own identity in its Group"
                          % (said, identity_key, ", ".join(sorted(other))))
        if group in tree:
            raise Refused("%s: members = [\"@automation\"] on %s, a Group %s declares too" % (said, group, ", ".join(sorted(tree[group]))))
        found = B.read(group)
        by = claims(group, found and found["id"])
        if by:
            raise Refused("%s: members = [\"@automation\"] on %s, which the Setup of %s owns or owned (ended ones count: its Group keeps "
                          "what people shared there): a package puts its identity only in its own Group" % (said, group, ", ".join(sorted(by))))
        if found is None:
            made_now.append(group)                          # (a) no record yet: this install makes it, as its own
            continue
        if group not in before:                             # the default key group:<folder>/<name> too: no pass without proof
            if not made_in_first_install(B, name, said, group, found):
                raise Refused("%s: members = [\"@automation\"] on %s, a Group already on this brain that this package did not make "
                              "(no installed release of %s lists it as made, and the core's records do not show its first install "
                              "made it): a package puts its identity only in a Group it made" % (said, group, name))
            proven.append(group)                            # read once: this release records it in groups_made
        if as_dict(found["body"]).get("kind") != "Group":
            raise Refused("%s: members = [\"@automation\"] on %s, which is no Group on this brain" % (said, group))
        if filed_in(B.get(found["id"]) or {}):
            raise Refused("%s: members = [\"@automation\"] on %s, which is filed in a collection" % (said, group))
        if readable_groups(B, found["id"]):
            raise Refused("%s: members = [\"@automation\"] on %s, which is itself a member of another Group: its identity would see "
                          "what that Group sees" % (said, group))
    return made_now, before + proven


def own_setup(B, name, setup):
    """True when a Setup record is this folder's own: its id is the installer's setup:<folder>/<version> for the version its body
    says (Setup.version = major*10^4 + minor*10^2 + patch, compiler.setup_version), never by the name it carries"""
    number = as_dict(setup.get("body")).get("version")
    if not isinstance(number, int) or isinstance(number, bool) or not 0 < number <= 1000000:
        return False
    return setup.get("id") == B.sid("setup:%s/%d.%d.%d" % (name, number // 10000, number // 100 % 100, number % 100))


def live_release(B, key):
    """a release record as the brain holds it now (by id, never pkg's disk cache of releases, which any process of the account
    can write): {"id", "rev", "body", "by"} or None"""
    record = B.get(B.sid(key))
    return None if record is None else {"id": record["id"], "rev": record.get("rev"), "body": record["body"], "by": record.get("by")}


def core_create(record):
    """the core's own node.create fact of a record (07-record.sql: source core, body.op node.create, by the creator, at the
    transaction's now()), or None when it is not there exactly once"""
    found = [f for f in (record or {}).get("facts") or []
             if f.get("source") == "core" and as_dict(f.get("body")).get("op") == "node.create"]
    return found[0] if len(found) == 1 else None


def made_in_first_install(B, name, said, group_key, group):
    """for a Group made before groups_made existed (an older website:group): package `said`
    made it only when ALL hold, read from the core's own records:
      · its node.create was written by an installer, at its key (the create fact keeps the key, in no space), in the same
        transaction as the node.create of the package's first Setup (setup:<folder>/<version>, its create also by an installer):
        both facts carry the transaction's now() as `at`, so the same `at` is the same transaction;
      · its key was among that release's desired keys: the first Setup lists it (owns) or holds its id, that Setup last written
        by an installer;
      · every revision of the Group since was written by an installer (each node.edit fact, and the record's own by);
      · no other Setup ever owned or held it (check_group_members has refused that already).
    A brain client that cannot read a record whole answers no"""
    if not hasattr(B, "full"):
        return False
    who = installers(B)
    whole = B.full(group["id"]) or {}
    create = core_create(whole)
    body = as_dict(create.get("body")) if create else {}
    if not create or create.get("by") not in who or body.get("key") != group_key or body.get("space") or not create.get("at"):
        return False
    edits = [f for f in whole.get("facts") or [] if f.get("source") == "core" and as_dict(f.get("body")).get("op") == "node.edit"]
    if whole.get("by") not in who or any(f.get("by") not in who for f in edits):
        return False
    firsts = []
    for setup in ever_of_kind(B, "Setup"):
        if not setup or not own_setup(B, name, setup):
            continue
        made = core_create(B.full(setup["id"]) or {})
        key = as_dict(made.get("body")).get("key") if made else None
        if made and isinstance(key, str) and key.startswith("setup:%s/" % name) and made.get("by") in who:
            firsts.append((made.get("id"), made, setup))
    if not firsts:
        return False
    _, made, setup = min(firsts, key=lambda x: (x[0] is None, x[0] or 0))
    sb = as_dict((B.full(setup["id"]) or {}).get("body"))
    return (made.get("at") == create.get("at") and (B.get(setup["id"]) or {}).get("by") in who
            and (group_key in (sb.get("owns") or []) or group["id"] in (sb.get("holds") or [])))


def installed_release(B, name):
    """(installed body, release body) of the folder's installed release, read only at the installer's own keys and only when
    installed:<folder>, its release and its Setup (setup:<folder>/<version>, landed on "all") were each last written by an
    installer; (None, None) when nothing is installed. Anything else refuses: a release that cannot be read, or records written
    by anyone else, is no evidence of what this package made or wrote"""
    current = B.read("installed:" + name)
    if not current:
        return None, None
    who, installed = installers(B), as_dict(current["body"])
    release, version = installed.get("release"), installed.get("version")
    record = live_release(B, "release:%s" % release) if release else None
    setup = B.read("setup:%s/%s" % (name, version)) if version else None
    why = ("installed:%s names no release" % name if not release else
           "release:%s is not there to read" % release if not record else
           "setup:%s/%s is not there" % (name, version) if not setup else None)
    if why is None:
        writers = {k: (B.get(r["id"]) or {}).get("by") for k, r in (("installed", current), ("release", record), ("setup", setup))}
        wrong = sorted(k for k, w in writers.items() if w not in who)
        if wrong:
            why = "%s last written by someone other than an installer" % ", ".join(wrong)
        elif str(installed.get("package") or "").lower() != name:
            why = "installed:%s names package %s" % (name, installed.get("package"))
        elif not is_landed(B, setup["id"]):
            why = "setup:%s/%s is not landed" % (name, version)
    if why:
        raise Refused("%s: what its installed release made and wrote cannot be read (%s), so its member links are not judged: "
                      "refused, fail closed" % (name, why))
    return installed, as_dict(record["body"])


def own_groups_made(B, name, parts):
    """the package's own Group keys it makes in this install (no record there yet), and those its installed release already lists
    as made, carried forward when that release was last written by an installer: every package, members or not, so a Group made
    before a members = ["@automation"] is added stays its own (the batch's node op is refused by the core if the key is taken by
    then)"""
    keys = [json.loads(c)["key"] for p, c in parts.items() if p.startswith("groups/") and p.endswith(".seed.json")]
    made = [k for k in keys if "@" not in k and B.read(k) is None]
    current = B.read("installed:" + name)
    release = as_dict(current["body"]).get("release") if current else None
    record = live_release(B, "release:%s" % release) if release else None
    if record and record.get("by") in installers(B):
        made += [k for k in as_dict(record["body"]).get("groups_made") or [] if isinstance(k, str)]
    return made


def made_before(B, name):
    """the Group keys the folder's installed release lists as made by this package (groups_made), as installed_release reads it"""
    _, release = installed_release(B, name)
    made = (release or {}).get("groups_made") or []
    return [k for k in made if isinstance(k, str)]


def ever_of_kind(B, kind):
    """every record of a kind the installer can read, ended ones included (find's ended=1). A brain that cannot read them refuses:
    a read without the ended ones would let an uninstalled package's Group through"""
    if not hasattr(B, "ever_of_kind"):
        raise Refused("this brain client cannot read ended %s records, so a Group's members cannot be judged: refused" % kind)
    return B.ever_of_kind(kind)


def tree_groups(files_of, name):
    """{Group key: {package}} of the Groups every other package of the tree declares. A package of the tree that does not load
    refuses: what it declares is unknown, so the key cannot be shown to be this package's alone"""
    from .compiler import Packages, group_key
    packages, out = Packages(files_of), {}
    for folder in getattr(files_of, "names", lambda: ())():
        if folder == name:
            continue
        try:
            package = packages.get(folder)
        except Exception as e:
            raise Refused('members = ["@automation"]: package %s of the tree does not load (%s: %s), so whether it declares the '
                          "same Group is unknown: refused" % (folder, type(e).__name__, str(e)[:120]))
        for group in package.groups:
            out.setdefault(group_key(package, group), set()).add(package.line["name"])
    return out


def group_members_now(B, group_id):
    """the ids of a Group's members (its incoming member links, one hop)"""
    return list(B.members_of_group(group_id)) if hasattr(B, "members_of_group") else []


def added_members(B, manifest, rep):
    """said in the plan (members_added): each member link of the package's identity in its own Group this install writes, the
    identity or the Group new here or the link not there yet; one already there is not said again"""
    for identity_key, group_key in manifest.get("members") or []:
        identity, group = B.read(resolve(identity_key, B)), B.read(group_key)
        if identity is None or group is None or group["id"] not in set(readable_groups(B, identity["id"])):
            already = group_members_now(B, group["id"]) if group else []
            rep.setdefault("members_added", []).append(dict({"identity": identity_key, "group": group_key},
                                                            **({"members_there": already} if already else {})))
            rep.setdefault("access", []).append("%s: member link written into its own Group %s (members = [\"@automation\"]): it sees "
                                                 "and changes whatever any member shares with that Group" % (identity_key, group_key))


def dropped_members(B, name, manifest, rep, why="no longer declared"):
    """unlinks of the member links the installed release's identity wrote (its release's `members`, [identity key, Group key])
    that this release does not write: the token dropped, the Group or the identity gone. manifest None: every one (uninstall).
    Only links still there; the core lets the installer end them (change on the Group)"""
    current = B.read("installed:" + name)
    if not current:
        return []
    old = as_dict(current["body"]).get("release")
    if old and manifest is not None and old == "%s@%s" % (manifest["package"], manifest["version"]):
        return []                                           # the same release again: it declares what it did
    record = live_release(B, "release:" + old) if old else None   # live, never the disk cache of releases
    if record is None:                                      # fail closed when a membership it wrote could be left behind unseen:
        identity = B.read("automation-identity:" + B.sid("automations:" + name))   # its identity is in a Group, or this
        if not (manifest or {}).get("members") and not (identity and readable_groups(B, identity["id"])):   # release declares one
            return []                                       # an identity in no Group (or none): nothing it wrote can be left
        raise Refused("%s: installed:%s names a release that is not there to read (%s), so the member links it wrote cannot be "
                      "ended: refused" % (name, name, old))
    found = as_dict(record["body"])
    keep = {tuple(p) for p in (manifest or {}).get("members") or []}
    ops = []
    for pair in found.get("members") or []:
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(k, str) for k in pair)) or tuple(pair) in keep:
            continue
        identity, group = B.read(resolve(pair[0], B)), B.read(pair[1])
        if identity is None or group is None or group["id"] not in set(readable_groups(B, identity["id"])):
            continue
        ops.append({"op": "unlink", "src": identity["id"], "dst": group["id"], "kind": "member"})
        rep.setdefault("members_ended", []).append({"identity": pair[0], "group": pair[1], "why": why})
    return ops


def dropped_public(B, name, manifest, parts, rep, why="no longer public"):
    """unlinks of "all"'s see on the seeded records the installed release made public (its release's `public`: Seeded public =
    True) that this release does not: the word dropped, or the record. manifest None: every one (uninstall). Only a see still
    there, read by id with its grants. The installed release not there to read: fail closed, every seeded record of this
    release that is not public is read, and any "all" see on it ended (a dropped record cannot be named then: said in
    public_unread)"""
    current = B.read("installed:" + name)
    if not current:
        return []
    old = as_dict(current["body"]).get("release")
    keep = set((manifest or {}).get("public") or [])
    if old and manifest is not None and old == "%s@%s" % (manifest["package"], manifest["version"]):
        return []                                           # the same release again: it grants what it did
    record = live_release(B, "release:" + old) if old else None   # live, never the disk cache of releases
    if record is not None:
        was = as_dict(record["body"]).get("public") or []
    else:
        was = [json.loads(c)["key"] for p, c in (parts or {}).items() if p.startswith("records/") and p.endswith(".seed.json")]
        if manifest is None or was:
            rep.setdefault("public_unread", []).append(old or name)
    ops = []
    for key in [k for k in dict.fromkeys(was) if isinstance(k, str) and k not in keep]:
        found = B.read(resolve(key, B))
        seen = with_grants(B, found) if found else None
        if seen and all_sees(seen):
            ops.append({"op": "unlink", "src": EVERYONE, "dst": seen["id"], "kind": "see"})
            rep.setdefault("public_ended", []).append({"record": key, "why": why})
    return ops


def readable_groups(B, holder):
    """the Groups the holder is a member of, or none when the installer may not read the holder (404): the running broker's
    identity (@broker) is seen by no installer, so its memberships cannot be counted and a change it needs is planned directly,
    never skipped (Billing 1.9.2: the walk's 404 refused the whole install). Any other refusal stops the plan."""
    try:
        return B.groups_of(holder)
    except WireRefused as error:
        if '"status": 404' in str(error):
            if isinstance(getattr(B, "groups", None), dict):
                B.groups[holder] = ()                   # unseen for the whole run: one walk, not one per record it holds
            return ()
        raise


def holds_change(B, record_id, holder, groups=True):
    """the holder may change the record: a change grant it holds, or one a Group it is a member of holds (the core reads both:
    the connectors identity writes its Collections through the connectors Group, one hop)"""
    record = B.get(record_id)
    changers = {grant.get("holder") or grant.get("src") for grant in (record or {}).get("grants", [])
                if grant.get("kind") == "change" and not grant.get("until")}   # an ended grant gives nothing
    if holder in changers or not changers:
        return holder in changers                       # its own grant, or nobody's: its Groups are not read
    return bool(holder and groups) and not changers.isdisjoint(readable_groups(B, holder))   # an identity this install makes is in no Group yet


def retire_tools(B, name, manifest, rep):
    """the tools the installed release wrote that this one does not: taken out of that release's Setup, so they are no longer
    offered (a held tool included). The older Setup itself stays: a landing is never taken back, and a newer one replaces it."""
    current = B.read("installed:" + name)
    if not current:
        return []
    old_version = json.loads(current["body"]).get("version")
    if old_version == manifest["version"]:
        return []
    old_setup = B.read("setup:%s/%s" % (name, old_version)) or B.read("setup:" + name)
    if not old_setup:
        return []
    ops = []
    for tool in json.loads(old_setup["body"]).get("tools") or []:
        if tool in manifest["tools"]:
            continue
        tool_id = B.sid("tool:%s/%s" % (name, tool))
        record = B.get(tool_id)
        if record and any(link.get("kind") == "in" and link.get("dir") == "out" and link.get("id") == old_setup["id"]
                          for link in record.get("links", [])):
            ops.append({"op": "unlink", "src": tool_id, "dst": old_setup["id"], "kind": "in"})
            rep.setdefault("retired_tools", []).append(tool)
    return ops


def move_automations(B, name, manifest, parts, rep):
    """an upgrade moves the package's automations to its new Setup: each this release writes is filed in the new one by its
    seed (a reinstall files one that was in none), and taken out of the installed release's Setup here, so only one live
    Setup holds it. One the new release no longer writes stays where it was, ended there by retire_automations."""
    current = B.read("installed:" + name)
    new_setup = manifest.get("setup")
    if not current or not new_setup:
        return []
    old_version = json.loads(current["body"]).get("version")
    if old_version == manifest["version"]:
        return []
    old_ids = {record["id"] for record in (B.read("setup:%s/%s" % (name, old_version)), B.read("setup:" + name)) if record}
    old_ids.discard(B.sid(new_setup))
    ops = []
    for path in seeded_in_order(parts):
        if not path.startswith("automations/"):
            continue
        key = json.loads(parts[path + ".seed.json"])["key"]
        record = B.read(key)
        if not record:
            continue
        for setup_id in sorted(old_ids & filed_in(B.get(record["id"]) or {})):
            ops.append({"op": "unlink", "src": record["id"], "dst": setup_id, "kind": "in"})
            rep.setdefault("moved_automations", []).append(key)
    return ops


RETIRED = "retired"                                       # the fact on an automation a release no longer declares


def automation_keys(parts):
    """the keys of the automations a compiled release declares: its seeds' keys"""
    return {json.loads(parts[path + ".seed.json"])["key"] for path in parts
            if path.startswith("automations/") and path + ".seed.json" in parts}


def retire_automations(B, name, manifest, parts, rep, release):
    """an upgrade ends, and never deletes, each automation the installed release declared and this one does not, while the
    installed release's Setup still holds it: the worker runs no ended automation, and an unend brings it back with its
    history. What that release declared is read from the brain, never compiled again: the records its Setup holds (members),
    each an Automation the installer wrote, at one of the package's automation keys. A key is tied to its package by the
    package's automation identity (automation.v1 rule 2, identity.json): the compiler lists there, in `shared`, the record at
    every automation key of the package (automation:<folder>/<name>) as the install last wrote it. So another package's and a
    person's automations, even filed in this Setup, are never touched. Each gets a fact "retired by release:<release>", its
    source the install. A later release that declares it again un-ends it (put); an older one is refused (check_version). The
    Setup or the identity unreadable: nothing is ended, and the report says why (retire_unread). One whose end would cascade
    onto what it owns (kept_why: sealed, or owned_by from another node) is not ended: it is listed in retire_kept, why."""
    current = B.read("installed:" + name)
    if not current:
        return []
    old_version = json.loads(current["body"]).get("version")
    if old_version == manifest["version"]:
        return []
    old_setup = B.read("setup:%s/%s" % (name, old_version)) or B.read("setup:" + name)
    if not old_setup:
        return []
    try:
        held = B.members(old_setup["id"])
        declared = package_automations(B, parts, held)
    except Exception as e:                              # the Setup or the identity not to be read: end nothing
        rep["retire_unread"] = "%s: %s" % (type(e).__name__, e)
        return []
    still = {B.sid(key) for key in automation_keys(parts)}
    who = installers(B)
    by = "release:" + release
    ops = []
    for record_id in sorted((set(held) & declared) - still):
        record = B.get(record_id)
        if not record or record.get("ended") or as_dict(record["body"]).get("kind") != "Automation":
            continue
        if record.get("by") not in who or old_setup["id"] not in filed_in(record):
            continue
        entry = {"id": record_id, "name": as_dict(record["body"]).get("name")}
        why = kept_why(record)
        if why:                                         # core_end cascades down owner links (57-link-life.sql): ending it ends what it owns
            rep.setdefault("retire_kept", []).append(dict(entry, why=why))
            continue
        ops.append({"op": "fact", "node": record_id, "source": "install:" + release,
                    "body": {"kind": RETIRED, "release": by, "says": "retired by " + by}})
        ops.append({"op": "end", "id": record_id, "reason": RETIRED})
        rep.setdefault("retired", []).append(dict(entry, release=by))
    return ops


WORKER_AUTOMATIONS = "worker:automations"              # the operator's own list the worker runs, beside what live Setups hold


def end_worker_copies(B, manifest, parts, rep, release):
    """the release's automations replace their hand-made copies: every Automation filed in worker:automations alone (no Setup,
    no other collection), not ended, whose run_as is this package's identity and whose name is one this release declares, is
    ended (a "retired" fact, then end; never deleted), so one rule never runs twice. Listed in the report as copies_ended, the
    dry run included. Never touched: an automation filed somewhere else too (a package's own, also in the worker's list), one
    whose name no release of this package declares (an orphan), one run as another identity, the release's own records, and one
    whose end would cascade onto what it owns (kept_why: listed in copies_kept)."""
    coll = B.read(WORKER_AUTOMATIONS)
    if not coll:
        return []
    own, names, identities, released = set(), set(), set(), {}
    for path in parts:
        if not path.startswith("automations/") or path.endswith(".seed.json") or path + ".seed.json" not in parts:
            continue
        body = json.loads(resolve(parts[path].decode() if isinstance(parts[path], bytes) else parts[path], B))
        own.add(B.sid(json.loads(parts[path + ".seed.json"])["key"]))
        names.add(body.get("name"))
        identities.add(body.get("run_as"))
        released[body.get("name")] = body
    if not names:
        return []
    by = "release:" + release
    ops = []
    ids = sorted(set(B.members(coll["id"])) - own)
    if hasattr(B, "get_many"):                           # a live brain reads them at once, never one by one
        B.get_many(ids)
    for record_id in ids:
        record = B.get(record_id)
        if not record or record.get("ended"):
            continue
        body = as_dict(record["body"])
        if body.get("kind") != "Automation" or body.get("name") not in names or body.get("run_as") not in identities:
            continue
        if filed_in(record) - {coll["id"]}:              # filed in a Setup or a collection too: not a copy, its own record
            continue
        entry = {"id": record_id, "name": body["name"], "diff": copy_diff(body, released[body["name"]])}
        why = kept_why(record)
        if why:
            rep.setdefault("copies_kept", []).append(dict(entry, why=why))
            continue
        ops.append({"op": "fact", "node": record_id, "source": "install:" + release,
                    "body": {"kind": RETIRED, "release": by, "says": "replaced by " + by + ": a copy in " + WORKER_AUTOMATIONS}})
        ops.append({"op": "end", "id": record_id, "reason": RETIRED})
        rep.setdefault("copies_ended", []).append(dict(entry, release=by))
    return ops


DIFF_IGNORES = {"id", "rev", "key", "name", "run_as"}     # identity and filing: what makes it a copy, never a tweak


def copy_diff(copy, release, most=3, width=60):
    """one line: how a copy's body differs from the release's automation of the same name, every field but DIFF_IGNORES (steps,
    when, trigger, scope, on_fail, needs and any other), "same" only when none does, so a tweak made by hand is seen before the
    copy is ended. (interval is Base's, kept on the Installed record, never in a body: nothing to compare.) Each difference is its path, the copy's value and the release's
    (each cut to width), at most `most` of them and then how many more"""
    out = []

    def short(v):
        t = json.dumps(v, ensure_ascii=False, sort_keys=True) if v is not _MISSING else "none"
        return t if len(t) <= width else t[:width - 1] + "…"

    def walk(path, a, b):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                walk(path + "." + str(k), a.get(k, _MISSING), b.get(k, _MISSING))
        elif isinstance(a, list) and isinstance(b, list):
            for i in range(max(len(a), len(b))):
                walk("%s[%d]" % (path, i), a[i] if i < len(a) else _MISSING, b[i] if i < len(b) else _MISSING)
        elif a != b:
            out.append("%s: %s → %s" % (path, short(a), short(b)))

    for field in sorted((set(copy) | set(release)) - DIFF_IGNORES):
        walk(field, copy.get(field, _MISSING), release.get(field, _MISSING))
    if not out:
        return "same"
    return "; ".join(out[:most]) + ("; and %d more" % (len(out) - most) if len(out) > most else "")


_MISSING = object()


def held_kinds(B, held):
    """the body kind of each record the old Setup holds (None: hidden, absent, or no kind), in held's order. A brain that reads
    kinds alone (LiveBrain.kinds_of) answers in one get_nodes per 50 asking only that field; any other brain, as B.get reads one.
    Before: each held record was read whole for its kind, and a Setup holds its shell:file records, whose bodies are whole
    files (Shell 2.5.53-2.5.55: 10 get_node, 6.5 MB, 3.4-4.2 s of every Shell install's plan)"""
    kinds_of = getattr(B, "kinds_of", None)
    if kinds_of is not None:
        kinds = kinds_of(held)
        return [kinds.get(i) for i in held]
    return [as_dict((B.get(i) or {}).get("body") or {}).get("kind") for i in held]


def package_automations(B, parts, held):
    """the ids at the package's automation keys, as the install last wrote them: the `shared` of its automation identity
    (compiler: identity.json, one identity for every automation of the package, keyed by the package, never by one of its
    automations). With no identity to read (a release with no automation names none; the first release with one finds none
    yet), nothing, unless the old Setup holds an Automation (held): then the installed release is not to be read."""
    seed = parts.get("identity.json.seed.json")
    identity = B.read(resolve(json.loads(seed)["key"], B)) if seed else None
    shared = json.loads(identity["body"]).get("shared") if identity else None
    if isinstance(shared, list):
        return set(shared)
    if any(kind == "Automation" for kind in held_kinds(B, held)):
        raise Refused("no automation identity lists the package's automations (%s): end the installed release's "
                      "automations by hand" % (json.loads(seed)["key"] if seed else "this release names none"))
    return set()


OWNER = (6, "6", "owned_by")                            # kind 6, as get_node names or numbers it


def kept_why(record):
    """why an automation the release dropped is kept live, else None. Its end would cascade (C7, core/sql/57-link-life.sql) down
    every owner link onto it: a sealed one (a snapshot or put_copies step, as core/api/automations.py is_sealed) owns its
    self-held identity (worker.sealed), which owns every record it put; any other one something is owned_by would take that too"""
    body = as_dict(record["body"])
    if any(isinstance(st, dict) and st.get("action") in SEALED for k in ("steps", "on_fail") for st in body.get(k) or []):
        return "sealed: ending would end what it owns"
    if any(l.get("dir") == "in" and l.get("kind") in OWNER for l in record.get("links") or []):
        return "owned: ending would end what it owns"
    return None


def retired_read_back(retired, read):
    """each automation an install retired, read again after the write (read(id): the record as get_node answers it, its
    retired facts included): ended, and carrying its "retired by" fact"""
    out = []
    for entry in retired:
        record = read(entry["id"]) or {}
        facts = [as_dict(f.get("body") or {}) for f in record.get("facts") or []]
        out.append(dict(entry, ended=bool(record.get("ended")),
                        fact=any(f.get("kind") == RETIRED and f.get("release") == entry["release"] for f in facts)))
    return out


def kind_misses(body, kind):
    """what one body misses against a Kind/2's fields, as the core's landing reads it (core/sql/21-b2-rules.sql b2_shape and the
    undeclared-field check): field:F, type:F, max:F, value:F, required:F"""
    types = {"string": str, "number": (int, float), "boolean": bool, "object": dict, "array": list}
    misses = ["field:" + f for f in body if f not in ("kind", "shape") and f not in kind["fields"]]
    for name, spec in kind["fields"].items():
        value = body.get(name)
        if value is None:
            if spec.get("required"):
                misses.append("required:" + name)
            continue
        want = spec.get("type", "any")
        if want != "any" and (not isinstance(value, types[want]) or (want == "number" and isinstance(value, bool))):
            misses.append("type:" + name)
        if isinstance(value, str) and "max" in spec and len(value) > spec["max"]:
            misses.append("max:" + name)
        if "values" in spec and value not in spec["values"]:
            misses.append("value:" + name)
    return misses


def check_version(B, name, manifest):
    """a package only moves forward: never older than what is installed"""
    current = B.read("installed:" + name)
    if not current:
        return
    installed = json.loads(current["body"]).get("version")
    if installed and version_key(manifest["version"]) < version_key(installed):
        raise Refused("%s %s is older than the installed %s" % (manifest["package"], manifest["version"], installed))


def seeded_in_order(parts):
    """every part the package seeds, in its seed's order, then by path"""
    seeded = [path for path in parts if path + ".seed.json" in parts]
    return sorted(seeded, key=lambda path: (json.loads(parts[path + ".seed.json"])["order"], path))


def release_body(manifest, parts, B=None):
    """the release: what it holds, and the files that are no record of their own (package.py, the Shell's code), so a
    package that uses this one compiles against exactly what is installed. With B, the files are kept against a base: the
    installed release when it holds its files whole, else the one it is kept against. files then holds only what differs
    from the base's (package.py always), same {path: sha256} the rest, read back from the base (installed_files). Whole
    again when what differs passes half the bytes, so a reader reads at most one base (16 Dec: each Shell release
    wrote 2.8 MB of files, two of them changed). A base is kept for good: releases are append-only, never rewritten or
    deleted, and one another release names as base must stay so. Every reader of a release's files goes through
    installed_files; package.py is always in files, which declared_on_brain reads directly"""
    body = {"kind": "PackageRelease", "package": manifest["package"], "version": manifest["version"],
            "digest": manifest["digest"], "uses": manifest["uses"], "types": manifest["types"], "names": manifest["names"],
            "parts": len(manifest["parts"])}
    if manifest.get("contributions"):
        body["contributions"] = manifest["contributions"]   # read back by the next install and by uninstall: what to end
    if manifest.get("members"):
        body["members"] = manifest["members"]               # the same: the member links of its identity it writes (dropped_members)
    if manifest.get("public"):
        body["public"] = manifest["public"]                 # the seeded records "all" sees: a later install ends what it drops (dropped_public)
    if manifest.get("groups_made"):
        body["groups_made"] = manifest["groups_made"]       # the Group keys this package made (check_group_members (a)), carried forward
    seeded = {path for path in parts if path + ".seed.json" in parts or path.endswith(".seed.json")}
    body["files"] = {path: content.decode() for path, content in parts.items() if path not in seeded and path != "release.json"}
    leaks = release_leaks(body["files"])
    if leaks:                                           # a release is readable by everyone signed in (see all), and sign-in may be open
        raise Refused("%s %s: its release would publish %s; use a reserved domain (name@x.example, .test, .invalid) or a made-up "
                      "name instead (17 Dec 2026: real customer names shipped in released files)" % (
                          manifest["package"], manifest["version"], "; ".join(leaks[:5])))
    base = base_release(B, manifest) if B is not None else None
    if base:
        key, held = base
        differ = {p: c for p, c in body["files"].items() if p == "package.py" or held.get(p) != c}
        if sum(len(c) for c in differ.values()) * 2 < sum(len(c) for c in body["files"].values()):
            body["same"] = {p: hashlib.sha256(c.encode()).hexdigest() for p, c in body["files"].items() if p not in differ}
            body["base"], body["files"] = key, differ
    return body


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
SAFE_DOMAIN = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|^(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$|^(?:[a-z0-9-]+\.)*vexa\.ai$")


def release_leaks(files):
    """what a release's files would publish that may be a real person's or customer's: an email address on a domain that is not
    reserved for examples (RFC 2606/6761: .example, .test, .invalid, .localhost, example.com/.org/.net) or Vexa's own. Every
    PackageRelease is see:all, so whatever its files hold is readable by every signed-in person. Names and profile links are not
    caught here (a made-up "linkedin.com/in/ana" cannot be told from a real one): they stay the author's and the reviewer's care.
    ["path: what", ...]"""
    out = []
    for path in sorted(files):
        text = files[path]
        for m in EMAIL.finditer(text):
            if not SAFE_DOMAIN.search(m.group(1).lower()):
                out.append("%s: an email on %s" % (path, m.group(1).lower()))
    return list(dict.fromkeys(out))


def unpublish_superseded(B, manifest, keep, rep):
    """the unlink ops that end "all"'s see on the release this install replaces (the one installed:<package> names), unless it is
    one to keep (keep: the new release's key and the base it is kept against; None ignored). With the package named in the
    environment's PKG_UNPUBLISH_ALL (comma-separated), on every older release of the package too: a one-time sweep, since it reads
    them all. A release is history, kept for good; the installer reads the installed release and its base as the operator
    (base_release, installed_files), the Shell only the release an Installed names, so no reader needs an older one seen by
    everyone, and sign-in may be open (17 Dec 2026: older releases held real names). Ending a grant is its writer's,
    the operator. Never ends anything else; a release with no live "all" see gives no op"""
    keep = {k for k in keep if k}
    name = manifest["package"].lower()
    if name in {n.strip().lower() for n in os.environ.get("PKG_UNPUBLISH_ALL", "").split(",") if n.strip()}:
        if hasattr(B, "release_sees"):                  # ids, versions and grants only: no release body is read
            sees = B.release_sees(manifest["package"])
            unread = [r["id"] for r in sees if not isinstance(r.get("version"), str) or not r["version"]]
            if unread:                                  # fail closed: a release whose version was not read is never unlinked, since
                rep.setdefault("unpublish_unread", []).extend(unread)   # it could be the installed one
            records = [{"id": r["id"], "grants": r["grants"], "body": {"package": manifest["package"], "version": r["version"]}}
                       for r in sees if r["id"] not in unread]
        else:
            records = B.of_kind_where("PackageRelease", {"all": [{"path": "record.package", "op": "eq", "value": manifest["package"]}]})
    else:
        installed = B.read("installed:" + name)
        old = as_dict(installed["body"]).get("release") if installed else None
        records = [with_grants(B, B.read("release:" + old))] if old else []
    ops = []
    for record in [r for r in records if r]:
        body = as_dict(record.get("body"))
        key = "release:%s@%s" % (body.get("package"), body.get("version"))
        if body.get("package") != manifest["package"] or key in keep:
            continue
        if all_sees(record):
            ops.append({"op": "unlink", "src": EVERYONE, "dst": record["id"], "kind": "see"})
            rep.setdefault("unpublished", []).append(key)
    return ops



def check_limits(B, parts):
    """refuses an automation the worker would refuse at load for its size: more steps or on_fail steps than the live Limits record
    (operator:limits) allows, raised by the automation's own needs only up to the record's ceilings (core automations.effective).
    17 Dec 2026: Calendar 1.1.3 put three automations at 12 steps against 10; the install passed and the worker refused them, so
    no calendar event made a planned call for 49 min. A brain whose record pkg cannot read is not checked here (the worker still is)"""
    record = B.read("operator:limits")
    limits = as_dict(record["body"]) if record else {}
    values, ceilings = limits.get("values"), limits.get("ceilings") or {}
    if not isinstance(values, dict):
        return
    from .load import core_automations
    over, core = [], core_automations()
    for path, content in sorted(parts.items()):
        if not path.startswith("automations/") or path.endswith(".seed.json"):
            continue
        body = json.loads(content)
        allowed, why = core.effective(body, values, ceilings)     # the worker's own rule (automations.within): one rule, no copy
        if why:
            over.append("%s: %s" % (body.get("name") or path, why))
            continue
        for field, name in core.RAISE.items():
            have = len(body.get(field) or [])
            if isinstance(allowed.get(name), int) and have > allowed[name]:
                over.append("%s has %d %s, more than %s %d%s" % (body.get("name") or path, have, field, name, allowed[name],
                            "" if allowed[name] == values.get(name) else " (raised by needs)"))
    if over:
        raise Refused("the worker would refuse: " + "; ".join(over) + ": split the automation, or raise it within the Limits record's ceilings")


def with_grants(B, record):
    """the record read again by id with its grants (B.read answers id, rev and body only, a release kept on disk too): the
    grants decide whether "all" still sees it. None stays None"""
    if not record:
        return None
    get = getattr(B, "get", None)
    return (get(record["id"]) if get else None) or record


def all_sees(record):
    return any((g.get("holder") or g.get("src")) == EVERYONE and g.get("kind") in ("see", 2) and not g.get("until")
               for g in (record or {}).get("grants") or [])


def republish(B, keys, rep):
    """the link ops that give "all"'s see back to the release an install names again (a reinstall of an older version) and to
    the base it is kept against, when an earlier install ended it: the Shell of everyone signed in reads the installed release.
    Reported under "republished": it widens who sees, so the install stops for words and a security review"""
    ops = []
    for key in [k for k in dict.fromkeys(keys) if k]:
        record = with_grants(B, B.read(key))
        if record and isinstance(record.get("grants"), list) and not all_sees(record):   # grants unread: nothing is guessed
            ops.append({"op": "link", "src": EVERYONE, "dst": record["id"], "kind": "see"})
            rep.setdefault("republished", []).append(key)
    return ops


def base_release(B, manifest):
    """(key, its files) of the release this package's new one is kept against: the installed release when it holds its files
    whole, else its base; None when there is none, or it is another package's or not whole, or the package is named in the
    environment's PKG_RELEASE_WHOLE (comma-separated), which writes that release whole"""
    name = manifest["package"].lower()
    if name in {n.strip().lower() for n in os.environ.get("PKG_RELEASE_WHOLE", "").split(",") if n.strip()}:
        return None                                     # written whole on purpose: no file of an older release is read again
    installed = B.read("installed:" + name)             # (17 Dec 2026: Shell 2.5.28 scrubs names an older release's files hold)
    if not installed:
        return None
    key = "release:" + (as_dict(installed["body"]).get("release") or "")
    for _ in range(2):
        record = B.read(key)
        body = as_dict(record["body"]) if record else {}
        if body.get("package") != manifest["package"] or not isinstance(body.get("files"), dict):
            return None
        if not body.get("base"):
            return key, body["files"]
        key = body["base"]
    return None


def installed_body(manifest, release, parts=None):
    """the Installed record at installed:<Package>: written by the install alone (Base's Installed, Meta strict), operator-held, seen
    by all. `declares` is {key: value} of the release's own GlobalDeclarations, read from its compiled declarations/*.json parts,
    never written by hand: package-level config any reader takes from the record the operator wrote (vouched, by the operator),
    with no new key to read. A release that declares nothing carries no `declares` field."""
    body = {"kind": "Installed", "package": manifest["package"], "release": release, "version": manifest["version"],
            "digest": manifest["digest"]}
    if manifest["sidebar"]:
        body["sidebar"] = manifest["sidebar"]
    if manifest.get("audience"):
        body["audience"] = manifest["audience"]                 # who gets it, as its package.py declares
    if manifest.get("provides"):
        body["provides"] = manifest["provides"]                 # the role it holds (view.catalog): read by role, never by name
    if manifest.get("audiences"):                               # the Audiences package: each audience's Group and what it gets
        body["audiences"] = [dict({k: v for k, v in a.items() if k != "key"}, id="@seed:" + a["key"]) for a in manifest["audiences"]]
    if manifest.get("expects"):
        body["expects"] = manifest["expects"]
    declares = release_declares(parts or {})
    if declares:
        body["declares"] = declares
    return body


def release_declares(parts):
    """{key: value} of the GlobalDeclarations a compiled release carries (compiler.add_declarations: declarations/<key>.json)"""
    out = {}
    for path, content in sorted(parts.items()):
        if path.startswith("declarations/") and not path.endswith(".seed.json"):
            declaration = json.loads(content)
            out[declaration["key"]] = declaration["value"]
    return out


# ── Writing one record ─────────────────────────────────────────────────────────────────────────────────────────────────────

def put(key, body, part_seed, B, rep, release=None, space=None):
    """Create the caller's record at key (in a Group's key space when `space` is that Group's id), or edit it at the revision
    read. Unchanged: nothing."""
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    current = B.read(key) if space is None else read_id(B, space_key_id(space, key))
    revive = []
    if current and (B.get(current["id"]) or {}).get("ended"):
        # uninstall ended it (pkg uninstall:, only installed packages show); installing again un-ends it first
        rep.setdefault("unended", []).append(key)
        revive = [{"op": "unend", "id": current["id"]}]
    more = revive + (missing_grant_ops(part_seed, B.get(current["id"]), B) if current and part_seed else [])
    if more:
        rep.setdefault("granted", []).append(key)
    if current and part_seed and part_seed.get("once"):
        default = owned_default_ops(current, json.loads(text), part_seed.get("owns") or [], release)
        if default:
            rep.setdefault("default_updated", []).append(key)   # the package's own fields moved on; the person's stay
            return default + more
        rep["unchanged"].append(key)            # a Seeded with once = True: written the first time only; the person's edits stay
        return more
    if current and same_json(current["body"], text):
        rep["unchanged"].append(key)
        return more
    if current is None:
        rep["created"].append(key)
        if space is not None:
            return [{"op": "node", "space": space, "key": key, "body": text}] + grant_ops(part_seed, space_key_id(space, key), B)
        return [{"op": "node", "key": key, "body": text}] + grant_ops(part_seed, B.sid(key), B)

    rep["changed"].append(key)
    old, new = json.loads(current["body"]), json.loads(text)
    if old.get("kind") != new.get("kind"):
        # The core never patches a kind (a node's kind stays what it is through set/unset). A record the install writes is the
        # install's alone, so an older lineage's record at the same key (PackageInstalled -> Installed) is replaced whole.
        rep.setdefault("kind_changed", []).append({"key": key, "from": old.get("kind"), "to": new.get("kind")})
        return [{"op": "edit", "id": current["id"], "rev": current["rev"], "body": text}] + more
    changed = {field: value for field, value in new.items() if old.get(field, object()) != value}
    edit = {"op": "edit", "id": current["id"], "rev": current["rev"], "set": changed}
    gone = [field for field in old if field not in new]           # only the top-level fields that differ
    if gone:
        edit["unset"] = gone
    return [edit] + more


def want(desired, key, text, part_seed, B, rep, release=None):
    """apply's input for one part: {key, space?, body, links, grants}, its grants and filings as the seed names them (grant_ops, by
    id). Nothing is read, but for a once-seeded record (written the first time only): its body as it is now, with the fields the package
    still owns moved on (owned_default_ops); what that writes beside the body (its changed fact) -> the ops returned"""
    item = {"key": key, "body": json.loads(text)}
    if part_seed.get("space"):
        item["space"] = B.sid(part_seed["space"])
    rid = space_key_id(item["space"], key) if item.get("space") else B.sid(key)
    links, grants = [], []
    for op in grant_ops(part_seed, rid, B):
        if op["kind"] == "in":
            links.append({"kind": 5, "dst": op["dst"]})
        elif op["kind"] == "member":
            links.append({"kind": 1, "dst": op["dst"]})
        else:
            grants.append({"kind": 3 if op["kind"] == "change" else 2, "holder": op["src"]})
    if links:
        item["links"] = links
    if grants:
        item["grants"] = grants
    more = []
    if part_seed.get("once"):
        current = B.read(key) if not item.get("space") else read_id(B, rid)
        if current:
            moved = owned_default_ops(current, item["body"], part_seed.get("owns") or [], release)
            body = json.loads(current["body"])
            if moved:
                body.update(moved[0]["set"])
                more = [dict(op, node=current["id"]) for op in moved[1:]]
                rep.setdefault("default_updated", []).append(key)
            item["body"] = body
            rep.setdefault("once_revs", {})[key] = current["rev"]   # apply's edit must be of this rev: a person's later edit, plan again
    desired.append(item)
    return more


def owned_default_ops(current, new, owns, release):
    """a once-seeded record's fields the package still owns (Seeded owns), when the package changed them: written as its new
    default the way set_base writes one: those fields, version one on (vN -> vN+1, from the record's own, so a person's
    changes keep counting), last_change "Vexa updated the default", and a changed fact naming the release"""
    old = json.loads(current["body"])
    moved = {f: new[f] for f in owns if f in new and old.get(f) != new[f]}
    if not moved:
        return []
    found = re.fullmatch(r"v(\d+)", str(old.get("version", "")))
    if found:
        moved["version"] = "v%d" % (int(found.group(1)) + 1)
    if "last_change" in old or "last_change" in new:
        moved["last_change"] = "Vexa updated the default"
    fact = {"kind": "changed", "what": "Vexa updated the default", "why": release or "", "where": "Vexa"}
    if "version" in moved:
        fact["version"] = moved["version"]
    return [{"op": "edit", "id": current["id"], "rev": current["rev"], "set": moved},
            {"op": "fact", "node": current["id"], "body": fact, "source": "install: %s" % (release or "")}]


def grant_ops(part_seed, record_id, B):
    """the grants a part's seed names, and the collections it is filed in"""
    ops = []
    for holder in part_seed.get("change", []):
        holder_id = holder_of(holder, B)
        if holder_id != B.caller:                                  # the creator holds change already
            ops.append({"op": "link", "src": holder_id, "dst": record_id, "kind": "change"})
    for holder in part_seed.get("see", []):
        ops.append({"op": "link", "src": holder_of(holder, B), "dst": record_id, "kind": "see"})
    for collection in part_seed.get("in", []):
        ops.append({"op": "link", "src": record_id, "dst": holder_of(collection, B), "kind": "in"})
    for group in part_seed.get("member_of", []):            # the package's identity in its own Group (members = ["@automation"])
        ops.append({"op": "link", "src": record_id, "dst": holder_of(group, B), "kind": "member"})
    return ops


def broker_of(B):
    """the id of this brain's broker, which sees what asks for a request on its own key: the one the brain itself names"""
    broker = B.broker()
    if broker is None:
        raise Refused("this package gives the broker sight, and this brain names no broker: set broker.identity in the chart, or the "
                      "core setting broker_identity, to the broker's id, then install again. A core older than 1.0 answers only the setting")
    return broker


def holder_of(holder, B):
    if holder == "all":
        return EVERYONE
    if holder == "@broker":
        return broker_of(B)
    if holder.startswith("@identity:"):
        return resolve(holder, B)
    if holder.startswith("@seed:"):
        return B.sid(holder[len("@seed:"):])
    if SPACE_REF.fullmatch(holder):
        return resolve(holder, B)
    raise Refused("unknown holder %r" % holder)


def seed_ref(part_seed):
    """how parts name a seeded record: @seed:<key>, or @space{<group key>|<key>} for one in a Group's key space"""
    return "@space{%s|%s}" % (part_seed["space"], part_seed["key"]) if part_seed.get("space") else "@seed:" + part_seed["key"]


def seed_id(part_seed, B):
    """the id a part's seed is written at"""
    return space_key_id(B.sid(part_seed["space"]), part_seed["key"]) if part_seed.get("space") else B.sid(part_seed["key"])


def read_id(B, record_id):
    """a record by id, as B.read answers a key: {"id", "rev", "body"}, or None"""
    record = B.get(record_id)
    return None if record is None else {"id": record["id"], "rev": record["rev"], "body": record["body"]}


def resolve(text, B):
    """@identity:<anchor key> -> the identity at automation-identity:<that key's id> (automation.v1 rule 2);
    @space{<group key>|<key>} -> the id at that key in the Group's key space (the core's core_space_key_id);
    @seed:<key> -> the id of the caller's record at that key"""
    text = IDENTITY.sub(lambda match: B.sid("automation-identity:" + B.sid(match.group(1))), text)
    text = SPACE_REF.sub(lambda match: space_key_id(B.sid(match.group(1)), match.group(2)), text)
    text = SEED_BRACED.sub(lambda match: B.sid(match.group(1)), text)
    return SEED_KEY.sub(lambda match: B.sid(match.group(1)), text)


# ── The data policy ─────────────────────────────────────────────────────────────────────────────────────────────────

def misfit_ops(compatibility, live, B, rep, release, touched):
    """a record that does not fit its Type becomes substrate. Its body is never edited."""
    ops = []
    for kind, result in compatibility.items():
        for misfit in result["misfits"]:
            record = live.get(misfit["id"])
            if not record or substrate_stage(record, B) or record["id"] in touched:
                continue
            why = [reason[:300] for reason in misfit["why"][:5]]
            ops += make_substrate(record, why, "install: %s does not fit %s" % (kind, release), B)
            touched.add(record["id"])
            rep.setdefault("made_substrate", []).append({"node": record["id"], "kind": kind})
    return ops


def unowned_ops(release_types, B, rep, release, touched, accepted):
    """records whose kind no installed Type declares, made substrate only for the kinds accepted (census.py). Only
    those kinds are read: no brain-wide count runs (the count took minutes per plan and decided nothing)."""
    if not accepted:
        return []
    installed_types = [as_dict(record["body"]) for record in B.of_kind("Type")]
    owned = census.owned_kinds(installed_types, release_types)
    ops = []
    for kind in accepted:
        if kind is None or kind in owned or kind in census.NEVER_UNOWNED:
            continue
        records = B.of_kind(kind)
        rep.setdefault("unowned", {})[kind] = len(records)
        for record in records:
            if substrate_stage(record, B) or record["id"] in touched:
                continue
            ops += make_substrate(record, [census.why(kind)], "install: %s, %s" % (census.why(kind), release), B)
            touched.add(record["id"])
            rep.setdefault("made_substrate", []).append({"node": record["id"], "kind": kind})
    return ops


def substrate_fact(record_id, stage, why, source):
    """Base's Substrate fact: the stage a record is at, and why"""
    return {"op": "fact", "node": record_id, "body": {"kind": "substrate", "stage": stage, "why": why}, "source": source}


def make_substrate(record, why, source, B):
    """a substrate fact says so, and every change grant but the installer's is taken away: read-only"""
    ops = [substrate_fact(record["id"], "substrate", why, source)]
    for grant in record.get("grants", []):
        holder = grant.get("holder") or grant.get("src")
        if grant.get("kind") == "change" and holder and holder != B.caller:
            ops.append({"op": "unlink", "src": holder, "dst": record["id"], "kind": "change"})
    return ops


# ── Moving substrate along ────────────────────────────────────────────────────────────────────────────────────────────────

FIRST_PACKAGE_LINK = 100       # link codes below 100 are the core's own (who may see, change, be in); never a reader


def substrate_records(records, accepted, B):
    """the records this install may move along: substrate or elaborated records of the release's kinds, and of the
    unowned kinds that were approved"""
    candidates = [record for kind in records for record in records[kind]]
    candidates += [record for kind in accepted if kind not in records for record in B.of_kind(kind)]
    return [record for record in candidates if substrate_stage(record, B) in ("substrate", "elaborated")]


def advance_ops(substrate, B, rep, release, supersedes):
    """Each record one stage on, never more. Substrate becomes elaborated once a live record supersedes it. Elaborated
    becomes marked for deletion once nothing links to it but what superseded it. Erasing is never the install's."""
    ops = []
    for record in substrate:
        incoming = [link for link in record.get("links", []) if link.get("dir") == "in"]
        successors = {link["id"] for link in incoming if link.get("kind") == supersedes}
        stage = substrate_stage(record, B)

        if stage == "substrate":
            live = sorted(i for i in successors if is_live(B.get(i), B))
            if not live:
                continue                                    # not rebuilt yet: it waits for an agent
            why = ["superseded by %s" % i for i in live[:5]]
            ops.append(substrate_fact(record["id"], "elaborated", why, "install: rebuilt, %s" % release))
            rep.setdefault("elaborated", []).append(record["id"])

        elif stage == "elaborated":
            readers = sorted({link["id"] for link in incoming if link["id"] not in successors and is_package_link(link)})
            if readers:
                rep.setdefault("still_read", []).append({"node": record["id"], "by": readers[:5]})
                continue                                    # something still points at it: those links move first
            why = ["nothing links to it but what superseded it"]
            ops.append(substrate_fact(record["id"], "marked for deletion", why, "install: unread, %s" % release))
            rep.setdefault("marked_for_deletion", []).append(record["id"])
    return ops


def is_live(record, B):
    """a record the caller can see that is live data, not substrate"""
    return record is not None and substrate_stage(record, B) is None


def is_package_link(link):
    return isinstance(link.get("kind"), int) and link["kind"] >= FIRST_PACKAGE_LINK


def base_link_code(files_of, name):
    """a link kind's code, as Base declares it"""
    from .compiler import Packages
    word, spec = Packages(files_of).get("base").vocab[name]
    return spec["code"]


def substrate_stage(record, B):
    """a record's substrate stage, from the newest substrate fact an installer wrote; None when it is live data.
    Base's Substrate is written by the install only: anyone else's substrate fact counts for nothing."""
    if not hasattr(B, "installers"):
        B.installers = installers(B)          # read once per install
    for fact in record.get("facts", []):     # newest first, as get_node gives them
        body = fact.get("body") or {}
        if isinstance(body, dict) and body.get("kind") == "substrate" and fact.get("by") in B.installers:
            return body.get("stage")
    return None


def installers(B):
    """who may write a substrate fact: the identity this install runs as, and the one that installed Base"""
    who = {B.caller}
    base = B.read("installed:base")                     # LiveBrain.read keeps id, rev and body only: "by" is read by id
    by = (base or {}).get("by")
    if base and not by and base.get("id") and hasattr(B, "get"):
        by = (B.get(base["id"]) or {}).get("by")
    if by:
        who.add(by)
    return who


def catalog_holder(B, name, files):
    """the installed package that holds view.catalog, read by role from the brain: the Installed record an installer wrote, not
    ended, whose provides says view.catalog, loaded from its installed release (this install's own files when it is the one
    being installed). None when no record says so. Two refuse: one package provides it"""
    if not hasattr(B, "of_kind"):
        return None
    who = installers(B)
    held = sorted({body["package"] for record in B.of_kind("Installed") or [] if record and not record.get("ended")
                   and record.get("by") in who for body in [as_dict(record["body"])]
                   if "view.catalog" in (body.get("provides") or ()) and isinstance(body.get("package"), str)})
    if len(held) > 1:
        raise Refused("view.catalog is provided by %s on this brain; one package provides it" % " and ".join(held))
    if not held:
        return None
    folder = held[0].lower()
    have = files if folder == name else installed_files(B, folder)
    if have is None:
        raise Refused("%s holds view.catalog on this brain, and its installed release cannot be read" % held[0])
    return load(folder, have)


# ── Used packages ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def installed_files(B, name):
    """the files of the installed release of package `name`, or None"""
    installed = B.read("installed:" + name)
    if not installed:
        return None
    body = json.loads(installed["body"])
    release = B.read("release:" + body["release"])
    if not release:
        return None
    files = json.loads(release["body"])
    if not body.get("digest") or files.get("digest") != body["digest"]:
        raise Refused("package %s: release:%s is not the release installed:%s names (digest %s, installed %s)"
                      % (name, body["release"], name, files.get("digest"), body.get("digest")))
    out = dict(files["files"])
    if files.get("base"):                                # kept against a base (release_body): the rest read from it, by sha256
        base = B.read(files["base"])
        held = as_dict(base["body"]) if base else {}
        same = files.get("same") or {}
        if not str(files["base"]).startswith("release:%s@" % files.get("package")) or not isinstance(same, dict) \
                or set(same) & set(files["files"]):
            raise Refused("package %s: release:%s names its base or its same files wrongly" % (name, body["release"]))
        if not base or held.get("base") or held.get("package") != files.get("package") or not isinstance(held.get("files"), dict):
            raise Refused("package %s: release:%s is kept against %s, which is not a whole release of it" % (name, body["release"], files["base"]))
        for path, digest in same.items():
            text = held["files"].get(path)
            if text is None or hashlib.sha256(text.encode()).hexdigest() != digest:
                raise Refused("package %s: %s of release:%s is not in %s as kept" % (name, path, body["release"], files["base"]))
            out[path] = text
    return {path: text.encode() for path, text in out.items()}


def used_package(B, name, deps, user):
    """a used package's files, if the brain has a version of it inside the range the using package declares (user: its
    package line). The compile embeds what it reads of a used package (its Types, the classes imported from it, its seeded
    bodies, the Shell's icons), so it reads the release the brain has installed, never newer sources: a release compiled
    against data the brain does not have would not match what it runs on. A release that cannot be read back whole (it does
    not carry a module its package.py reads) is stood in for by the author's sources only when they compile to that very
    release (its digest); else the install is refused by name."""
    source = deps(name)
    if not source:
        return None
    ranges = declared_ranges(B, user, name)
    if not ranges:
        raise Refused("%s uses %s without a range for it: add %s to its uses" % (user["name"], name, name))
    installed = B.read("installed:" + name)
    body = json.loads(installed["body"]) if installed else {}
    have = body.get("version")
    for who, used, wanted in ranges:
        if not have or not satisfies(have, wanted):
            raise Refused("%s uses %s %s, this brain has %s" % (who, used, wanted, have or "none"))
    used, wanted = ranges[0][1:]
    files = installed_files(B, name)
    if files is None:
        raise Refused("%s uses %s %s, this brain has %s but not its release" % (user["name"], used, wanted, have))
    from .declarations import SECTIONS
    available = set(files)
    for path in files:
        prefix, section, module = path.split("/", 2) if path.count("/") == 2 else ("", "", "")
        if prefix == "src" and section in SECTIONS and module.endswith(".py"):
            available.add(section + "/" + module)
    missing = set(source) - available
    if not missing:
        return files
    same = with_version(source, have)
    try:
        digest = json.loads(compile_package(lambda folder: same if folder == name else files_for(folder, name, same, B, deps),
                                            name)["release.json"])["digest"]
    except Refused:
        digest = None
    if digest is None or digest != body.get("digest"):
        raise Refused("%s uses %s %s, this brain has %s, whose release lacks %s, and these sources of %s are not that release"
                      % (user["name"], used, wanted, have, ", ".join(sorted(missing)), used))
    return same


def declared_ranges(B, user, name):
    """[(who, used, range)]: the range the using package declares for package `name`; when it names none (it reaches it through
    a package it uses), the ranges the installed releases it reaches through declare for it"""
    own = {used.lower(): (used, wanted) for used, wanted in (user.get("uses") or {}).items()}
    if name in own:
        return [(user["name"], *own[name])]
    out, seen, todo = [], set(), list(own)
    while todo:
        folder = todo.pop()
        if folder in seen:
            continue
        seen.add(folder)
        installed = B.read("installed:" + folder)
        release = release_meta(B, "release:" + json.loads(installed["body"])["release"]) if installed else None
        uses = (release.get("uses") or {}) if release else {}
        out += [(release["package"], used, wanted) for used, wanted in uses.items() if used.lower() == name]
        todo += [used.lower() for used in uses]
    return out


# ── The version, stamped at install ─────────────────────────────────────────────────────────────────────────────
# A PR leaves package.py's version line as main has it, so two PRs never conflict on it. The install picks the number:
#   * what is installed, when these sources compile to the installed release (nothing changed: the install writes nothing);
#   * else the declared version when it is above the installed one (an author's deliberate minor or major step);
#   * else the installed version one patch on.

VERSION_LINE = re.compile(rb'(package\s*=\s*Package\(\s*"[^"]+"\s*,\s*")([0-9]+(?:\.[0-9]+)*)(")')


def with_version(files, version):
    """the sources with package.py's version line set to version"""
    source = files.get("package.py")
    if source is None or not VERSION_LINE.search(source):
        return files
    return dict(files, **{"package.py": VERSION_LINE.sub(lambda m: m.group(1) + version.encode() + m.group(3), source, count=1)})


def release_state(name, files, B, deps=None):
    """(state, version) of these sources against the brain: ("new", declared) when nothing is installed or the declared version is
    above the installed one; ("same", installed) when the sources at the installed version compile to the installed release (an
    install writes nothing); else ("changed", the installed version one patch on): a release never changes, so it needs that bump"""
    current = B.read("installed:" + name)
    declared = load(name, files).line["version"]
    if not current:
        return "new", declared
    body = json.loads(current["body"])
    have, digest = body.get("version"), body.get("digest")
    if not have or version_key(declared) > version_key(have):
        return "new", declared
    same = with_version(files, have)
    try:
        if json.loads(compile_package(lambda folder: same if folder == name else files_for(folder, name, same, B, deps),
                                      name)["release.json"])["digest"] == digest:
            return "same", have
    except Refused:
        pass                                            # the full plan says why, against the stamped version
    parts = have.split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    return "changed", ".".join(parts)


def stamped(name, files, B, deps=None):
    state, version = release_state(name, files, B, deps)
    return files if state == "new" else with_version(files, version)


def files_for(folder, name, files, B, deps):
    """a used package's files while stamping: as plan() reads them"""
    if folder == name:
        return files
    line = load(name, files).line
    uses = {used.lower() for used in (line.get("uses") or {})} | {"base", "shell"}
    if deps and folder not in uses:
        return deps(folder)
    return used_package(B, folder, deps, line) if deps else installed_files(B, folder)


# ── Small helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def version_key(version):
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version or ""):
        raise Refused("version %r: a version is numbers joined by dots" % version)
    return tuple(int(part) for part in version.split("."))


def satisfies(version, wanted):
    """whether a version is inside a declared range: "^1.60.0" is 1.60.0 up to, not including, 2.0.0 ("^0.30.6": up to 0.31.0,
    "^0.0.3": 0.0.3 only), a bare "1.2.3" is that version only"""
    if not re.fullmatch(r"\^?[0-9]+(\.[0-9]+)*", wanted or ""):
        raise Refused("range %r: a range is ^<version> or <version>" % wanted)
    have, low = version_key(version), version_key(wanted.lstrip("^"))
    width = max(len(have), len(low))
    have, low = have + (0,) * (width - len(have)), low + (0,) * (width - len(low))
    if not wanted.startswith("^"):
        return have == low
    fixed = next((i for i, part in enumerate(low) if part), width - 1) + 1     # up to the first non-zero part, inclusive
    return have >= low and have[:fixed] == low[:fixed]


def same_json(a, b):
    if a == b:
        return True
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return False


def as_dict(body):
    return body if isinstance(body, dict) else json.loads(body)
