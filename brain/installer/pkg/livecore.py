"""pkg.livecore · whether the brain an install writes to RUNS a core feature, not only whether the checkout's core has it.

A core feature is named by its marker: a text in one core file (def is_account_scope( in core/api/automations.py, say). The
commit that brought it is the first in this repository's history where that file holds the marker (git log -S). The live brain
runs it when its build (/healthz "build", the commit its image was made from) contains that commit. A schema step cannot say
this: a core change with no step of its own leaves shared/deploy/SCHEMA_SEQ, and readyz's code_step, where they were.

    use(origin)          the brain the install writes to; read once, its /healthz build
    runs(path, marker)   the pinned core holds the marker, and (when a brain is in use) its build contains the marker's commit

A released copy has no history (installer/pkg/release.py): the brain runs a feature when its build is the very one this copy was released as.

Fail-closed: a brain that does not answer, a build this repository does not have, or a marker git cannot place -> not run. With
no brain in use (a compile on its own, a test) only the pinned core's text decides, as before.
"""
import json, os, subprocess

from . import release
from .corepath import core_path
from .source import work_tree

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # brain/: any folder of the repository
LIVE = {"origin": None, "build": None}
_TEXT, _COMMIT = {}, {}


def use(origin, fetch=None):
    """the brain in use, and its build ("" when it does not answer)"""
    if LIVE["origin"] == origin and LIVE["build"] is not None: return LIVE["build"]
    try: build = (fetch or healthz)(origin).get("build") or ""
    except Exception: build = ""
    LIVE.update(origin=origin, build=build if isinstance(build, str) else "")
    return LIVE["build"]


def healthz(origin):
    from .wire import http                              # its client name: the edge turns away a bare urllib
    status, _, body = http("GET", origin.rstrip("/") + "/healthz", timeout=15)
    return json.loads(body) if status == 200 else {}


def git(*args):
    try: p = subprocess.run(["git", "-C", REPO] + list(args), capture_output=True, text=True)
    except FileNotFoundError: return 127, ""
    return p.returncode, p.stdout.strip()


def released_as():
    """the build this copy was released as; None in a git work tree, whose history answers instead"""
    if work_tree(REPO): return None
    try: return (release.read(REPO) or {}).get("build")
    except release.Differs: return None


def has_text(path, marker):
    """the pinned core's file holds the marker"""
    if path not in _TEXT:
        try: _TEXT[path] = open(core_path(*path.split("/")), encoding="utf-8").read()
        except OSError: _TEXT[path] = ""
    return marker in _TEXT[path]


def commit_of(path, marker):
    """the first commit in which core/<path> holds the marker, or None"""
    if (path, marker) not in _COMMIT:
        rc, out = git("log", "--format=%H", "--reverse", "-S" + marker, "HEAD", "--", "core/" + path,
                      ":(top)core/brain/core/" + path, ":(top)core/" + path)   # core/brain/core and core/ at the top: its earlier places, so its history is found
        _COMMIT[(path, marker)] = out.splitlines()[0] if rc == 0 and out else None
    return _COMMIT[(path, marker)]


def note():
    """what a hold adds when the brain's build is not in this clone: the hold may be only this clone's lag"""
    build = LIVE["build"]
    if LIVE["origin"] and build and git("cat-file", "-e", build + "^{commit}")[0] != 0:
        return " (the brain's build %s is not in this clone: git fetch origin, then install again)" % build
    return ""


def runs(path, marker):
    """path under core/ (api/automations.py); see the module's words"""
    if not has_text(path, marker): return False
    if LIVE["origin"] is None: return True
    if LIVE["build"] and released_as() == LIVE["build"]: return True
    build, feature = LIVE["build"], commit_of(path, marker)
    if not build or not feature: return False
    return git("merge-base", "--is-ancestor", feature, build)[0] == 0
