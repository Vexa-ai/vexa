"""The sign-ins kept on this machine, one file for each brain, and which brain a command means."""
import contextlib
import fcntl
import json
import os
import re
import stat
import threading
import urllib.parse

from .request import origin_of

ENV = "VEXA_BRAIN"
UNSET = ("which brain? none is set: export %s=https://<your brain> (or pass --brain <origin>), or sign in once with "
         "`python3 -m pkg signin --brain <origin>`, which keeps that origin for every tool" % ENV)
RENEWING = threading.Lock()
ONE_WORD = re.compile(r"[!-~]+")         # what a header takes: the library names all of a value it refuses, so it is asked here first


def home():
    """The folder of the sign-ins and of the install log. Someone with a second account on this machine names another one."""
    return os.environ.get("VEXA_PKG_HOME") or os.path.join(os.path.expanduser("~"), ".config", "pkg")


def brain_origin(given=None, env=None):
    """The brain a command talks to: `given` (its --brain), else $VEXA_BRAIN, else the origin of the one sign-in kept here. There is no
    built-in default: with none of them, or sign-ins to several brains, it stops and says how to name one."""
    env = os.environ if env is None else env
    if given:
        return origin_of(given)
    if env.get(ENV):
        return origin_of(env[ENV], ENV)
    found = signed_in()
    if len(found) == 1:
        return found[0]
    if found:
        raise SystemExit("which brain? signed in to %s: export %s=<one of them> (or pass --brain <origin>)" % (", ".join(found), ENV))
    raise SystemExit(UNSET)


def signed_in():
    """The origins this folder holds a sign-in for: the one each file names, else its token endpoint's. A file under another name than
    its origin's is none."""
    found = set()
    for name in sorted(os.listdir(home())) if os.path.isdir(home()) else ():
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(home(), name)) as f:
                store = json.load(f)
            origin = store.get("origin")
            if not origin:
                parts = urllib.parse.urlsplit(store["token_endpoint"])
                origin = "%s://%s" % (parts.scheme, parts.netloc)
            origin = origin_of(origin)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, SystemExit):
            continue
        if os.path.basename(store_path(origin)) == name:
            found.add(origin)
    return sorted(found)


def store_path(origin):
    return os.path.join(home(), urllib.parse.urlsplit(origin).netloc.replace(":", "_") + ".json")


def load_store(origin):
    try:
        with open(store_path(origin)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_store(origin, store):
    """Written whole or not at all: each writer has a file of its own, then renames it"""
    store = dict(store, origin=origin)                  # brain_origin() reads it back
    os.makedirs(home(), mode=0o700, exist_ok=True)
    path = store_path(origin)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(store, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)                              # a copy of the token never stays behind a failed write


def token_in(path):
    """The token in a file of the person's own, which is held to what save_store does: nobody else on this machine may read it. What a
    shell pipes in has no such file."""
    with open(path, encoding="utf-8") as f:
        mode = os.fstat(f.fileno()).st_mode
        if stat.S_ISREG(mode) and mode & 0o077:
            raise SystemExit("others on this machine may read or write the token in %s: nothing was sent. Make a new token, in a file that "
                             "only you can read (chmod 600)" % path)
        return sendable(f.read().strip(), "what %s holds" % path)


def sendable(token, what):
    """The token, if it can go into a header. One that cannot is never shown."""
    if not isinstance(token, str) or not ONE_WORD.fullmatch(token):
        raise SystemExit("%s is not one token, a single word of plain characters: nothing was sent" % what)
    return token


@contextlib.contextmanager
def renewing(origin):
    """One renewal at a time for a sign-in: across this process's threads and across processes (a lock file beside the store)"""
    os.makedirs(home(), mode=0o700, exist_ok=True)
    with RENEWING, open(store_path(origin) + ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
