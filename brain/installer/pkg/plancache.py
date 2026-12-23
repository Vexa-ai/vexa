"""pkg.plancache · plan once per run: a dry run keeps its plans and every read they were made from; the next run of the same
install (the real run after the install wrapper's dry run, or a dry run again with --accept-stops) proves the brain still answers every one of
those reads as it did, in bulk (wire.replay), and then writes those same plans instead of planning again.

What makes a kept plan the plan this run would make: the same brain and caller, the same pkg code, the same commit and the same
bytes of every package folder, the same packages named in the same order, the same options that change a plan (--accept-misfits,
--no-land, the stand seed), the same live core build (livecore), younger than MAX_AGE, and every read answered the same (a
record's rev, body, grants, links, filing and substrate facts; every kind's and collection's members; every narrow query). Any
one differs: nothing kept is used, and the run plans as before. The stops are never kept: needs_words runs on the plan again,
so --accept-stops is checked against this run, and the batch's request_id is still the sha256 of its ops.
"""
import hashlib
import json
import os
import time

from . import livecore
from .disk import folders, from_disk
from .source import NotMain, git

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(os.path.expanduser("~/.cache/vexa-pkg"), "plans")
MAX_AGE = 1800                                     # seconds a kept plan may be used: a dry run, then its real run
PLAN_OPTS = ("accept", "land", "seed", "git")      # the options a plan depends on (dry_run, accept_stops, words do not)


def code_sha():
    h = hashlib.sha256()
    for name in sorted(os.listdir(HERE)):
        if name.endswith((".py", ".json")):
            with open(os.path.join(HERE, name), "rb") as f:
                h.update(name.encode() + b"\0" + f.read() + b"\0")
    return h.hexdigest()


def head_of(folder):
    """the commit a folder sits on; "" outside a git work tree"""
    try:
        return git(folder, "rev-parse", "HEAD")
    except NotMain:
        return ""


def tree_sha(roots):
    """every package folder's files, as from_disk reads them, and the commit they sit on (a used package's dirty folder is
    planned from its committed files: hot.live_sources)"""
    sources, where = from_disk(*roots), folders(*roots)
    h = hashlib.sha256()
    for name in sorted(where):
        for path, content in sorted(sources(name).items()):
            h.update(("%s/%s" % (name, path)).encode() + b"\0" + (content if isinstance(content, bytes) else content.encode()) + b"\0")
    heads = sorted({head_of(f) for f in where.values()})
    h.update(json.dumps(heads).encode())
    return h.hexdigest()


def key_of(origin, caller, roots, names, opts):
    return {"origin": origin, "caller": caller, "names": list(names), "code": code_sha(), "tree": tree_sha(roots),
            "opts": {k: (list(opts[k]) if isinstance(opts.get(k), (list, tuple)) else opts.get(k)) for k in PLAN_OPTS},
            "core_build": livecore.use(origin) if origin else None}


def path_of(origin, caller, names):
    return os.path.join(DIR, hashlib.sha256(json.dumps([origin, caller, sorted(names)]).encode()).hexdigest()[:24] + ".json")


def save(key, todo, plans, log):
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    path = path_of(key["origin"], key["caller"], key["names"])
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": key, "at": time.time(), "todo": todo, "plans": plans, "log": log}, f, ensure_ascii=False)
    os.replace(tmp, path)
    return path


def load(key, now=None):
    """the kept plans for exactly this key, younger than MAX_AGE; else (None, why)"""
    path = path_of(key["origin"], key["caller"], key["names"])
    try:
        with open(path) as f:
            kept = json.load(f)
    except (OSError, ValueError):
        return None, "no kept plan"
    if kept.get("key") != key:
        differ = sorted(k for k in key if kept.get("key", {}).get(k) != key[k])
        return None, "kept plan is of another %s" % ", ".join(differ)
    if (now or time.time()) - kept.get("at", 0) > MAX_AGE:
        return None, "kept plan older than %d s" % MAX_AGE
    return kept, None


def drop(key):
    try:
        os.remove(path_of(key["origin"], key["caller"], key["names"]))
    except OSError:
        pass
