"""The keys a release is sent with have the form in which the core looks for them (shared/contracts/api.v1/release.keys.json).

The core finds what is in force of a package, its setups, its releases and the folder of a collection by their keys. Nobody refuses a key of
another form: the core would not find the record, and take it for one that is not there. The core is held to the same file on its side
(shared/checks/gates/contractcode). Here every key is taken out of the compiled packages of full/ and of packages/, and looked for as the
core does; those of the extension points are in contributions_test.py, whose packages have some."""
import json
import os
import re

from where import FULL, OPEN, SAMPLES
from pkg.read import BASE, from_disk
from pkg.release import compile_package, records_of

with open(os.path.join(OPEN, "shared", "contracts", "api.v1", "release.keys.json")) as f:
    CONTRACT = json.load(f)
ELSEWHERE = {"contribution"}
SEED = "@seed:"

seen = {}                                        # {word: the keys met}


def has_form(word, key):
    """This key is one of that word, as the core reads it"""
    said = CONTRACT["keys"][word]
    assert re.search(said["form"], key), "%s is not %s" % (key, said["form"])
    assert not said.get("folder") or re.search(CONTRACT["folder_form"], key), "%s is not %s" % (key, CONTRACT["folder_form"])
    seen.setdefault(word, set()).add(key)


def folder(key):
    """core_apply_folder"""
    return key.split(":")[1].split("/")[0]


sources = from_disk(FULL, SAMPLES)
for name in sorted(sources.names()):
    by_kind = {}
    for record in records_of(compile_package(sources, name)):
        if isinstance(record["body"], dict):
            by_kind.setdefault(record["body"].get("kind"), []).append(record)
    (installed,), (release,) = by_kind["Installed"], by_kind["PackageRelease"]
    package = installed["body"]["package"]
    has_form("installed", installed["key"])
    assert installed["key"] == "installed:" + package.lower(), installed["key"]
    has_form("release", release["key"])
    assert release["key"] == "release:" + installed["body"]["release"], release["key"]
    for setup in by_kind.get("Setup", ()):
        has_form("setup", setup["key"])
        assert setup["key"].startswith("setup:" + package.lower() + "/"), setup["key"]
    for collection in by_kind.get("Collection", ()) if name != BASE else ():      # Base's own are everyone's, under no folder
        has_form("collection", collection["key"])
        assert {folder(setup["key"]) for setup in by_kind["Setup"]} == {folder(collection["key"])}, collection["key"]
    for connection in by_kind.get("Connection", ()):
        has_form("connection", connection["key"])
        assert connection["key"] == "connection:" + connection["body"]["name"], connection["key"]
    for identity in by_kind.get("Identity", ()):
        has_form("automation-identity", identity["key"])
        anchor = identity["body"]["automation"]
        assert anchor.startswith(SEED) and identity["key"] == "automation-identity:" + anchor, (identity["key"], anchor)
        has_form("automations", anchor[len(SEED):])

assert set(seen) == set(CONTRACT["keys"]) - ELSEWHERE, "no package here shows a key of %s" % sorted(set(CONTRACT["keys"]) - ELSEWHERE - set(seen))
print("release keys ok: %s" % ", ".join("%d %s" % (len(keys), word) for word, keys in sorted(seen.items())))
