"""The records of a release, as the brain takes them (`release_record` of brain-api.v1).

Nothing here is an id: a record names others by their key, and the brain puts the ids there. Beside `key`, `body`, `links` and
`grants` a record may say five things more:

    space   the key of the group in whose names its key stands; without it, the names of whoever installs
    once    written by the first install only: people edit it afterwards, and a later release leaves it as it is
    owns    with `once`, the fields that stay the package's: a later release still moves them
    literal the body is taken letter by letter: a source file that says `@seed:...` keeps it, and no id is put there
    closed  {group: [its members]}: nobody else may read this collection; the brain refuses the release when anybody else could
"""
import json
import re

from pkg.read import Refused

from .release import EVERYONE

SEED, IDENTITY, BROKER = "@seed:", "@identity:", "@broker"
IN_A_GROUP = re.compile(r"@space\{([^|}]+)\|([^}]+)\}")
OPERATORS, PACKAGES = "operator:group", "collection:packages"


def records_of(parts):
    """Every record of a compiled release, in the order they are written; last what the brain keeps of the release itself."""
    manifest = json.loads(parts["release.json"])
    seeds = {path[:-len(".seed.json")]: json.loads(text) for path, text in parts.items() if path.endswith(".seed.json")}
    records = [record(seeds[path], json.loads(parts[path])) for path in sorted(seeds, key=lambda path: (seeds[path]["order"], path))]
    return records + [release_record(manifest, parts, seeds), installed_record(manifest, parts)]


def record(seed, body):
    """One record from its part and the part's seed, which says at which key it is written, who may see it and where it is filed"""
    out = {"key": seed["key"], "body": body}
    if seed.get("space"):
        out["space"] = seed["space"]
    if seed.get("once"):
        out["once"] = True
        if seed.get("owns"):
            out["owns"] = seed["owns"]
    if "closed" in seed:
        out["closed"] = seed["closed"]
    links = [{"kind": "in", **named(where, "dst")} for where in seed.get("in", ())]
    links += [{"kind": "member", **named(group, "dst")} for group in seed.get("member_of", ())]
    grants = [{"kind": right, **named(holder, "holder")} for right in ("change", "see") for holder in seed.get(right, ())]
    if links:
        out["links"] = links
    if grants:
        out["grants"] = grants
    return out


def named(name, end):
    """A name of a seed as one end of a link or a grant: {dst: id}, or {dst_key, dst_space?}; the same for a holder"""
    if name == "all":
        return {end: EVERYONE}
    if name.startswith(SEED):
        return {end + "_key": name[len(SEED):]}
    inside = IN_A_GROUP.fullmatch(name)
    if inside:
        return {end + "_key": inside.group(2), end + "_space": inside.group(1)}
    if name.startswith(IDENTITY) or name == BROKER:        # an automation's identity by its anchor; the brain's own broker
        return {end + "_key": name}
    raise Refused("unknown holder %r" % name)


def files_kept(parts, seeds):
    """{path: text} of the files that are no record of their own: package.py, the code a page runs. A package that uses this one is
    compiled against exactly these."""
    return {path: content.decode() for path, content in parts.items()
            if path not in seeds and not path.endswith(".seed.json") and path != "release.json"}


def release_record(manifest, parts, seeds):
    """The release itself, kept for good at its own key: what it holds, and the files it was made from"""
    files = files_kept(parts, seeds)
    check_leaks(manifest, files)
    body = {"kind": "PackageRelease", **{word: manifest[word] for word in ("package", "version", "digest", "uses", "types", "names")},
            "parts": len(manifest["parts"]), **{word: manifest[word] for word in ("contributions", "members", "rights", "public") if manifest.get(word)},
            "files": files}
    return {"key": "release:" + release_name(manifest), "body": body, "literal": True, "grants": [{"kind": "see", "holder": EVERYONE}]}


def installed_record(manifest, parts):
    """What is in force of this package; the pages find the package by it"""
    declares = {}
    for path, text in sorted(parts.items()):
        if path.startswith("declarations/") and not path.endswith(".seed.json"):
            one = json.loads(text)
            declares[one["key"]] = one["value"]
    body = {"kind": "Installed", "package": manifest["package"], "release": release_name(manifest), "version": manifest["version"],
            "digest": manifest["digest"], **{word: manifest[word] for word in ("sidebar", "audience", "provides") if manifest.get(word)}}
    if manifest.get("audiences"):
        body["audiences"] = [dict({k: v for k, v in one.items() if k != "key"}, id=SEED + one["key"]) for one in manifest["audiences"]]
    if manifest.get("expects"):
        body["expects"] = manifest["expects"]
    if declares:
        body["declares"] = declares
    return {"key": "installed:" + manifest["package"].lower(), "body": body, "links": [{"kind": "in", "dst_key": PACKAGES}],
            "grants": [{"kind": "change", "holder_key": OPERATORS}, {"kind": "see", "holder": EVERYONE}]}


def release_name(manifest):
    return "%s@%s" % (manifest["package"], manifest["version"])


import re

from pkg.read import Refused

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
RESERVED = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|^(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk_live_|sk_test_|rk_live_|rk_test_|sk-ant-|ghp_|gho_|github_pat_|xox[abp]-|AKIA|AIza)[A-Za-z0-9_-]{12,}"
                    r"|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|\bBearer [A-Za-z0-9._~+/-]{20,}")


def leaks(files):
    """["path: an email on <domain>", "path: a key or a token", ...]: each address on a domain that is not reserved for examples,
    our own included, and each text shaped like a key"""
    found = ["%s: an email on %s" % (path, domain.lower()) for path in sorted(files) for domain in EMAIL.findall(files[path])
             if not RESERVED.search(domain.lower())]
    found += ["%s: a key or a token" % path for path in sorted(files) if SECRET.search(files[path])]
    return list(dict.fromkeys(found))


def check_leaks(manifest, files):
    """Refuses a release whose files hold such an address. A real name cannot be told from a made-up one: that stays the author's care."""
    found = leaks(files)
    if found:
        raise Refused("%s %s: its release would publish %s; use a reserved domain (name@x.example, .test, .invalid) or an invented "
                      "name instead: a release is readable by everyone signed in" % (manifest["package"], manifest["version"], "; ".join(found[:5])))
