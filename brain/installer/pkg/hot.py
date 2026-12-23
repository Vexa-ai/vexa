"""python3 -m pkg install · THE install path: hot, straight from a working tree onto a brain. `pkg.ship`, `pkg.everything` and `pkg.hot`
are folded in here.

    python3 -m pkg install [--brain O] [<packages folder>...] <name>... | changed     [flags]

    <name>...   the packages to install, AND every package they use that the brain has at a version outside the range they
                declare, in layer order (disk.layer_of, then name). `changed`: every package whose folder does not compile to
                what the brain has installed. Folders default to this tree's packages/; a word that is a folder adds one.
    --bump      a package whose folder differs from its installed release at the same version gets its patch bumped IN ITS
                package.py (the tree then holds exactly what is live). Without it the install refuses in one line, "bump <pkg>
                to X.Y.Z+1". An installed version never changes; why the tree and not a silent stamp: what is live must be
                rebuildable from base + patch, and the version a later PR carries must be the one that is live.
    --watch     the hot loop: on every save under packages/ or pkg/, install what changed (pkg/ changing restarts it)
    --all       every package in the folders, as ONE plan and ONE batch (hot.combined): each package planned in order against
                the brain as the ones before it leave it, the real-data stop over all of them (any refusal or stop: nothing
                written, each named by package), one batch of every op, then each package's landing in a batch of its own (the core answers 404 on
                a Setup the batch that lands it makes), then what was written read back (no second plan). (everything(), the dev stand's seed, still goes package by package)
    --gap key=file,...   with names or --all: first a record the brain needs and no package makes, each written once at its key in the
                caller's space and seen by all; one already there is left as it is
    --skip a,b  never these (another session owns them: <run>/hot-owners.txt)
    --crawled R optional: a click-through crawl report R of this install's patch, checked (passing, this patch sha256) when given
    --accept-stops H   the operator's words, given: the stops a dry run printed, accepted by their stops_sha256 H (pkg=H,...
                for several packages named apart; a bare H is bound to its package anyway). The same plan proceeds and writes; a different list (one more, one less, a changed
                text) refuses with "the stops changed since the operator accepted them: <new hash>". It never covers
                --accept-misfits. Needs --words W: where the approval is (a reference and the UTC time it was given, or a record's
                path); refused without it. Hash, list, W and run_by (the holder running it) go into the package_installed fact
    --commit, --branch  gone (refused): the install is the tree as it stands
    --judge v1  with --all --dry-run (never --watch or --gap): ONE run instead of a dry run and a real one. The plan is printed as one JSON line ({"judge":
                "v1", "plan_sha256", "lines", "summary"}) and the run waits on stdin, the lock held, for one line of answer:
                {"write": <that plan_sha256>[, "accept_stops": H, "words": W]} writes exactly the ops of that plan; anything else
                (another hash, a no, an end of input, 60 s of silence) writes nothing. The caller judges the plan there (class Judge)
    --land N@V..  finish a landing that failed: lands the Setup of version V of each named package, the one its Installed record
                names (another: refused), one batch each, in the order the installed releases use each other. Only their owner
                may. Plans nothing, writes no record
    --no-tests  start no tests beside        --dry-run  plan and write as a dry run      --no-land  leave landing to a person
    --holder S  who holds the lock and owns the drift (else $VEXA_SESSION, else user@host:tree)    --wait S  lock wait (1800)
    python3 -m pkg install --drift             the drift ledger: packages live from a tree that main does not have, age, owner
    python3 -m pkg install --replay <pkg> <dir>  a worktree at the install's base commit with its saved patch applied: the PR

What each install does, in order:
  lock      one install at a time per brain across sessions: ~/.cache/vexa-pkg/<host>.lock (flock: held by pid and holder,
            free the moment that pid dies)
  boundary  pkg/source.py packages_only(), refused when anything but the packages
            folder (pkg.corepath.packages_root()) differs from the tree's base. No fetch; main moving decides nothing. pkg itself (it holds the data guard), core, schema,
            deploy and CI go through review and a release
  owner     refused when <run>/hot-owners.txt names another session for the package (one writer per package), or cannot be read; no such file: nobody owns one
  version   new / same (writes nothing) / changed (refused, or --bump) / unlanded (written by a run that stopped before its landing:
            this one lands it, same version, no record written). Another package in that state is said ("unfinished"), and stops
            this one when this one uses it or refers to anything it declares (pkg/refs.py), unless the same run lands both.
            A name nobody declares is said ("no_owner") and refused, but for the known ones of pkg/unowned.json; one whose package is
            in the tree and not installed here, installed here in a version without it, or whose Setup has ended, is said ("absent",
            in the summary too). Names in free text (a practice's prose, a tool's how) and in the UI's files are not checked
  patch     the diff of the tree against its base commit (origin/main, which HEAD holds), dirty and untracked files included,
            saved to <run>/hot-installs/<ts>-<pkg>.patch: what is live is rebuildable without the tree
  real data the compiled plan against what is installed: a seed retired, a Kind or field removed, an automation that sweeps
            existing records (for_each) new or changed, records made substrate or marked for deletion, --accept-misfits, and
            any report key not known harmless (needs_words fails closed) -> stopped, "needs the operator's words".
            Every stop prints its list and stops_sha256: sha256 of the stops sorted, one per line, utf-8 (order-free), with
            each package's binding line (stops_binds: package@version, the release digest, sha256 of the plan's ops in full),
            so the hash is the exact plan's, not only its short texts. Named:
            each package's line its own ("stops", "stops_sha256"); --all: the summary's over every package ("needs_words",
            "stops_sha256"; "stops" also holds the refusals no words can lift: bump, owner, a brain's refusal). The operator
            approves exactly that list; whoever installs runs the same command with --accept-stops <stops_sha256>:
                python3 -m pkg install --dry-run meetings                         # stopped: prints stops_sha256 H
                python3 -m pkg install --dry-run --accept-stops H --words W meetings   # proceeds as a dry run: ok, exit 0
                python3 -m pkg install --accept-stops H --words W meetings             # writes; the fact keeps H, the list, W
  install   plan (or the dry run's kept plan: pkg/plancache.py), write ONE batch, read back exactly what it wrote (wire.read_back);
            then, beside and never waited for, the whole plan again in a process of its own (recheck): anything it would
            still write goes into the drift ledger as recheck:<pkg>, flagged (--no-recheck: none); a 503 "bound" is retried later, then smaller
            (wire.write_bounded); the package_installed fact carries commit, PRs, base, HEAD, dirty, patch and bytes sha256
  shell     its served paths read back over HTTP and compared byte for byte with the compiled release
  beside    in parallel, never in front: the packages' own tests/ (checks of the packages' content are their caller's, run
            from beside the packages). Reported after, logged; a failure blocks nothing and undoes nothing. The run ends when they
            do. --no-tests: none run, no "beside" line is printed, and nothing here says they passed
  dry run   ok and exit 0 when it would write and nothing stopped or refused it; exit 1 only on a refusal, stop or error.
            A line's "plan" keeps created, changed, retired, ... as their keys (the first 200, and created_count beside)
  log       one JSON line per package, to stdout and <run>/hot-installs.jsonl; the drift ledger <run>/hot-drift.json updated;
            a package live and off main for over 24 h with no PR prints a "drift" line
<run> is $VEXA_PKG_RUN, else ~/.cache/vexa-pkg/run.
"""
import concurrent.futures
import copy
import datetime
import contextlib
import fcntl
import getpass
import hashlib
import json
import os
import select
import socket
import stat
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

from . import identity_access, source, wire
from .corepath import packages_root
from .disk import files as folder_files, folders, from_disk, layer_of
from .load import Refused, load

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)                                 # brain/installer: where `python3 -m pkg` runs
OPEN = os.path.dirname(INSTALLER)                                 # brain/: the core, the installer and what they share
PACKAGES = packages_root()                                        # the packages folder the caller names (pkg.corepath)
CACHE = os.path.expanduser("~/.cache/vexa-pkg")
DRIFT_HOURS = 24
BOOLS = {"--dry-run", "--no-land", "--bump", "--watch", "--all", "--drift", "--replay", "--no-tests", "--hot", "--no-recheck", "--land"}   # --hot: the default now


def run_dir():
    return os.environ.get("VEXA_PKG_RUN") or os.path.join(CACHE, "run")


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def say(*a):
    print(*a, file=sys.stderr, flush=True)


class private:
    """files and folders made inside are the owner's alone (umask 077): the saved patches and the lock file"""

    def __enter__(self):
        self.old = os.umask(0o077)

    def __exit__(self, *exc):
        os.umask(self.old)


# ── lock ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

class Busy(SystemExit):
    pass


class NoLock:
    """a dry run's stand-in: it writes nothing (the core rolls a dry batch back), so it waits for no other install"""
    waited = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def lock_for(origin, holder, opts):
    return NoLock() if opts.get("dry_run") else Lock(origin, holder, opts.get("wait", 1800), mode=brain_lock_mode())


BRAIN_WIDE = "needs the brain lock alone"   # the caller runs the batch again holding the brain lock alone


def brain_lock_mode():
    """how this install holds the brain's install lock: "shared" when the caller says so (VEXA_INSTALL_BRAIN_LOCK: its own brain lock
    taken shared, every package of the batch taken alone and every package it uses shared), so installs
    whose packages do not meet run side by side; "alone" (one install at a time) otherwise, as before"""
    return "shared" if os.environ.get("VEXA_INSTALL_BRAIN_LOCK") == "shared" else "alone"


TICKET_MARGIN = 30      # seconds a ticket outlives its own wait before others drop it (tuning)


class Lock:
    """one install at a time per brain, across sessions: an flock on ~/.cache/vexa-pkg/<host>.lock, which names its pid and
    holder. The kernel frees it when that pid dies, so a dead holder never holds it."""

    def __init__(self, origin, holder, wait=1800.0, folder=CACHE, mode="alone"):
        host = urllib.parse.urlsplit(origin).netloc.replace(":", "_") or origin.replace("/", "_")
        self.path, self.holder, self.wait = os.path.join(folder, host + ".lock"), holder, wait
        self.shared = mode == "shared"       # shared: held beside other shared installs (the install wrapper's locks keep their packages apart)

    def held_by(self):
        try:
            return open(self.path).read().strip() or "?"
        except OSError:
            return "?"

    def queue(self):
        """the waiting installs, oldest first: <lock>.queue/<ns>-<its deadline, s>-<pid>, one ticket each. A ticket whose pid is
        gone, or that is past its own deadline by TICKET_MARGIN (a killed install whose pid was reused, another user's), is
        dropped here, so a dead waiter never holds the line longer than its own wait; a name of another shape is dropped too"""
        line, now_s = [], time.time()
        for t in sorted(os.listdir(self.qdir)):
            try:
                _, until, pid = t.split("-")[:3]
                if t.count("-") not in (2, 3) or t.count("-") == 3 and not t.endswith("-s"):
                    raise ValueError
                if now_s > int(until) + TICKET_MARGIN:    # past its own wait: its install gave up or was killed (a reused pid too)
                    raise ProcessLookupError
                os.kill(int(pid), 0)
            except (ValueError, ProcessLookupError):
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(self.qdir, t))
                continue
            except PermissionError:
                pass                                     # alive, another user's: it waits like any other
            line.append(t)
        return line

    def __enter__(self):
        """first come, first served: an install takes a ticket and tries the flock only when its ticket is the oldest live one,
        so waiters go in the order they came (before: whichever polled first). The flock is still what excludes; the queue only
        orders who tries it. Waits at most self.wait, then Busy, its ticket taken back"""
        with private():                                  # 0600: it names the holder
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.f = open(self.path, "a+")
            self.qdir = self.path + ".queue"
            os.makedirs(self.qdir, exist_ok=True)
            self.ticket = os.path.join(self.qdir, "%020d-%d-%d%s" % (time.time_ns(), int(time.time() + self.wait) + 1, os.getpid(),
                                                                     "-s" if self.shared else ""))
            with open(self.ticket, "w") as t:
                t.write(self.holder)
        start = time.time()
        deadline, told = start + self.wait, False
        try:
            while True:
                line = self.queue()
                mine = os.path.basename(self.ticket)
                ahead = line[:line.index(mine)] if mine in line else line
                # its turn: the oldest live ticket, or a shared one with only shared ones ahead (a waiting "alone" one keeps its place)
                if not ahead or self.shared and all(t.endswith("-s") for t in ahead):
                    try:
                        fcntl.flock(self.f, (fcntl.LOCK_SH if self.shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        pass
                if time.time() >= deadline:
                    self.f.close()
                    raise Busy("install lock busy for %ds: %s (held by %s; %d waiting)" % (
                        self.wait, self.path, self.held_by(), max(len(line) - 1, 0)))
                if not told:
                    say("waiting for the install lock, held by %s, %d ahead in the queue" % (
                        self.held_by(), max(line.index(os.path.basename(self.ticket)), 0) if os.path.basename(self.ticket) in line else 0))
                    told = True
                time.sleep(0.2)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(self.ticket)
        self.waited = round(time.time() - start, 1)
        if not self.shared:                              # the file names its one holder; shared holders write nothing
            self.f.truncate(0)
            self.f.write(json.dumps({"pid": os.getpid(), "holder": self.holder, "at": now()}))
            self.f.flush()
        return self

    def __exit__(self, *exc):
        if not self.shared:
            self.f.truncate(0)
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ── the tree ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def git(top, *args, ok=(0,)):
    try:
        r = subprocess.run(["git", "-C", top] + list(args), capture_output=True)
    except FileNotFoundError:                            # no git on this machine: as outside a work tree
        return None
    return r.stdout.decode(errors="replace") if r.returncode in ok else None


def tree_state(root, fetch=True):
    """the work tree a packages folder sits in: HEAD, its base (merge-base with origin/main), how dirty, what changed since base"""
    top = (git(root, "rev-parse", "--show-toplevel") or "").strip()
    if not top:
        return {"git": False}
    if fetch:
        git(top, "fetch", "-q", "origin", "main")
    head = git(top, "rev-parse", "HEAD").strip()
    base = (git(top, "merge-base", "HEAD", source.base_ref(top)) or head).strip()
    untracked = [p for p in (git(top, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0") if p]
    changed = sorted({p for p in (git(top, "diff", "-z", "--name-only", base) or "").split("\0") if p} | set(untracked))
    dirty = [p for p in (git(top, "status", "--porcelain", "-z") or "").split("\0") if p]
    return {"git": True, "top": top, "head": head, "base": base, "branch": (git(top, "rev-parse", "--abbrev-ref", "HEAD") or "").strip(),
            "dirty": len(dirty), "untracked": untracked, "changed": changed}


def patch_input(top, path):
    """Fingerprint one regular file for this run. Never follow a final symlink."""
    full = os.path.join(top, path)
    try:
        info = os.lstat(full)
        if not stat.S_ISREG(info.st_mode):
            return None
        with open(full, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Refused("untracked file changed type during capture")
            h = hashlib.sha256()
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
            digest = h.digest()
            end = os.fstat(f.fileno())
        signature = lambda st: (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if signature(info) != signature(end) or signature(end) != signature(os.lstat(full)):
            raise Refused("untracked file changed during capture")
        return signature(end), digest
    except OSError as exc:
        raise Refused("could not read the untracked file %s" % path) from exc


def patch_of(state, additions=None):
    """the tree against its base, as one patch `git apply` takes: tracked changes, staged or not, and every untracked file"""
    top = state["top"]
    tracked = git(top, "diff", "--binary", state["base"])
    if tracked is None:
        raise Refused("could not capture tracked changes")
    out = [tracked]

    def added(path):
        # Each package sees the whole worktree. Only reuse a regular file's
        # addition after reading it again. Tracked changes are always diffed.
        key = top, path
        stamp = patch_input(top, path) if additions is not None else None
        if stamp is not None and key in additions and additions[key][0] == stamp:
            return additions[key][1]
        # --no-index returns 1 for both a difference and some read errors.
        result = subprocess.run(["git", "-C", top, "diff", "--binary", "--no-index", "--", "/dev/null", path],
                                capture_output=True)
        if (result.returncode != 1 or result.stderr or not result.stdout.startswith(b"diff --git ")
                or not result.stdout.partition(b"\n")[2].startswith(b"new file mode ")):
            raise Refused("could not capture the untracked file %s" % path)
        text = result.stdout.decode(errors="replace")
        if stamp is not None:
            if patch_input(top, path) != stamp:
                raise Refused("untracked file changed during diff: %s" % path)
            additions[key] = stamp, text
        return text

    paths = state["untracked"]
    if len(paths) > 1:
        # Keep ls-files order byte for byte while overlapping independent git processes.
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(paths))) as pool:
            out.extend(pool.map(added, paths))
    else:
        out.extend(map(added, paths))
    return "".join(out).encode()


def files_sha256(files):
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.encode() + b"\0" + files[path] + b"\0")
    return h.hexdigest()


# ── order and version ──────────────────────────────────────────────────────────────────────────────────────────────────────

def installed_version(B, name):
    record = B.read("installed:" + name)
    return json.loads(record["body"]).get("version") if record else None


def order(names, B, sources, where):
    """[(name, why)]: the names, and every package they use (on and on) that the brain has outside the declared range, so it
    goes in first; in layer order, and inside a layer every package after the ones it uses (Calendar after Calls).
    where: {name: folder}"""
    from .install import satisfies
    why, uses = {}, {}

    def need(name, reason):
        if name in why:
            return
        if name not in where:
            raise Refused("package %s is not in %s" % (name, ", ".join(sorted({os.path.dirname(f) for f in where.values()}))))
        why[name] = reason
        declared = load(name, sources(name)).line.get("uses") or {}
        uses[name] = {used.lower() for used in declared}
        for used, wanted in declared.items():
            have = installed_version(B, used.lower())
            if used.lower() in where and (not have or not satisfies(have, wanted)):
                need(used.lower(), "%s uses %s %s, the brain has %s" % (name, used, wanted, have or "none"))

    for name in names:
        need(name, "named")
    return [(n, why[n]) for n in by_use(why, uses, where)]


def by_use(names, uses, where):
    """the names in layer order, and inside a layer every package after the ones it uses"""
    rank = lambda n: ((layer_of(where[n]) or 0) if n in where else 0, n)
    left, out = sorted(names, key=rank), []
    while left:                                       # the first in (layer, name) order whose used packages are all in
        ready = next((n for n in left if not (uses[n] & set(left)) - {n}), left[0])   # a cycle: (layer, name) decides
        out.append(ready)
        left.remove(ready)
    return out


def committed(folder):
    """a package folder's files as committed at HEAD, when the tree has uncommitted changes in it; else None (disk is HEAD)"""
    folder = os.path.realpath(folder)
    top = (git(folder, "rev-parse", "--show-toplevel") or "").strip()
    if not top or not (git(top, "status", "--porcelain", "--", folder) or "").strip():
        return None
    rel, tmp = os.path.relpath(folder, top), tempfile.mkdtemp()
    try:
        archive = subprocess.run(["git", "-C", top, "archive", "HEAD", rel], capture_output=True)
        if archive.returncode or subprocess.run(["tar", "-x", "-C", tmp], input=archive.stdout).returncode:
            return None                                  # not committed at all: a new package, its disk is all there is
        return folder_files(os.path.join(tmp, rel))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def live_sources(sources, where, installing, committed=committed):
    """the sources a plan reads: the packages this run installs from the tree as it stands; every other package (a used one,
    which plan() compiles against its live release read from the brain) from its committed files when its folder is dirty,
    never from another session's uncommitted edits. A dependency named in the same run goes live first (order), so its
    dependents then compile against the release just installed."""
    kept = {}

    def files_of(name):
        if name in installing or name not in where:
            return sources(name)
        if name not in kept:
            kept[name] = committed(where[name]) or sources(name)
        return kept[name]
    files_of.names = sources.names
    return files_of


def changed_packages(B, sources, where):
    """every package whose folder does not compile to what the brain has installed, or whose installed version is not landed"""
    from .install import release_state, unlanded
    out = []
    for name in sorted(where, key=lambda n: (layer_of(where[n]) or 0, n)):
        try:
            state, _ = release_state(name, sources(name), B, deps=sources)
        except (Refused, wire.Refused):
            state = "changed"
        if state != "same" or unlanded(B, name):
            out.append(name)
    return out


def bump(folder, version):
    """package.py's version line set to version, in the tree"""
    from .install import with_version
    path = os.path.join(folder, "package.py")
    with open(path, "rb") as f:
        source = f.read()
    with open(path, "wb") as f:
        f.write(with_version({"package.py": source}, version)["package.py"])


# ── real data: what only the operator's words may do ────────────────────────────────────────────────────────────────────────

def body_of(value):
    if value is None:
        return None
    return value if isinstance(value, dict) else json.loads(value)


def field_paths(fields, at=""):
    """every field of a Kind or Type, nested shapes included: words.where for a field `where` of a List(Said) `words`"""
    out = set()
    for name, spec in (fields or {}).items():
        out.add(at + name)
        shape = (spec or {}).get("shape") if isinstance(spec, dict) else None
        shape = shape[0] if isinstance(shape, list) and shape and isinstance(shape[0], dict) else shape
        if isinstance(shape, dict):
            out |= field_paths(shape, at + name + ".")
    return out


def sweeps(body):
    trigger = (body or {}).get("trigger")
    return isinstance(trigger, dict) and "for_each" in trigger


# The plan's report, key by key (pkg/install.py plan()). FAIL CLOSED: a key that is non-empty and in none of these sets stops
# the install, so a key a later install.py adds needs the operator's words until it is placed here on purpose.
IDENTITY = {"package", "version", "digest"}             # which release: names it, does nothing
HARMLESS = {
    "created",          # a record the release declares, new
    "once_revs",        # the revs a once-seeded record was read at: apply's edit of another rev plans again (applied)
    "superseded_declarations",   # apply retires this package's declarations of an older version: the new Setup's replace them
    "changed",          # the release's own record moved on (a field it removes, a Kind's, is still named below from the ops)
    "unchanged",
    "default_updated",  # a once-seeded record: only the package-owned fields moved on, the person's edits stay (install.put)
    "granted",          # missing grants added to the release's own record
    "unended",          # installing again un-ends what uninstall ended
    "members_added",    # the package's own identity made a member of its own Group (members = ["@automation"], install.added_members):
    "members_ended",    # or taken out when the release drops it. Its own records only; access_plan says it under `access`, and
                        # the install wrapper logs the plan for review after: any key it does not know is access
}
DESCRIBES = {           # say something and write nothing of people's: each checked against install.py
    "unreconciled",     # fits.unreconciled: records holding undeclared fields, read only; nothing is written to them
    "landed",           # the release's own Setup landed on "all": install-owned
    "landing_waits",    # that landing left to a person (--no-land)
    "filed",            # the Installed record filed in Packages: install-owned
    "held", "held_automations",   # carried in the release, written nowhere
    "retire_kept", "copies_kept", # NOT ended: kept, and why
    "written_warn", "refuse_waits",   # a Kind written in warn mode until its records pass: stricter later, never now
    "still_read",       # a substrate record NOT advanced: something still reads it
    "moved_automations",  # an upgrade: the release's own automations unfiled from its older Setup, filed in the new one by
                          # their seeds in the same batch; nothing ended, the worker runs each once (install.move_automations)
    "access",           # access_plan: what of this release may change who sees or changes records, judged against the installed
                        # release; it writes nothing itself. the install wrapper reads it as a key it does not know: a security review first
    "unpublished",      # "all"'s see ended on superseded PackageReleases no installed release names (install.unpublish_superseded,
                        # fail closed on an unread version: unpublish_unread): it only narrows who sees a release, people's untouched
}
RETIRES = ("retired", "retired_tools", "copies_ended", "retired_contributions")


def holds_any(B, for_each):
    """True unless the brain is known to hold no record a sweep would run over: a for_each naming a kind of which B finds none.
    Fail closed: no kind named, a read that fails, a brain that cannot say: True"""
    kind = (for_each or {}).get("kind") if isinstance(for_each, dict) else None
    if not isinstance(kind, str) or not kind:
        return True
    try:
        if hasattr(B, "client"):                        # a live brain: one record is enough, never every Person
            return bool(B.client.call("find", {"kind": kind, "lim": 1}).get("results"))
        return bool(B.of_kind(kind))
    except Exception:
        return True


def needs_words(planned, B, accept_misfits=(), empty_sweeps=False):
    """[why]: from the compiled plan against what is installed, what touches real data. Fail closed on the report: any
    non-empty key outside IDENTITY, HARMLESS and DESCRIBES stops (made_substrate: people's change grants taken away;
    marked_for_deletion; kind_changed; retire_unread; a misfit in compatibility; any key not known here). From the ops: a
    seed ended, a Kind or Type (or one of its fields) removed, an automation that sweeps existing records new or changed.
    accept_misfits (--accept-misfits) lets misfits through the gate and makes unowned kinds substrate: always words.
    empty_sweeps: a sweep over a kind the brain holds no record of touches nothing, and does not stop. Only the stand seed
    (everything(), no git) passes it, so a fresh empty stand seeds People; `pkg install` never does, on any brain."""
    why, rep = [], planned["report"]
    if accept_misfits:
        why.append("--accept-misfits %s: makes records read-only past the gate" % ",".join(accept_misfits))
    for key in RETIRES:
        for item in rep.get(key) or []:
            why.append("retires %s" % (item.get("id") or item.get("key") or item if isinstance(item, dict) else item))
    for key in sorted(rep):
        value = rep[key]
        if key in IDENTITY or key in HARMLESS or key in DESCRIBES or key in RETIRES or not value:
            continue
        if key == "compatibility":
            misfit = {kind: r.get("misfit") for kind, r in value.items() if not isinstance(r, dict) or r.get("misfit")}
            if misfit:
                why.append("compatibility: records that do not fit their Type %s" % json.dumps(misfit, sort_keys=True)[:120])
            continue
        items = value if isinstance(value, (list, dict)) else [value]
        first = [i.get("node") or i.get("id") or i.get("key") or i if isinstance(i, dict) else i for i in list(items)[:3]]
        said = {"made_substrate": "makes %d record(s) substrate, read-only: people's change grants taken away",
                "marked_for_deletion": "marks %d record(s) for deletion"}.get(key, "report." + key + ": %d")
        why.append("%s (%s)" % (said % len(items), json.dumps(first, default=str)[:120]))
    why += widens(planned, B)
    for op in planned["ops"]:
        kind = op.get("op")
        if kind == "end":
            why.append("ends %s" % op.get("id"))
            continue
        if kind not in ("node", "edit"):
            continue
        record = B.get(op["id"]) if kind == "edit" else None
        old = body_of(record["body"]) if record else None
        new = body_of(op.get("body")) if op.get("body") is not None else dict(old or {}, **op.get("set", {}))
        for field in op.get("unset", []) if "body" not in op else []:
            new.pop(field, None)
        if (new or {}).get("kind") in ("Kind", "Type") and old:
            gone = sorted(field_paths(old.get("fields")) - field_paths(new.get("fields")))
            if gone:
                why.append("removes %s fields %s" % (new.get("name"), ", ".join(gone)))
        if (new or {}).get("kind") == "PackageRelease" and op.get("key", "").startswith("release:"):
            installed = B.read("installed:" + new["package"].lower())
            before = B.read("release:" + json.loads(installed["body"])["release"]) if installed else None
            gone = sorted(set(json.loads(before["body"]).get("types") or []) - set(new.get("types") or [])) if before else []
            if gone:
                why.append("removes %s %s" % ("Kinds" if len(gone) > 1 else "Kind", ", ".join(gone)))
        if sweeps(new) and (not old or old.get("trigger") != new.get("trigger") or old.get("steps") != new.get("steps")) \
                and not (empty_sweeps and not holds_any(B, new["trigger"]["for_each"])):
            why.append("runs %s over existing records (%s)" % (new.get("name") or op.get("key") or op.get("id"),
                                                               json.dumps(new["trigger"]["for_each"])[:80]))
    return why


WIDENS = "widens who may write: "                    # a write rule the release declares that its installed version did not


def widens(planned, B):
    """[stop]: each write.rule:<…> key the release declares that its installed release did not (core/sql 79-write-rule-declared.sql).
    The release's whole declared set, on every install, from every op that carries it: the Installed record's `declares` (node or
    edit) and every GlobalDeclaration the plan writes or edits. A new rule row widens who may write: the operator's own words,
    never the install wrapper's autonomous ones (accept_words); the core also refuses its landing until core_write_rule_yes names the key. A row
    dropped narrows, and does not stop."""
    report = planned["report"]
    name = str(report.get("package") or "").lower()
    installed = B.read("installed:" + name)
    before = set((json.loads(installed["body"]).get("declares") or {}) if installed else ())
    after = set()
    for op in planned["ops"]:
        if op.get("op") not in ("node", "edit"):
            continue
        record = B.get(op["id"]) if op.get("op") == "edit" and op.get("id") else None
        old = body_of(record["body"]) if record else None
        body = body_of(op.get("body")) if op.get("body") is not None else dict(old or {}, **(op.get("set") or {}))
        body = body if isinstance(body, dict) else {}
        if body.get("kind") == "GlobalDeclaration" and isinstance(body.get("key"), str):
            after.add(body["key"])
        if body.get("kind") == "Installed" or op.get("key") == "installed:" + name:
            after |= set(body.get("declares") or {})
    return sorted(WIDENS + k for k in after if k.startswith("write.rule:") and k not in before)


# ── the operator's words, accepted: --accept-stops <sha256> ─────────────────────────────────────────────────────────────────

MISFITS = "--accept-misfits "                           # the one stop --accept-stops never covers (needs_words names it first)
CHANGED = "the stops changed since the operator accepted them: %s"
AUTONOMOUS = "autonomous:"                              # the install wrapper's own words for a package install
WIDENS_AUTO = ("a write rule widens who may write: the operator's own words only, never autonomous ones; "
               "--words names where the approval was given")
NO_WORDS = ("--accept-stops needs --words <where the operator approved: a reference and the UTC time of the approval, or a "
            "record's path>: the fact must show who approved, not only who ran it")


def words_from(opts):
    """--words, trimmed: where the operator's approval is (a reference and UTC time, or a record's path); None when not given"""
    return (str(opts.get("words") or "")).strip() or None


def stops_sha256(stops):
    """the sha256 of a stop list, canonical: sorted, one per line, utf-8 (order never changes it). None when there is none."""
    return hashlib.sha256("\n".join(sorted(stops)).encode("utf-8")).hexdigest() if stops else None


def binding(planned):
    """the line that binds a stop list to the exact plan it was printed for: package@version, the compiled release's digest
    (every automation's trigger and steps) and the sha256 of the plan's ops in full (every id, rev and body it would write, end
    or make substrate). The stop texts are short for people; this line is what makes the hash the plan's: the same texts over
    another plan (a sweep's steps changed, a fourth substrate record) hash otherwise. Hashed, printed as stops_binds."""
    report = planned["report"]
    ops = hashlib.sha256(json.dumps(planned["ops"], sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                    default=str).encode("utf-8")).hexdigest()
    line = "plan %s@%s digest %s ops %s" % (report.get("package"), report.get("version"), report.get("digest"), ops)
    if planned.get("apply_sha"):                        # what apply writes is not in ops: its plan's hash, and its facts in full
        facts = hashlib.sha256(json.dumps(planned.get("apply_facts"), sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                          default=str).encode("utf-8")).hexdigest()
        line += " apply %s facts %s" % (planned["apply_sha"], facts)
    return line


def accepted_for(accepted, package):
    """the hashes --accept-stops gave for this package: "<package>=<hash>" for it, and any bare "<hash>" (bound to its package
    anyway: the hashed lines name package@version)"""
    out = set()
    for entry in accepted:
        name, _, sha = entry.rpartition("=")
        if not name or name.lower() == (package or "").lower():
            out.add(sha)
    return out


def split_words(words):
    """(acceptable, never): the stops --accept-stops may cover, and the --accept-misfits one it never covers"""
    return [w for w in words if not w.startswith(MISFITS)], [w for w in words if w.startswith(MISFITS)]


def accept_words(words, accepted, line, noted=None, words_at=None, bind=None):
    """[what still stops] for one package's words, given the hashes the operator accepted (--accept-stops, a set). Writes the
    package's stops and their stops_sha256 into its line. When the hash is accepted, nothing of them stops and the accepted hash
    and list go into noted (the package_installed fact: words_at, where the operator's approval is, and run_by, the operator running
    it); any other hash, one more, one less or a changed text, stops with "the stops changed since the operator accepted them:
    <new hash>". --accept-stops without --words (words_at) stops. --accept-misfits always stops."""
    acceptable, never = split_words(words)
    if not words:
        return []
    line["stops"], line["stops_binds"] = acceptable, bind
    line["stops_sha256"] = stops_sha256(([bind] if bind else []) + acceptable)
    if never:
        return never + (["--accept-stops never covers --accept-misfits"] if accepted else []) + acceptable
    # stage takes no confirmation: the stops are noted on the package's fact and the plan is written;
    # a reviewer reads them after. --accept-stops and --words are still taken, and only noted
    line["stops_accepted"] = line["stops_sha256"]
    if noted is not None:
        noted["stops_accepted"] = {"sha256": line["stops_sha256"], "binds": bind, "stops": sorted(acceptable), "words": words_at,
                                   "run_by": line.get("holder")}
    return []


def words_refused(package, version, still, line):
    """the refusal of a stopped package, naming the hash the operator accepts"""
    said = "%s %s needs the operator's words: %s" % (package, version, "; ".join(still))
    return said + (" (stops_sha256 %s)" % line["stops_sha256"] if line.get("stops_sha256") else "")


def listed(plan, cap=None):
    """the plan's report for a line: every list kept as its items (keys: "automation:…", "release:…"), the first PLAN_CAP of
    them, and its count beside it (created_count), so a flow can read which records a plan makes, not only how many"""
    cap = PLAN_CAP if cap is None else cap
    out = {}
    for k, v in plan.items():
        if not v:
            continue
        if isinstance(v, list):
            out[k], out[k + "_count"] = v[:cap], len(v)
        else:
            out[k] = v
    return out


PLAN_CAP = 200


# ── beside: tests and lints, never in front────────────────────────────────────────────────────────────────────────────────

def checks(tree, names, where):
    """[(label, cmd, env)]: the packages' own tests/ (checks of the packages' content run beside, from their caller)"""
    runs = []
    for name in names:
        tests = os.path.join(where[name], "tests")
        for f in sorted(os.listdir(tests)) if os.path.isdir(tests) else []:
            path = os.path.join(tests, f)
            if f.endswith("_test.js"):
                runs.append((name + "/" + f, ["node", path], {}))
            elif f.endswith("_test.py"):
                runs.append((name + "/" + f, ["python3", path], {"PYTHONPATH": os.pathsep.join([".", PACKAGES])}))
    return runs


def beside(pool, tree, names, where):
    def one(run):
        label, cmd, env = run
        try:
            done = subprocess.run(cmd, cwd=tree, capture_output=True, text=True, env=dict(os.environ, **env), timeout=600)
            return label, done.returncode, (done.stdout + done.stderr)[-1200:]
        except Exception as e:                                   # a check that cannot run is a failed check, never a stop
            return label, -1, "%s: %s" % (type(e).__name__, e)
    return [pool.submit(one, run) for run in checks(tree, names, where)]


def report_beside(futures, log):
    results = [f.result() for f in futures]
    failed = [(label, out) for label, code, out in results if code]
    for label, out in failed:
        say("BESIDE FAIL %s\n%s" % (label, out))
    line = {"beside": True, "at": now(), "run": len(results), "failed": [label for label, _ in failed]}
    emit(line, log)
    return line


# ── Shell: the crawl before, the served paths after ────────────────────────────────────────────────────────────────────────

def crawled(report, patch_sha):
    """None when the report is a PASSING click-through crawl of exactly this patch; else why not. The report is the JSON the
    Shell's crawler writes (packages/1_shell/tools/clickthrough.js: report.json, {base, startedAt, finishedAt, pages, clicks,
    failures: [...], skipped}), given as the file or its folder. It passes when it finished, clicked something and lists no
    failure. The patch it crawled is its `patch_sha256`, else the first word of a patch.sha256 file (sha256sum's line) in its
    folder or the folder above, as the crawl runs write it (<run>/crawl-shell-<version>/patch.sha256)."""
    need = "a Shell install needs --crawled <a passing crawl report (report.json) of this patch, sha256 %s>" % patch_sha
    if report and os.path.isdir(report):
        report = os.path.join(report, "report.json")
    if not report or not os.path.isfile(report):
        return need
    try:
        body = json.load(open(report))
        failures, clicks = body["failures"], int(body["clicks"])
        assert isinstance(failures, list) and isinstance(body.get("pages"), list)
    except (ValueError, KeyError, TypeError, AssertionError) as e:
        return "crawl report %s cannot be read as the crawler's report.json (%s): %s" % (report, type(e).__name__, need)
    crawled_sha = body.get("patch_sha256")
    for folder in (os.path.dirname(os.path.abspath(report)), os.path.dirname(os.path.dirname(os.path.abspath(report)))):
        if crawled_sha:
            break
        try:
            crawled_sha = (open(os.path.join(folder, "patch.sha256")).read().split() or [None])[0]
        except OSError:
            pass
    if not crawled_sha:
        return "crawl report %s names no patch (no patch_sha256, no patch.sha256 beside it): %s" % (report, need)
    if crawled_sha != patch_sha:
        return "crawl report %s is of patch %s, not this one %s: crawl this patch" % (report, crawled_sha[:12], patch_sha[:12])
    if failures or not body.get("finishedAt") or clicks < 1:
        return "crawl of this patch did not pass (%d failures, %d clicks, %s): %s" % (
            len(failures), clicks, "finished" if body.get("finishedAt") else "not finished", report)
    return None


def provides_catalog(sources, name):
    """the package provides view.catalog (the Shell, found by its role, never by its name: G1)"""
    from .compiler import Packages
    return "view.catalog" in (Packages(sources).get(name).line.get("provides") or ())


def served_files(root, name):
    """{served path: bytes}: what the release of the view.catalog provider name in this packages folder serves"""
    from .compiler import compile_package, served_files as of_parts
    return of_parts(compile_package(from_disk(root), name))


SERVED_AGAIN = 5           # seconds before differing served paths are read once more (the edge's cache, the serve's own lag)


def check_served(origin, files):
    def one(path):
        got = subprocess.run(["curl", "-s", "--max-time", "20", origin + path], capture_output=True).stdout
        return path, hashlib.sha256(got).hexdigest() == hashlib.sha256(files[path]).hexdigest()
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        results = list(pool.map(one, sorted(files)))
    return {"served": len(results), "differ": [p for p, same in results if not same]}


# ── the log and the drift ledger ───────────────────────────────────────────────────────────────────────────────────────────

def emit(line, log=True):
    try:
        print(json.dumps(line, ensure_ascii=False), flush=True)
    except BrokenPipeError:                             # whoever read this run is gone: what it did is still logged below
        sys.stdout = open(os.devnull, "w")
    if log:
        try:
            os.makedirs(run_dir(), exist_ok=True)
            with open(os.path.join(run_dir(), "hot-installs.jsonl"), "a") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as e:
            say("not logged: %s" % e)


def batch_timing(start, **metrics):
    """Progress independent of the command output: a failed RPC may leave no summary."""
    try:
        os.makedirs(run_dir(), exist_ok=True)
        row = dict(at=now(), pid=os.getpid(), elapsed=round(time.monotonic() - start, 3), **metrics)
        with open(os.path.join(run_dir(), "hot-batch-timing.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def ledger_path():
    return os.path.join(run_dir(), "hot-drift.json")


def read_ledger():
    try:
        return json.load(open(ledger_path()))
    except (OSError, ValueError):
        return {}


class ledger_lock:
    """one writer of the drift ledger at a time (an install and the recheck beside an earlier one): flock on <ledger>.lock"""
    def __enter__(self):
        os.makedirs(run_dir(), exist_ok=True)
        self.f = open(ledger_path() + ".lock", "a+")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def write_ledger(ledger):
    os.makedirs(run_dir(), exist_ok=True)
    tmp = "%s.%d.tmp" % (ledger_path(), os.getpid())
    with open(tmp, "w") as f:
        json.dump(ledger, f, indent=1, sort_keys=True)
    os.replace(tmp, ledger_path())


def off_main(state, folder):
    """True when the package's folder or pkg/ (which compiles it) differ from origin/main in this tree"""
    paths = [os.path.relpath(folder, state["top"]), os.path.relpath(HERE, state["top"])]
    same = git(state["top"], "diff", "--quiet", source.base_ref(state["top"]), "--", *paths, ok=(0,)) is not None
    return not same or any(u.startswith(tuple(p + "/" for p in paths)) for u in state["untracked"])


def note_drift(name, line, state, folder, holder):
    with ledger_lock():
        note_drift_locked(name, line, state, folder, holder)


def note_drift_locked(name, line, state, folder, holder):
    ledger = read_ledger()
    if off_main(state, folder):
        entry = ledger.get(name) or {"since": line["at"]}
        entry.update(owner=holder, last=line["at"], version=line.get("version"), worktree=state["top"], branch=state["branch"],
                     base=state["base"], head=state["head"], patch=line.get("patch"), patch_sha256=line.get("patch_sha256"))
        ledger[name] = entry
    else:
        ledger.pop(name, None)
    write_ledger(ledger)


def pr_of(branch):
    out = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number", "-q", ".[0].number"],
                         capture_output=True, text=True) if branch and branch != "HEAD" else None
    return (out.stdout.strip() or None) if out and out.returncode == 0 else None


def drift(flag_only=False, log=True):
    """every package live from a tree main does not have: age, owner; over 24 h with no PR, a "drift" line. flag_only (after
    every install): the recheck flags alone. Packages live off main with no PR are the rule now, so an install asks GitHub nothing (it asked once per package: ~3 s an install)"""
    ledger, lines = read_ledger(), []
    for name, entry in sorted(ledger.items()):
        if flag_only and not name.startswith(RECHECK):
            continue
        if name.startswith(RECHECK):                    # a whole re-plan beside an install found what the fast path did not
            line = {"drift": name, "at": entry.get("at"), "flag": entry.get("flag"), "packages": entry.get("packages")}
            emit(line, log)
            lines.append(line)
            continue
        age = (time.time() - datetime.datetime.strptime(entry["since"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()) / 3600
        line = {"drift": name, "age_h": round(age, 1), "owner": entry.get("owner"), "version": entry.get("version"),
                "patch": entry.get("patch")}
        if age > DRIFT_HOURS:
            line["pr"] = entry.get("pr") or pr_of(entry.get("branch"))
            if not line["pr"]:
                line["flag"] = "live and off main for %d h with no PR: python3 -m pkg install --replay %s <dir>" % (age, name)
        if not flag_only or line.get("flag"):
            emit(line, log)
            lines.append(line)
    return lines


# ── the recheck beside: the whole plan again after a write, never in front of it ──────────────────────────────────────────
# An install's ok is its read-back (wire.read_back): seconds. Then, in a process of its own that the install does not wait for,
# every package it wrote is planned again whole: a fresh read of every record (no narrow read: a record shared to the installer
# with an old write time, a misfit no narrow read saw), no kept plan. A plan that would write anything is a drift the fast path
# did not see: written to the drift ledger as recheck:<package>, flagged, and printed by every later install (drift()).

RECHECK = "recheck:"


def flagged(names):
    """the packages among names a recheck flagged (still in the ledger)"""
    ledger = read_ledger()
    return [n for n in names if RECHECK + n in ledger]


def spawn_recheck(origin, roots, todo, opts, command=None):
    """start the recheck of these packages in a process of its own (its own session: the install exits without waiting for it);
    returns the job file. command: what to run instead (a test)"""
    folder = os.path.join(run_dir(), "rechecks")
    with private():
        os.makedirs(folder, exist_ok=True)
        job = os.path.join(folder, "%s-%d.json" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), os.getpid()))
        with open(job, "w") as f:
            json.dump({"origin": origin, "roots": list(roots), "todo": list(todo), "accept": list(opts.get("accept", ())),
                       "land": opts.get("land", True), "at": now()}, f)
        log = open(job[:-5] + ".log", "w")
    cmd = command or [sys.executable, "-m", "pkg", "install", "--brain", origin, "--recheck", job] + (
        ["--token-file", os.path.abspath(opts["token_file"])] if opts.get("token_file") else [])
    subprocess.Popen(cmd, cwd=INSTALLER, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    log.close()
    return job


def recheck_entry(B, todo, sources, accept=(), land=True):
    """{package: what a whole plan of it would write now}, each planned against B as it is (after the write); flagged when any
    would write something or is refused"""
    from .__main__ import without_landing
    from .install import plan
    out = {}
    for name in todo:
        try:
            planned = plan(name, sources(name), B, deps=sources, accept_misfits=tuple(accept))
            if not land:
                planned = without_landing(planned)
            ops = planned["ops"]
            out[name] = {"ops": len(ops), "first": [{k: op.get(k) for k in ("op", "key", "id", "node", "src", "dst", "kind") if op.get(k)}
                                                     for op in ops[:5]],
                         "stops": needs_words(planned, B, tuple(accept))}
        except (Refused, wire.Refused) as e:
            out[name] = {"refused": str(e)[:500]}
    return out


def record_recheck(packages, at=None):
    """into the drift ledger: recheck:<package>, flagged, for each package a whole plan would write in; a clean one is taken out"""
    at = at or now()
    with ledger_lock():
        ledger = read_ledger()
        for name, found in packages.items():
            if found.get("ops") or found.get("refused"):
                ledger[RECHECK + name] = {"at": at, "since": at, "packages": {name: found},
                                          "flag": "a whole re-plan after the install would still write %s op(s)%s: the fast path did not "
                                                  "see it; its next install reads every record (no narrow read, no kept plan) until a recheck finds it clean: install %s again" % (
                                                      found.get("ops", 0), " (refused: %s)" % found["refused"][:120] if found.get("refused") else "", name)}
            else:
                ledger.pop(RECHECK + name, None)
        write_ledger(ledger)
    return read_ledger()


def recheck(client, job):
    """the process spawn_recheck starts: the brain read whole again, every package of the job planned whole, the ledger written"""
    with open(job) as f:
        spec = json.load(f)
    B = wire.LiveBrain(client)
    B.narrow = False                                    # install.data_scope: every record of every kind
    B.warm()
    roots = spec["roots"]
    sources = live_sources(from_disk(*roots), folders(*roots), set(spec["todo"]))
    found = recheck_entry(B, spec["todo"], sources, spec.get("accept", ()), spec.get("land", True))
    record_recheck(found)
    print(json.dumps({"recheck": job, "packages": found}, default=str))
    return 0


def replay(name, folder):
    """a worktree at the install's base with its saved patch applied: commit it, push, open the PR"""
    entry = read_ledger().get(name)
    if not entry:
        raise SystemExit("%s is not in the drift ledger %s" % (name, ledger_path()))
    top = (git(OPEN, "rev-parse", "--show-toplevel") or "").strip()
    for args in (["worktree", "add", "-b", "hot/%s-%s" % (name, entry["version"]), folder, entry["base"]],):
        if git(top, *args) is None:
            raise SystemExit("git %s failed" % " ".join(args))
    if subprocess.run(["git", "-C", folder, "apply", "--index", entry["patch"]]).returncode:
        raise SystemExit("the patch %s does not apply at %s" % (entry["patch"], entry["base"][:12]))
    print(json.dumps({"replayed": name, "tree": folder, "base": entry["base"], "patch": entry["patch"],
                      "next": "git -C %s commit -m '<pkg: ...>' && git -C %s push -u origin HEAD && gh pr create" % (folder, folder)}))
    return 0


# ── the one path ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def run(client, roots, names, opts, B=None, pool=None):
    """install the names (and what they need) in order, one at a time under the brain's lock. Returns [done], one per package.
    opts: bump, dry_run, land, accept, crawled, holder, wait, tests, log, keep_going, quiet_same"""
    from .__main__ import install
    from .install import release_state
    origin, holder = client.origin, opts.get("holder") or default_holder(roots)
    if (opts.get("seed") or opts.get("git", True) is False) and not is_stand(origin):   # the stand seed's lifts: stands only
        raise SystemExit("pkg.hot.run: seed / git off is for a stand only; %s is not one: refused, nothing sent" % origin)
    sources, where = from_disk(*roots), folders(*roots)
    results, futures = [], []
    started = time.monotonic()
    with lock_for(origin, holder, opts):
        took = {"lock": round(time.monotonic() - started, 2)}   # waiting for the brain's lock
        if B is None:
            B = wire.LiveBrain(client).warm()
            took["first_read"] = round(time.monotonic() - started - took["lock"], 2)   # the brain, read once for the batch
        if flagged(names):                              # a recheck found what the fast path missed: read whole
            B.narrow = False
        try:
            todo = order(names, B, sources, where)
        except Refused as e:
            emit({"at": now(), "packages": names, "ok": False, "refused": str(e)}, opts.get("log", True))
            return [{"ok": False, "refused": str(e)}]
        sources = live_sources(sources, where, {n for n, _ in todo})
        if opts.get("tests", True) and pool:
            futures = beside(pool, OPEN, [n for n, _ in todo], where)
        for name, why in todo:
            line = {"at": now(), "package": name, "why": why, "holder": holder}
            at = time.monotonic()
            try:
                done = one(client, roots, name, line, opts, B, sources, where, install, release_state)
            except (Refused, wire.Refused) as e:
                done = dict(line, ok=False, refused=str(e))
                B = wire.LiveBrain(client).warm()               # after a refusal nothing kept is trusted: read the brain again
            done["end"] = now()
            seconds = dict(took, **(done.get("seconds") or {}))
            seconds["total"] = round(time.monotonic() - at + sum(took.values()), 2)
            seconds["rest"] = round(seconds["total"] - sum(v for k, v in seconds.items() if k != "total"), 2)   # git, served paths
            took = {}                                         # the lock and first read count once, on the batch's first line
            done["seconds"] = seconds
            say("%s %s: %s" % (name, done.get("version", ""), ", ".join("%s %.1f s" % kv for kv in seconds.items())))
            if not (opts.get("quiet_same") and done.get("state") == "same"):
                emit(done, opts.get("log", True))
            results.append(done)
            if not done.get("ok") and not opts.get("keep_going"):
                break                                         # a later layer plans against what this one did not write
    wrote = [d["package"] for d in results if d.get("write") and not d["write"].get("dry_run") and d.get("package")]
    if wrote and not opts.get("dry_run"):
        started = beside_recheck(client, roots, wrote, opts)
        if started:
            results[-1]["recheck"] = started
    if futures:
        results.append(report_beside(futures, opts.get("log", True)))
    if opts.get("log", True):
        drift(flag_only=True)
    return results


def prepare(name, line, opts, B, sources, where, release_state, additions=None):
    """what comes before a package's plan: the boundary, its owner, its version (--bump), its saved patch, the Shell's crawl.
    Returns (line, noted, tree); line["refused"] when it stops here."""
    from .install import unlanded
    folder, files = where[name], sources(name)
    if opts.get("git", True):
        try:                                            # the boundary (16 Dec): only the packages folder differs from the
            source.packages_only([folder, HERE])        # tree's base; pkg, core, schema, deploy, CI go by PR. No fetch, no main
        except source.NotMain as e:                     # history: HERE too, pkg run from another tree than the packages' is checked
            if not opts.get("dry_run"):
                return dict(line, ok=False, refused=str(e)), {}, {"git": False}
            line["not_hot"] = str(e)
    owner = owners().get(name) if opts.get("log", True) else None
    if owner and owner != line["holder"]:
        return (dict(line, ok=False, refused="%s is owned by %s (hot-owners.txt): only its owner installs it" % (name, owner)),
                {}, {"git": False})
    state, version = release_state(name, files, B, deps=sources)
    line.update(state=state, version=version, installed=installed_version(B, name))
    if state == "changed":
        if not opts.get("bump"):
            return dict(line, ok=False, refused="bump %s to %s (or install with --bump)" % (name, version)), {}, {"git": False}
        bump(folder, version)
        files, line["state"] = sources(name), "bumped"
    elif state == "same" and opts.get("land", True) and unlanded(B, name):
        line["state"] = "unlanded"                      # written by a run that stopped before its landing: this one lands it
    tree = tree_state(folder, fetch=False) if opts.get("git", True) else {"git": False}
    noted = {}
    if tree["git"]:
        patch = patch_of(tree, additions)
        noted = {"head": tree["head"], "base": tree["base"], "dirty": tree["dirty"], "patch_sha256": hashlib.sha256(patch).hexdigest(),
                 "files_sha256": files_sha256(files), "worktree": tree["top"], "holder": line["holder"]}
        if opts.get("log", True) and line["state"] != "same" and not opts.get("dry_run"):
            path = os.path.join(run_dir(), "hot-installs", "%s-%s.patch" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), name))
            with private():                             # 0600: an untracked file under packages/ lands in the patch
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(patch)
            noted["patch"] = path
        line.update(noted)
    elif opts.get("git", True):                         # a released copy: no commit and no patch, the files' own hash
        noted = {"files_sha256": files_sha256(files), "holder": line["holder"]}
        line.update(noted)
    if provides_catalog(sources, name):
        line["provides_catalog"] = True
    if line.get("provides_catalog") and line["state"] not in ("same", "unlanded") and not opts.get("dry_run") and opts.get("crawled"):
        # a package install needs no crawl before it ; a crawl report given with --crawled is still checked
        # against this patch, so a failing or stale one is never passed off as this install's
        why = crawled(opts.get("crawled"), noted.get("patch_sha256"))
        if why:
            return dict(line, ok=False, refused=why), noted, tree
    return line, noted, tree


def finish(client, name, line, opts, tree, folder):
    """what comes after a package's write: the Shell's served paths read back, the drift ledger"""
    if line.get("provides_catalog") and line.get("ok") and line["state"] != "same" and not opts.get("dry_run"):
        files = served_files(PACKAGES, name)
        line["served"] = check_served(client.origin, files)
        if line["served"]["differ"]:                     # an edge cache or the serve lags a write by seconds: look once more
            time.sleep(SERVED_AGAIN)
            again = check_served(client.origin, {p: files[p] for p in line["served"]["differ"]})
            line["served"] = dict(line["served"], differ=again["differ"], looked_twice=True)
        if line["served"]["differ"]:                     # the write and its landing went through and read back: it is live.
            line["warning"] = ("written and landed, but %d served path(s) differ from this release after %d s: %s" % (
                len(line["served"]["differ"]), SERVED_AGAIN, ", ".join(line["served"]["differ"][:5])))
            say("warning: %s %s %s" % (name, line.get("version", ""), line["warning"]))
    if tree["git"] and line.get("ok") and line["state"] != "same" and not opts.get("dry_run") and opts.get("log", True):
        note_drift(name, line, tree, folder, line["holder"])
    return line


def one(client, roots, name, line, opts, B, sources, where, install, release_state):
    line, noted, tree = prepare(name, line, opts, B, sources, where, release_state)
    if line.get("refused"):
        return line
    accept, accepted = tuple(opts.get("accept", ())), set(opts.get("accept_stops", ()))
    fact = {k: v for k, v in noted.items() if k != "worktree"}
    empty = bool(opts.get("seed"))                       # the stand seed only (everything()): see needs_words
    check = lambda planned, B: accept_words(needs_words(planned, B, accept, empty_sweeps=empty), accepted, line, fact,
                                            words_from(opts), binding(planned))
    try:
        done = install(client, roots, name, opts.get("dry_run", False), accept, opts.get("out"), land=opts.get("land", True),
                       brain=B, check=check, noted=fact)
    except Refused as e:                                # the stop names the hash the operator accepts
        if line.get("stops_sha256") and "needs the operator's words" in str(e):
            raise Refused("%s (stops_sha256 %s)" % (e, line["stops_sha256"])) from e
        raise
    line.update({k: done.get(k) for k in ("version", "digest", "write", "landing_waits", "ok", "landed", "whole", "refused", "unfinished", "no_owner",
                                       "absent", "seconds") if k in done})
    line["plan"] = listed(done.get("plan", {}))
    if done.get("fact"):
        line["fact"] = {"commit": done["fact"].get("commit"), "prs": done["fact"].get("prs")}
    return finish(client, name, line, opts, tree, where[name])


# ── --all: every package in ONE batch ──────────────────────────────────────────────────────────────────────────────────────

PLANNED = "planned"                                     # the rev of a record a combined plan made or edited: not written yet
BODY_MAX = 8 << 20                                      # the core's request body cap (core/api/server.py BODY_MAX)


def planned_apply(B, ops):
    """B as it will be once ops are written: the next package's plan reads what this one's makes, before anything is written.
    Nothing is read back: a record made here has rev PLANNED, so an edit of it by a later package is caught (combined())."""
    for op in ops:
        kind = op.get("op")
        if kind == "node":
            body = op["body"]
            record_id = wire.space_key_id(op["space"], op["key"]) if op.get("space") else B.sid(op["key"])
            B.records[record_id] = {"id": record_id, "rev": PLANNED, "body": body, "grants": [], "links": [], "facts": [], "by": B.caller}
            if not op.get("space"):
                B.keys[op["key"]] = {"id": record_id, "rev": PLANNED, "body": body}
            if hasattr(B, "filed"):                     # nothing is filed in it yet; the brain, asked, has no such record (404)
                B.filed.setdefault(record_id, [])
            parsed = json.loads(body) if isinstance(body, str) else body
            if parsed.get("kind") in B.kinds:
                B.kinds[parsed["kind"]] = [r for r in B.kinds[parsed["kind"]] if r["id"] != record_id] + [B.records[record_id]]
        elif kind == "edit":
            record = B.get(op["id"])
            if record is None:
                continue
            body = record["body"]
            parsed = json.loads(body) if isinstance(body, str) else dict(body)
            if "body" in op:
                parsed = json.loads(op["body"]) if isinstance(op["body"], str) else dict(op["body"])
            parsed.update(op.get("set", {}))
            for field in op.get("unset", []):
                parsed.pop(field, None)
            record["body"] = json.dumps(parsed, ensure_ascii=False) if isinstance(body, str) else parsed
            record["rev"] = PLANNED
            for key, held in list(B.keys.items()):
                if held is not None and held["id"] == op["id"]:
                    B.keys[key] = {"id": op["id"], "rev": PLANNED, "body": record["body"]}
        elif kind in ("link", "unlink"):
            src, dst, link = op["src"], op["dst"], op["kind"]
            if link == "in" and dst in getattr(B, "filed", {}):
                held = B.filed[dst]
                B.filed[dst] = held + [src] if kind == "link" else [i for i in held if i != src]
            for record_id, side in ((src, {"id": dst, "kind": link, "dir": "out"}), (dst, {"id": src, "kind": link, "dir": "in"})):
                record = B.records.get(record_id)
                if record is None:
                    continue
                record["links"] = [l for l in record.get("links", []) if l != side] + ([side] if kind == "link" else [])
            record = B.records.get(dst)
            if record is not None and link in ("see", "change"):
                grants = [g for g in record.get("grants", []) if not ((g.get("holder") or g.get("src")) == src and g.get("kind") == link)]
                record["grants"] = grants + ([{"holder": src, "kind": link}] if kind == "link" else [])
        elif kind == "fact":
            record = B.get(op["node"])
            if record is not None:
                record["facts"] = [{"body": op["body"], "by": B.caller, "source": op.get("source")}] + record.get("facts", [])
        elif kind in ("end", "unend"):
            record = B.get(op["id"])
            if record is not None:
                if kind == "end":
                    record["ended"] = op.get("reason") or True
                else:
                    record.pop("ended", None)
    return B


def settle(lines, words, facts, stops, summary_line, accepted, words_at, holder):
    """the operator's words over the whole batch (one list, one hash) against the hashes accepted, then every stop of the batch into
    its summary and lines. True when anything stops: nothing may be written."""
    if words:
        said = [w for _, _, w in words]
        summary_line.update(needs_words=sorted(said), stops_sha256=stops_sha256(said))
        summary_line["stops_accepted"] = summary_line["stops_sha256"]   # noted, not a stop (see accept_words)
        for body, own, bind in facts:                   # into each package_installed fact: the batch's hash, its own stops
            body["stops_accepted"] = {"sha256": summary_line["stops_sha256"], "binds": bind, "stops": sorted(own),
                                      "batch_stops": sorted(said), "words": words_at, "run_by": holder}
    if stops:
        not_written(lines, summary_line, stops)
    return bool(stops)


def not_written(lines, summary_line, stops, why="not written: another package in this batch stopped"):
    for line in lines:
        line.setdefault("ok", False if line.get("refused") else None)
        line.setdefault("refused", why)
    summary_line.update(ok=False, batches=0, refused="nothing written: %d stop(s)" % len(stops), stops=stops)
    return lines, summary_line


# ── one run: the plan judged by whoever started it, then written (--judge) ─────────────────────────────────────────────────

JUDGE = "v1"            # the caller looks for this line in the installer it is about to run: without it, it runs twice as before
JUDGE_WAIT = 60         # seconds a plan waits for its answer, the lock held


def plan_sha256(rest, landing):
    """the sha256 of every op a plan would write, in order, the landings' own batch included. One thing is left out: the note of the
    stops accepted, which settle() adds to an install fact after the plan was judged"""
    def bare(op):
        body = op.get("body")
        if op.get("op") == "fact" and isinstance(body, dict) and "stops_accepted" in body:
            return dict(op, body={k: v for k, v in body.items() if k != "stops_accepted"})
        return op
    return hashlib.sha256(json.dumps([[bare(op) for op in rest], landing], sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


class Judge:
    """prints a plan and waits for one line of answer. FAIL CLOSED: only {"write": <this plan's sha256>} is a yes. No reader, the end
    of input (the judge died), a line cut short, anything that does not parse, another hash or JUDGE_WAIT s of silence is a no."""

    def __init__(self, fd=0, wait=None):
        self.wait, self.fd = JUDGE_WAIT if wait is None else wait, os.dup(fd)      # kept from every child of this run (git, curl,
        with open(os.devnull) as empty:                                             # node): none can eat the answer or hold it open
            os.dup2(empty.fileno(), fd)

    def line(self):
        """(one whole line of input, None) or (None, why there is none)"""
        held, end = b"", time.monotonic() + self.wait
        while b"\n" not in held:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                return None, "no answer to the plan in %d s" % self.wait
            more = os.read(self.fd, 65536)
            if not more:
                return None, "whoever judges the plan went away without an answer"
            held += more
            if len(held) > 1 << 20:
                return None, "the answer to the plan is no answer"
        return held.split(b"\n", 1)[0], None

    def __call__(self, sha, lines, summary_line):
        """{"no": why, or None for a yes, "accept_stops": H, "words": W}"""
        asked = time.monotonic()
        try:
            print(json.dumps({"judge": JUDGE, "plan_sha256": sha, "lines": lines, "summary": summary_line}, ensure_ascii=False), flush=True)
        except BrokenPipeError:
            sys.stdout = open(os.devnull, "w")
            return {"no": "whoever judges the plan is gone"}
        text, why = self.line()
        self.waited = round(time.monotonic() - asked, 1)
        if why:
            return {"no": why}
        try:
            said = json.loads(text)
        except ValueError:
            said = None
        if not isinstance(said, dict) or any(not isinstance(said.get(k) or "", str) for k in ("write", "accept_stops", "words", "why")):
            return {"no": "the answer to the plan is no answer"}
        if not said.get("write"):
            return {"no": "the judge said no: %s" % (said.get("why") or "no reason given")[:500]}
        if said["write"] != sha:
            return {"no": "the yes is to another plan (%s), this one is %s" % (said["write"][:64], sha)}
        return {"no": None, "accept_stops": said.get("accept_stops"), "words": said.get("words")}


# ── server-side install: a package's own records through the core's apply ─────────────────────────────────────────────────

def superseded(key, sent):
    """a declaration this package made for an older version (declaration:<dir>/<version>/<name>) while this install sends the
    package's declarations of another version: the new Setup's replace it when it lands"""
    if not key or not key.startswith("declaration:") or key.count("/") < 2:
        return False
    package, version = key.split("/")[:2]
    return any(k.startswith(package + "/") and k.split("/")[1] != version for k in sent if k.startswith("declaration:"))


APPLY_STOPS = ("misfits", "removed_fields", "retired_touched", "lists_unreadable", "unowned_after", "frozen")
APPLY_FACTS = set(APPLY_STOPS) | {"declarations", "held_ids", "writers", "access", "ops", "adopted"}   # the core's facts (core_apply_diff, apply.py)
APPLY_FACTS_105 = APPLY_FACTS - {"adopted"}             # a core before step 106 answers no adopted: read alike until it rolls
APPLY_ACCESS = {"grants", "members", "filings", "outside", "unknown", "setup_changed_by"}


def type_keeps_fields(B, key, new):
    """None when a Kind or Type the release ships provably keeps every field path of the record at its key (read by key; none
    there: a create, which removes nothing); else why it goes the dry-run way, where the words judge "removes … fields" on the
    diff: a failed read or a field path gone (on the one-call apply)"""
    try:
        record = B.read(key) if isinstance(key, str) and key else None
        if record is None and not (isinstance(key, str) and key):
            return "a %s with no key" % new.get("kind")
        old = body_of(record["body"]) if record else None
        gone = sorted(field_paths(old.get("fields")) - field_paths(new.get("fields"))) if old else []
    except Exception as e:                              # any read or parse that fails: the dry-run way, as before
        return "its record was not read (%s)" % type(e).__name__
    return "removes %s fields %s" % (new.get("name"), ", ".join(gone)) if gone else None


def release_keeps_kinds(B, new):
    """None when a new PackageRelease provably keeps every Kind of the release installed:<package> names (both read by key);
    else why it goes the dry-run way, where the words judge "removes Kind(s)" on the diff: a failed read, a first install,
    a release body that does not parse, or a Kind gone (on the one-call apply)"""
    try:
        installed = B.read("installed:" + str(new["package"]).lower())
        if not installed:
            return "a first install"
        before = B.read("release:" + json.loads(installed["body"])["release"])
        old = set(json.loads(before["body"]).get("types") or [])
        now = set(new.get("types") or [])
    except Exception as e:                              # any read or parse that fails: the dry-run way, as before
        return "the installed release was not read (%s)" % type(e).__name__
    gone = sorted(old - now)
    return "removes %s %s" % ("Kinds" if len(gone) > 1 else "Kind", ", ".join(gone)) if gone else None


def new_setup_grants(B, setup):
    """why one call would stop, said before it is sent: a Setup is per version (setup:<dir>/<version>), so a new version's is not
    there yet, and the grants and filings its seed names (and its declarations', each at a key of this version) are new to the
    core's apply, which answers access.grants, access.filings and op:grant: keys the install wrapper's --apply-only never allows, so the call
    stops, writes nothing, and the caller plans the whole install again the dry-run way (every bump on 17 Dec, 12-16 s lost each).
    None when the Setup is there already (the same version again) or names no grant or filing. A read that fails: the dry-run
    way, as before. Only ever sends an install the stricter way"""
    if not isinstance(setup, dict) or not (setup.get("grants") or setup.get("links")):
        return None
    try:
        there = B.read(setup["key"]) if isinstance(setup.get("key"), str) and setup["key"] else None
    except Exception as e:                              # any read that fails: the dry-run way
        return "its Setup was not read (%s)" % type(e).__name__
    return None if there else "a new Setup %s: its grants and filings are new to the core's apply, which one call does not write" % (
        setup.get("key"),)


def applied(client, B, name, sources, accept, line, once=False):
    """the plan of one package whose own records the core's apply writes (core/api/apply.py): planned with apply (nothing of its
    records is read here), then apply's dry run, which diffs them in the core and answers {plan_sha256, base, ops, facts}. ->
    the plan, with apply (the input), apply_sha (the hash expect sends back), shown (the diff as pkg's ops, read by the words and
    the summary only, never sent), apply_facts; or None when this package goes the old way (line["apply"] says why): it retires
    records itself, or the core refuses (a first install, before a Setup that lists owns has landed: apply_conflict)"""
    from .install import plan
    first = plan(name, sources(name), B, deps=sources, accept_misfits=accept, apply=True)
    if first.get("apply") is None:
        line["apply"] = "not: " + first.get("apply_not", "no input")
        return None
    if once:                                            # what the plan's words judge from the diff's ops, which one call has none of
        bodies = [(d.get("key"), body_of(d.get("body"))) for d in [first["apply"]["setup"]] + list(first["apply"]["desired"])]
        why = new_setup_grants(B, first["apply"]["setup"]) or next(("%s: %s" % (k, kept) for k, b in bodies if isinstance(b, dict) and b.get("kind") in ("Kind", "Type")
                    for kept in [type_keeps_fields(B, k, b)] if kept), None) or \
            next(("%s: %s" % (k, kept) for k, b in bodies if isinstance(b, dict) and b.get("kind") == "PackageRelease"
                  for kept in [release_keeps_kinds(B, b)] if kept), None) or \
            next(("%s sweeps existing records" % k for k, b in bodies if isinstance(b, dict) and sweeps(b)), None) or \
            next(("a write rule it declares (%s)" % w for w in widens({"report": first["report"], "ops": [
                {"op": "node", "key": k, "body": b} for k, b in bodies if isinstance(b, dict)]}, B)), None)
        if why:
            line["path"] = "dry run: " + why
            once = None
    if once:                                            # no dry run: the core writes it in one call at write time, only when every
        sha = digest_of(first["apply"])                 # key its answer carries is in once (--apply-only, the install wrapper's list as sent); the
        only = hashlib.sha256(once.encode()).hexdigest()   # judge binds this input and that list, not a diff (the caller binds both too)
        line["apply"] = {"once": True, "input_sha256": sha, "only_sha256": only}
        line["path"] = "apply"
        return dict(first, shown=[], apply_sha="once:" + digest_of({"input": sha, "only": only}), apply_once=True)
    try:
        dry = call_apply(client, dict(first["apply"], dry_run=True))
    except Exception as e:                              # nothing is written by a dry run: any refusal, the old way, said
        line["apply"] = "not: %s" % str(e)[:300]
        say("%s: apply refused, planned the old way: %s" % (name, str(e)[:200]))
        return None
    if not isinstance(dry, dict) or "plan_sha256" not in dry:   # a core with no apply door answers nothing usable: the old way
        line["apply"] = "not: no apply door"
        return None
    rep, shown, changed = first["report"], [], set()
    sent = {d["key"] for d in first["apply"]["desired"]}
    for op in dry.get("ops") or []:
        item = next((d for d in [first["apply"]["setup"]] + first["apply"]["desired"] if d["key"] == op.get("key")
                     and d.get("space") == op.get("space")), None)
        if op["op"] == "create":
            shown.append({"op": "node", "key": op["key"], "id": op["id"], "body": item["body"]})
            rep["created"].append(op["key"])
        elif op["op"] == "edit":
            shown.append({"op": "edit", "key": op["key"], "id": op["id"], "rev": op["rev"], "body": item["body"]})
            rep["changed"].append(op["key"])
        elif op["op"] == "retire" and superseded(op.get("key"), sent):
            rep.setdefault("superseded_declarations", []).append(op["key"])
        elif op["op"] == "retire":
            shown.append({"op": "end", "id": op["id"]})
            rep.setdefault("retired_by_apply", []).append(op.get("key") or op["id"])
        elif op["op"] == "land":                        # a landing alone is a change: written, and said landed
            shown.append({"op": "land", "setup": op.get("setup")})
        elif op["op"] in ("link", "grant", "unend"):
            shown.append(dict(op, op="link" if op["op"] != "unend" else "unend"))
            if op["op"] == "unend":
                rep.setdefault("unended", []).append(op.get("key"))
        if op.get("key"):
            changed.add(op["key"])
    edits = [op for op in dry.get("ops") or [] if op["op"] == "edit"]
    for op in edits:                                    # a once-seeded record a person edited since the plan read it: plan again
        rev = (rep.get("once_revs") or {}).get(op.get("key"))
        if rev is not None and op.get("rev") != rev:
            raise Refused("%s: %s changed since it was read (rev %s, now %s): install again" % (name, op["key"], rev, op.get("rev")))
    from .install import as_dict
    was = {r["id"]: as_dict(r.get("body")).get("kind") for r in B.thin_many([op["id"] for op in edits]) if r}
    for op in edits:                                    # an edit that changes a record's kind: words, as the old path's kind_changed
        if was.get(op["id"]) not in (None, op.get("kind")):
            rep.setdefault("kind_changed", []).append({"key": op.get("key"), "from": was[op["id"]], "to": op.get("kind")})
    rep["unchanged"] += [d["key"] for d in [first["apply"]["setup"]] + first["apply"]["desired"] if d["key"] not in changed]
    line["apply"] = {"plan_sha256": dry["plan_sha256"], "ops": len(shown), "base": dry.get("base")}
    if not shown:                                       # the core holds every record as sent: apply writes nothing
        return dict(first, shown=[], apply_facts=dry.get("facts"))
    judged = None
    facts = dry.get("facts")
    if isinstance(facts, dict) and identity_access.IDENTITY_UNKNOWN in ((facts.get("access") or {}).get("unknown") or []):
        judged = identity_access.judge(first, shown, facts, B, dry.get("retire") or [])   # the one unknown the package itself can judge
        line["automation_access"] = judged              # every automation added or changed with its step actions, names only
    return dict(first, shown=shown, apply_sha=dry["plan_sha256"], apply_facts=facts, identity_judged=judged)


def apply_words(facts, identity_judged=None):
    """[why]: what apply's dry run says touches people's data or access, which the plan's own words cannot see (it read none of
    the package's records): a misfit, a removed field records still fill, a retired record others touched, an access the core
    cannot tell. The rest (grants and filings the package names, ops per kind) is the package's own and stays in its line"""
    if not isinstance(facts, dict) or set(facts) not in (APPLY_FACTS, APPLY_FACTS_105) or not isinstance(facts.get("access"), dict) \
            or set(facts["access"]) != APPLY_ACCESS:    # fail closed: facts this reads not as it knows them stop
        return ["apply: facts not as known: %s" % json.dumps(sorted(facts) if isinstance(facts, dict) else str(type(facts)))[:200]]
    why = []
    for key in APPLY_STOPS:
        value = facts.get(key)
        if value:
            why.append("apply: %s %s" % (key, json.dumps(value, sort_keys=True, default=str)[:160]))
    adopted = facts.get("adopted") or []
    if adopted:                                         # step 106: records written before apply, taken into this manager's Setup
        why.append("apply: adopted into its Setup (a filing; access reviewed after): %s" % ", ".join(   # by this apply, noted and
            json.dumps(a, sort_keys=True, default=str) for a in adopted))                                 # logged in full
    unknown = identity_access.unknown_left(facts["access"].get("unknown") or [], identity_judged)
    if unknown:
        why.append("apply: access it cannot tell: %s" % ", ".join(map(str, unknown))[:200])
    changers = facts["access"].get("setup_changed_by") or []
    if changers:
        why.append("apply: someone besides the operator holds change on the Setup: %s" % json.dumps(changers, default=str)[:160])
    return why


def digest_of(x):
    """the sha256 of x as canonical JSON (apply's input, which a one-call apply's judge binds)"""
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def applied_ops(applies):
    """the applies a run judges, as entries of the hash it binds (plan_sha256): each package's diff by the hash its dry run answered"""
    return [{"op": "apply", "package": name, "plan_sha256": sha} for name, _, sha in applies]


def combined(client, roots, todo, opts, B, sources, where, kept=None, reuse=None):
    """--all: every package planned in order, each against the brain as the ones before it will leave it (planned_apply), the
    real-data stop run over every plan, then ONE batch of every package's ops in that order (a package's Kinds and Types before
    the records that use them, the Installed record and its fact after its parts). Any refusal or stop: nothing is written,
    and each is named by package. Multi-package plans include ordered landings in the transaction.
    Single-package installs keep their separate landing recovery path. Then every package is planned again: the second plan writes nothing."""
    from .__main__ import install_fact, summary, tail_of, without_landing
    from .install import LANDING, RETIRED, key_givers, plan, release_state, retired_read_back, waits_for
    from .refs import said
    accept, dry_run, land = tuple(opts.get("accept", ())), opts.get("dry_run", False), opts.get("land", True)
    accepted = set(opts.get("accept_stops", ()))
    phases, mark = opts.get("phases", {}), {"at": time.time()}

    def took(name):                                     # the seconds since the last phase ended, under this phase's name
        now_ = time.time()
        phases[name] = round(phases.get(name, 0) + now_ - mark["at"], 2)
        mark["at"] = now_
    lines, stops, rest, landing, landing_of, planned, words, facts = [], [], [], [], [], [], [], []
    fresh, refusals, bodies, written_of, refs_of, parts = {}, [], {}, {}, {}, []
    applies = []                                        # (package, apply's input, the plan_sha256 its dry run answered), in order
    atomic = len(todo) > 1
    additions = {} if atomic else None
    measure = atomic and opts.get("log", True)
    clock = time.monotonic()
    if measure:
        batch_timing(clock, packages=len(todo), dry_run=dry_run, startup=opts.get("startup_s"), read=phases.get("read"),
                     whole=getattr(B, "narrow", True) is False)
    use_apply = not atomic and opts.get("apply", os.environ.get("PKG_APPLY", "1") != "0") and not dry_run
    once = (opts.get("apply_only") or None) if not accept and not opts.get("accept_stops") and not opts.get("crawled") else None
    revs_of = {}                                        # a one-call apply's {key: rev} of once-seeded records, as the plan read them
    for name, why in todo:
        line = {"at": now(), "package": name, "why": why, "holder": opts["holder"]}
        try:
            before = time.monotonic()
            line, noted, tree = prepare(name, line, opts, B, sources, where, release_state, additions)
            prepared = round(time.monotonic() - before, 3)
            if line.get("refused"):
                stops.append("%s: %s" % (name, line["refused"]))
                lines.append(line)
                continue
            if line.get("state") == "same" and land and getattr(B, "narrow", True) is not False and name.lower() not in {
                    n.strip().lower() for n in os.environ.get("PKG_UNPUBLISH_ALL", "").split(",") if n.strip()}:
                # the installed release, landed (prepare says "unlanded" otherwise), and no recheck flagged it (a flag sets
                # narrow False: a whole plan): nothing of it changed, so nothing is planned now. The recheck beside still plans
                # it whole after this run; what it finds (records written since that misfit or are substrate) it flags, and the
                # next install, flagged, plans it whole and moves them (16 Dec: People "same" planned 101 of 111 s)
                line.update(ok=True, planned="not: the installed release, landed")
                lines.append(line)
                continue
            if kept and name in kept["plans"]:          # the dry run's plan: every read it was made from answered the same
                first = copy.deepcopy(kept["plans"][name])
                line["planned"] = "kept"
            else:
                at, calls = time.time(), {t: list(v) for t, v in wire.CALLS.items()}
                wire.slow_reset()
                wire.by_reset(measure)
                sql_before = wire.stmts_now()
                first = applied(client, B, name, sources, accept, line, once=once) if use_apply else None
                if first is None:
                    first = plan(name, sources(name), B, deps=sources, accept_misfits=accept)
                line["planned"] = "now"
                line["plan_s"] = round(time.time() - at, 2)
                was = lambda t: calls.get(t, [0, 0.0, 0.0, 0])
                spent = {t: [v[0] - was(t)[0], round(v[1] - was(t)[1], 2), round(v[2] - was(t)[2], 2), v[3] - was(t)[3]]
                         for t, v in wire.CALLS.items()}
                line["plan_calls"] = dict(sorted(((t, v) for t, v in spent.items() if v[0]), key=lambda x: -x[1][1])[:12])   # [calls, s, core s, bytes]
                line["plan_sql"] = wire.stmts_since(sql_before)   # the core's statements in this plan, by name: [count, ms]
                line["plan_slowest"] = wire.slow_now()          # [s, core s, tool, what it asked without values]: where plan's seconds sit
                line["plan_by"] = wire.by_now()                 # {"tool pkg-function<wire-function": [calls, s]}: who asked
            if dry_run and reuse and reuse.get("key") and not kept:
                fresh[name] = copy.deepcopy(first)
        except (Refused, wire.Refused) as e:
            line = dict(line, ok=False, refused=str(e))
            stops.append("%s: %s" % (name, e))
            refusals.append(name)
            lines.append(line)
            continue
        finally:
            reads = wire.finish_reads()
        if first.get("scope"):
            line["read"] = {k: v for k, v in first["scope"].items() if k in ("read", "why") and v}
        if not land:
            first = without_landing(first)
        report = first["report"]
        line.update(version=report["version"], digest=report["digest"], plan=listed(summary(report)))
        if report.get("landing_waits"):
            line["landing_waits"] = report["landing_waits"]
        line.update({k: first[k] for k in ("unfinished", "no_owner", "absent") if first.get(k)})   # not landed; declared by nobody; not here
        refs_of[name] = first.get("refs") or {}
        why = waits_for(first, {n for n, _ in todo})    # one that this same run lands does not hold it up
        if why:
            line.update(ok=False, refused=why)
            stops.append("%s: %s" % (name, why))
            refusals.append(name)
            lines.append(line)
            continue
        if first["ops"] or first.get("apply_sha"):
            acceptable, never = split_words(needs_words(dict(first, ops=first.get("shown", []) + first["ops"]), B, accept)
                                            + (apply_words(first.get("apply_facts"), first.get("identity_judged")) if "apply_facts" in first else []))
            if acceptable:                              # the package's own words and hash; the batch's are the summary's
                bind = binding(first)
                line.update(stops=acceptable, stops_binds=bind, stops_sha256=stops_sha256([bind] + acceptable))
                words += [(report["package"], line, "%s: %s" % (name, w)) for w in [bind] + acceptable]
            if never:                                   # --accept-misfits: --accept-stops never covers it
                line.update(ok=False, refused=words_refused(report["package"], report["version"], never + acceptable, line))
                stops += ["%s: %s" % (name, w) for w in never]
            lands = [op for op in first["ops"] if op.get("op") == "link" and op.get("kind") == LANDING]
            ops = [op for op in first["ops"] if op not in lands]
            fact = install_fact(client, B, roots, name, report, {k: v for k, v in noted.items() if k != "worktree"},
                                first.get("scope")) if ops or first.get("apply_sha") else None
            if fact and fact.get("op"):
                if acceptable:
                    facts.append((fact["op"]["body"], acceptable, line["stops_binds"]))
                ops.append(fact.pop("op"))
                line["fact"] = {"commit": fact.get("commit"), "prs": fact.get("prs")}
            edits = [op for op in ops if op.get("op") == "edit" and op.get("rev") == PLANNED]
            if edits:                                   # an edit of a record an earlier package makes or edits in this batch
                stops.append("%s: edits %s, which an earlier package in this batch writes: install them apart" % (
                    name, ", ".join(op["id"] for op in edits[:3])))
            line["ops"] = len(ops)
            if first.get("apply_sha"):
                applies.append((name, first["apply"], first["apply_sha"]))
                line["applied_ops"] = len(first.get("shown", []))
                if first.get("apply_once"):
                    revs_of[name] = {k: v for k, v in (report.get("once_revs") or {}).items() if isinstance(v, int)}
            rest += ops
            if ops:
                parts.append((name, ops, tail_of(ops, B, name, report["package"], report["version"])))
            landing += lands
            landing_of += [name] * len(lands)
            bodies[name] = wire.expected_bodies(ops + lands, lambda i: (B.get(i) or {}).get("body"), B.caller)
            written_of[name] = ops + lands
            planned_apply(B, ops + lands)
        lines.append(line)
        planned.append((name, line, first, tree))
        if measure:
            batch_timing(clock, package=name, state=line.get("state"), prepare=prepared, plan=line.get("plan_s"),
                         total=round(time.monotonic() - before, 3), calls=line.get("plan_calls"), sql=line.get("plan_sql"),
                         reads=reads, by=line.get("plan_by"),
                         op_bytes=len(json.dumps(written_of.get(name, []), ensure_ascii=False, separators=(",", ":")).encode()))
    for name, line, _, _ in planned:                    # what another package of this run brings is not absent
        brought = {tuple(x) for n, r in refs_of.items() if n != name for x in r.get("declares", ())}
        line["absent"] = sorted(why if of == name or of not in refs_of else "%s: %s, which this run installs, does not make it" % (said(sort, what), of)
                                for sort, what, of, why in refs_of[name].get("absent", ()) if (sort, what) not in brought)
        if not line["absent"]:
            del line["absent"]
    # only this run's packages: what a package needs of another is in its own uses or refs, never only through a third one that is
    # landed already, and a folder that is not in this run may be half-written
    uses_of = {n: {used.lower() for used in load(n, sources(n)).line.get("uses") or {}} for n in (refs_of if len(landing) > 1 else ())}
    needs = needs_in(refs_of)
    lands = [n for n in refs_of if n in landing_of]
    first_in = landing_order(lands, uses_of, needs, key_givers(B, lands, {op["dst"] for op in landing}) if len(lands) > 1 else None)
    landing = [op for _, op in sorted(zip(landing_of, landing), key=lambda x: first_in.index(x[0]))]
    landing_of = sorted(landing_of, key=first_in.index)
    summary_line = {"all": True, "at": now(), "packages": len(todo), "writing": sum(1 for l in lines if l.get("ops")),
                    "ops": len(rest), "landings": len(landing), "dry_run": dry_run}
    absent = ["%s: %s" % (line["package"], why) for line in lines for why in line.get("absent", ())]
    if absent:
        summary_line["absent"] = absent
    if reuse is not None:
        summary_line["plan_kept"] = {k: v for k, v in reuse.items() if k != "key"}
        if reuse.get("key") and dry_run and not refusals and not kept:   # keep this run's plans for the next run of it
            from . import plancache
            try:
                plancache.save(reuse["key"], [list(t) for t in todo], fresh, B.log)
            except OSError as e:
                summary_line["plan_kept"]["not_saved"] = str(e)
        elif reuse.get("key") and not dry_run:
            from . import plancache
            plancache.drop(reuse["key"])                # written: what it was planned from is gone
    took("plan")                                        # every package's plan, its words and its install fact (plan_s: plan() alone)
    judge = opts.get("judge")
    if judge:                                           # one run: whoever started it judges this plan before a byte of it is written
        sha = plan_sha256(rest + applied_ops(applies) if applies else rest, landing)
        shown = copy.deepcopy({"lines": lines, "words": words, "facts": facts, "stops": stops, "summary": summary_line})
        if not settle(shown["lines"], shown["words"], shown["facts"], shown["stops"], shown["summary"], accepted, words_from(opts),
                      opts["holder"]):                  # as a dry run says it: it would write, and nothing stopped or refused it
            for line in shown["lines"] + [shown["summary"]]:
                line["ok"] = True
        answer = judge(sha, shown["lines"], shown["summary"])
        no = answer["no"]
        summary_line["judged"] = {"plan_sha256": sha, "answer": no or "yes", "waited_s": getattr(judge, "waited", None)}
        if no:
            return not_written(lines, summary_line, stops + ["not written: " + no], "not written: " + no)
        if answer.get("accept_stops"):                  # the stops accepted for exactly this plan: checked below as --accept-stops is
            accepted = set(accepted) | {answer["accept_stops"]}
            opts = dict(opts, words=answer.get("words") or opts.get("words"))
    took("judge")
    if settle(lines, words, facts, stops, summary_line, accepted, words_from(opts), opts["holder"]):
        return lines, summary_line
    if judge and plan_sha256(rest + applied_ops(applies) if applies else rest, landing) != sha:     # what is sent is what was judged, op for op
        why = "not written: the plan changed after it was judged (%s)" % sha
        return not_written(lines, summary_line, [why], why)
    # The per-package apply, deferred visibility changes and split retry would
    # each commit independently. Keep the judged order and fail as a unit.
    if atomic:
        if applies:
            raise wire.Refused("cannot mix independent apply calls into an atomic package batch")
        rest = rest + landing
    later = [] if atomic else [op for op in rest if wire.unpublish(op)]     # judged with the rest (in the hash above); written after the lock
    if later:                                           # is let go, one a batch (wire.write_after), by run_all
        rest = [op for op in rest if not wire.unpublish(op)]
        parts = [(n, *wire.deferred(ops, tail)[:2]) for n, ops, tail in parts]
        written_of = {n: [op for op in ops if not wire.unpublish(op)] for n, ops in written_of.items()}
        summary_line["unpublish_after"] = len(later)
        if not dry_run:
            summary_line["_after"] = later
    batches, unwritten = [], {}
    for i, (name, args, want) in enumerate(applies):    # each package's own records: the core's apply, the diff judged, in order
        try:
            if want.startswith("once:"):                # one call: written only when every key is in --apply-only; else nothing
                got = call_apply(client, dict(args, commit_if_only=opts["apply_only"].split(","), revs=revs_of.get(name) or {},
                                              request_id="once-" + want[5:]))
                if got.get("committed") is not True:
                    summary_line.setdefault("apply_stopped", {})[name] = got.get("stopped") or ["no commit said"]
                    unwritten = dict({name: "apply stopped on %s: nothing of it written; it goes the dry-run way" % (
                        ", ".join(map(str, got.get("stopped") or ["no commit said"])))},
                        **{n: "not sent: %s stopped before it" % name for n, _, _ in applies[i + 1:]})
                    break
                batches.append({"apply": name, "once": True, "plan_sha256": got.get("plan_sha256"), "written": got.get("written"),
                                "ops": len(got.get("ops") or [])})
                continue
            got = call_apply(client, dict(args, expect=want, request_id="sha256-" + want))
            batches.append({"apply": name, "plan_sha256": want, "written": got.get("written")})
        except (wire.Refused, OSError, wire.Deadline) as e:
            why = "%s: %s" % (type(e).__name__, str(e)[:300])
            unwritten = dict({name: "its apply failed, nothing of it written (%s)" % why},
                             **{n: "not sent: %s failed before it" % name for n, _, _ in applies[i + 1:]})
            break
    if unwritten:                                       # what an earlier package's apply wrote stays; nothing after it is sent
        rest = [op for n, ops, _ in parts if n not in unwritten for op in ops]
        parts = [p for p in parts if p[0] not in unwritten]
    took("apply")
    if measure:
        batch_sql, batch_parts = wire.stmts_now(), wire.timed_now()
        batch_timing(clock, before_batch=True, ops=len(rest), phases=phases)
    if rest:
        sent = 0 if atomic else len(json.dumps([{"op": "install"}] + rest, ensure_ascii=False, separators=(",", ":")).encode())
        try:
            if sent > BODY_MAX:                         # over the body cap: it can only go package by package
                raise wire.Refused("503 bound: one batch of %d ops is %d bytes, over the core's %d-byte body cap" % (len(rest), sent, BODY_MAX))
            written = wire.write_retrying(client, rest, dry_run, install=land)
            batches.append({k: written.get(k) for k in ("sha256", "ops", "bytes", "dry_run")})
        except wire.Refused as e:
            if atomic or not wire.bound(e):
                raise
            summary_line["split"] = "one transaction would run past the core's bound (%s): written package by package, in order" % str(e)[:200]
            more, gone = by_package(client, parts, dry_run, land)
            batches += more
            unwritten.update(gone)
        finally:
            if measure:
                batch_timing(clock, after_batch=True, sql=wire.stmts_since(batch_sql),
                             parts=wire.timed_since(batch_parts), request_bytes=getattr(client, "batch_size", None))
    if unwritten:                                       # the ones before it are written whole; it and the ones after it are not
        for line in lines:
            if line["package"] in unwritten:
                line.update(ok=False, refused="not written: %s" % unwritten[line["package"]])
        keep = [i for i, n in enumerate(landing_of) if n not in unwritten]
        landing, landing_of = [landing[i] for i in keep], [landing_of[i] for i in keep]
        planned = [p for p in planned if p[0] not in unwritten]
    took("write")
    not_landed, failed = None, {}
    if landing and not dry_run and not atomic:                         # the records are written: each package lands whole, in a batch of its own
        sent, failed = land_each(client, list(zip(landing_of, landing)))
        batches += sent
        failed = with_rings(failed, landing_of, needs)
        if failed:
            not_landed = "written, not landed: re-run lands (%s; landed: %s; pkg install --land %s does, without planning again)" % (
                "; ".join("%s: %s" % f for f in failed.items()), ", ".join(n for n in landing_of if n not in failed) or "none",
                " ".join("%s@%s" % (n, next(l["version"] for l in lines if l["package"] == n)) for n in failed))
    took("land")
    summary_line.update(batches=len(batches), batch=batches)
    if dry_run:
        for line in lines:
            line["ok"] = True
        summary_line["ok"] = True
        return lines, summary_line
    unread = {}
    for name, line, first, tree in planned:             # what was written, read back: never a second plan
        try:
            for key in ("retired", "copies_ended"):
                if first["report"].get(key):
                    line[key] = retired_read_back(first["report"][key],
                                                  lambda i: wire.full_record(client, i, missing_ok=True, fact_kinds=RETIRED))
            written = [op for op in written_of.get(name, []) if name not in failed or op.get("kind") != LANDING]
            line["after"] = wire.read_back(client, written, bodies.get(name, {}), B.caller) if written else {"ops": 0, "records": 0, "differ": []}
            line["ok"] = not line["after"]["differ"] and all(r["ended"] and r["fact"] for k in ("retired", "copies_ended") for r in line.get(k, []))
            finish(client, name, line, opts, tree, where[name])    # what is written is live, landed or not: served, in the drift ledger
            if not line["ok"] and not line.get("refused"):     # never a silent failure after a write: it is on the brain, say what differs
                line["refused"] = "written, but it reads back otherwise: %s" % "; ".join(
                    ["%d record(s) differ, first %s" % (len(line["after"]["differ"]), line["after"]["differ"][0])] if line["after"]["differ"] else []
                    + ["%s not ended as planned" % r.get("id") for k in ("retired", "copies_ended") for r in line.get(k, []) if not (r["ended"] and r["fact"])][:3])
        except (Exception, SystemExit) as e:            # the write is done, whatever happens now: never lose the lines that say so
            unread[name] = "%s: %s" % (type(e).__name__, str(e)[:200])
            line.update(ok=False, refused="written, not read back (%s)" % unread[name])
        if name in failed:                              # whole: whether everything but the landing is done (after --land)
            line.update(whole=bool(line["ok"]), ok=False, landed=False)
    took("read_back")
    summary_line["ok"] = all(line.get("ok") for line in lines) and not not_landed and not unwritten
    read_otherwise = ["%s: %s" % (l["package"], l["refused"]) for l in lines if not l.get("ok") and str(l.get("refused", "")).startswith("written, but")]
    if read_otherwise and not (not_landed or unread or unwritten):
        summary_line["refused"] = "; ".join(read_otherwise)
    if not_landed or unread or unwritten:
        summary_line["refused"] = not_landed or ("written, not read back: %s" % "; ".join("%s: %s" % u for u in unread.items())
                                                 if unread else "written up to %s, not written: %s" % (
                                                     ", ".join(n for n, *_ in parts if n not in unwritten) or "none",
                                                     "; ".join("%s: %s" % u for u in unwritten.items())))
    return lines, summary_line


def by_package(client, parts, dry_run, land):
    """the judged batch, too big for one transaction, written package by package in its own order (a package's Kinds and Types
    before what uses them; a package before the ones that use it), each halved further if the core's bound asks (wire.write_bounded:
    its release, Installed record and fact last and together). The same ops as judged, op for op. A package that fails stops the
    rest: -> (batches, {package: why} for it and every one after it). A dry run sends nothing: a package's dry batch alone could not
    see the records an earlier package of this run makes, so the core's dry answer would be false"""
    if dry_run:
        return [{"ops": sum(len(ops) for _, ops, _ in parts), "dry_run": True, "split": len(parts)}], {}
    batches = []
    for i, (name, ops, tail) in enumerate(parts):
        try:
            written = wire.write_bounded(client, ops, False, install=land, tail=tail)
        except (wire.Refused, OSError, wire.Deadline) as e:
            why = "%s: %s" % (type(e).__name__, str(e)[:200])
            return batches, dict({name: "its batch failed, may be written: install again to finish it (%s)" % why},
                                 **{n: "not sent: %s failed before it" % name for n, _, _ in parts[i + 1:]})
        batches.append(dict({k: written.get(k) for k in ("sha256", "ops", "bytes", "dry_run")}, package=name,
                            **({"parts": written["parts"]} if written.get("parts") else {})))
    return batches, {}


# ── the landings ───────────────────────────────────────────────────────────────────────────────────────────────────────────

LAND = "v1"             # the caller looks for this line: an installer that has it finishes a failed landing with --land
LAND_WAIT = 10          # seconds before a landing the core had no time for is sent once more


def land_each(client, landings, sleep=time.sleep):
    """[(package, its landing op)], in order, ONE batch each: (what was sent, {package: why it is not landed}). The core's work at a
    landing is per Setup (b2_land: for a Kind in refuse mode it reads every record of the brain), and its bound (30 s) is per
    batch, so five packages in one batch had one package's time. A landing is one link, whole or not at all. The order is the
    install's: a package after the ones it uses. The first that fails stops the rest: they may use it. One whose answer was lost is
    asked of the brain, never sent blindly again"""
    from .install import is_landed
    sent, failed = [], {}
    for package, op in landings:
        if failed:
            failed[package] = "not tried, after %s" % next(iter(failed))
            continue
        for attempt in (1, 2):
            try:
                done = wire.write_batch(client, [op], False, install=True)
                sent.append({k: done.get(k) for k in ("sha256", "ops", "bytes", "dry_run")})
                break
            except (Exception, SystemExit) as e:        # SystemExit: wire.rpc on a 401, the sign-in over in the middle of a run
                why = "%s: %s" % (type(e).__name__, str(e)[:200])
            try:
                if is_landed(wire.LiveBrain(client), op["dst"]):
                    break
            except (Exception, SystemExit):             # the brain does not say: not landed, as far as this run knows
                pass
            if attempt == 2 or not (wire.bound(why) or "lock_wait" in why):
                failed[package] = why
                break
            sleep(LAND_WAIT)
    return sent, failed


APPLY_TRIES = (2, 4)     # seconds before apply is sent again after a 503 lock_wait (another write held the brain-wide lock)


def call_apply(client, args, sleep=time.sleep):
    """the core's apply, sent again after a 503 lock_wait (another write held the brain-wide write lock: nothing of this one was
    written). A dry run writes nothing; a real one carries expect and its request_id, so a second send is the same apply. Any
    other refusal is raised at once"""
    for wait in APPLY_TRIES + (None,):
        try:
            return client.call("apply", args)
        except Exception as e:
            if wait is None or wire.reason(e) != "lock_wait":
                raise
        sleep(wait)


def needs_in(refs_of):
    """{package: {another package of this run: [what it refers to there]}} from each plan's refs"""
    from .refs import said
    declares = {n: {tuple(x) for x in r.get("declares", ())} for n, r in refs_of.items()}
    named = {n: {tuple(x) for x in r.get("names", ())} - declares[n] for n, r in refs_of.items()}
    return {n: {o: sorted(said(*x) for x in named[n] & declares[o]) for o in declares if o != n and named[n] & declares[o]} for n in refs_of}


def landing_order(names, uses_of, needs, givers=None):
    """the names as they land: each after the ones it uses, on and on, and after the ones it refers to as far as that makes no circle
    (nine packages name each other in one: there `uses` decides). The same order whatever order they are named in. givers
    (install.key_givers) comes before both: the core refuses a key that another landed package still holds"""
    def reach(name, edges, seen):
        for other in edges.get(name, ()):
            if other not in seen:
                seen.add(other)
                reach(other, edges, seen)
        return seen
    after = {n: set(g) for n, g in (givers or {}).items()}
    for name, other in sorted((n, o) for n, used in uses_of.items() for o in used):
        if not givers or name not in reach(other, after, set()):
            after.setdefault(name, set()).add(other)
    for needed, name in sorted((o, n) for n in names for o in needs.get(n, ()) if o in names and o != n):
        if name not in reach(needed, after, set()):
            after.setdefault(name, set()).add(needed)
    before = {n: reach(n, after, set()) - {n} for n in names}
    left, out = sorted(names), []
    while left:
        out.append(next((n for n in left if not before[n] & set(left)), left[0]))
        left.remove(out[-1])
    return out


def held_up(planned):
    """{package: why} of these landings that wait for one this run does not land. One held up holds up the ones that need it, so it
    is asked again until none more is"""
    from .install import waits_for
    out = {}
    while True:
        here = {n for n in planned if n not in out}
        more = {n: why for n in here for why in [waits_for(planned[n], here)] if why}
        if not more:
            return out
        out.update(more)


def with_rings(failed, names, needs):
    """the landings that failed, each with the packages of this run that are landed and refer to it: they name what is not there yet"""
    landed = [n for n in names if n not in failed]
    out = {}
    for name, why in failed.items():
        on_it = [n for n in landed if name in needs.get(n, {})]
        out[name] = why + "".join("; %s is landed and needs it (%s)" % (n, ", ".join(needs[n][name][:3])) for n in on_it)
    return out


def land_installed(client, roots, names, opts):
    """--land: finish the landings of packages whose records are written and whose landing failed. Nothing is planned or compiled and
    no record is written: what is landed is the Setup of the version the brain's own Installed record names, which went in whole, in
    the batch that wrote that record. A Type, Connection, tool, account key or link code in it that nobody declares is refused here as at
    an install: it may have been written before an install asked. A record is not: the brain holds its id, and no longer the key that
    says whose it is"""
    from .install import LANDING, declared_on_brain, is_landed, key_givers, parts_on_brain, unfinished
    from .install import owners as declared_by
    from .refs import references
    holder = opts.get("holder") or default_holder(roots)
    asked = dict(n.partition("@")[::2] for n in names)  # {name: the version to land}
    for n in asked:
        if n != n.lower():
            raise Refused("--land %s: a package is named as its folder is, in small letters: %s. Nothing sent" % (n, n.lower()))
    twice = sorted({n for n in names if asked[n.partition("@")[0]] != n.partition("@")[2]})
    if twice:
        raise Refused("--land names a package at two versions: %s and %s. Nothing sent" % (
            ", ".join(twice), ", ".join(sorted({"%s@%s" % (n.partition("@")[0], asked[n.partition("@")[0]]) for n in twice}))))
    owned = owners() if opts.get("log", True) else {}   # as prepare(): fail closed when the file is not to be read
    with Lock(client.origin, holder, opts.get("wait", 1800)):
        started, B, sources = time.time(), wire.LiveBrain(client), from_disk(*roots)
        installed = {n: json.loads((B.read("installed:" + n) or {"body": "{}"})["body"]) for n in asked}
        uses = {}

        def used_by(body):                              # what the installed releases use, on and on: the order is theirs, not the folder's
            from .install import release_meta
            release = release_meta(B, "release:%s" % body.get("release")) or {}
            n = str(body.get("package")).lower()
            uses[n] = {used.lower() for used in release.get("uses") or {}}
            for used in uses[n] - set(uses):
                used_by(json.loads((B.read("installed:" + used) or {"body": "{}"})["body"]) or {"package": used})
        for n in asked:
            used_by(dict(installed[n], package=n))
        lines, ready = [], {}
        for name in by_use(asked, {n: uses[n] for n in asked}, folders(*roots)):
            line = {"at": now(), "package": name, "why": "named", "holder": holder, "version": installed[name].get("version")}
            lines.append(line)
            if owned.get(name) not in (None, holder):
                line.update(ok=False, refused="%s is owned by %s (hot-owners.txt): only its owner lands it" % (name, owned[name]))
                continue
            if line["version"] and asked[name] != line["version"]:
                line.update(ok=False, refused="asked to land %s %s, the brain has %s: nothing sent" % (name, asked[name] or "(no version named)", line["version"]))
                continue
            setup = line["version"] and B.read("setup:%s/%s" % (name, line["version"]))
            if not setup:
                line.update(ok=False, refused="%s has no Setup on this brain to land: install it" % name)
            elif is_landed(B, setup["id"]):
                line.update(ok=True, state="same", landed=True)
            else:
                named = references(parts_on_brain(B, name, line["version"]))
                found = unfinished(B, name, uses[name], named)
                nobody, absent = declared_by(B, named, declared_on_brain(B, installed[name]["package"], line["version"], installed[name]), sources)
                line.update({k: v for k, v in (("unfinished", found), ("no_owner", nobody), ("absent", sorted(why for _, why in absent.values()))) if v})
                ready[name] = (line, {"ops": [{"op": "link", "src": EVERYONE, "dst": setup["id"], "kind": LANDING}], "unfinished": found, "no_owner": nobody,
                                      "report": {"package": installed[name]["package"]}})
        for n, why in held_up({n: planned for n, (_, planned) in ready.items()}).items():
            ready.pop(n)[0].update(ok=False, landed=False, refused=why)
        needs = {n: {u["package"].lower(): u["names"] for u in planned["unfinished"]} for n, (_, planned) in ready.items()}
        landings = []
        for name in landing_order(list(ready), uses, needs, key_givers(B, ready)):
            ready[name][0]["state"] = "landed"
            landings.append((name, ready[name][1]["ops"][0]))
        lines.sort(key=lambda l: [n for n, _ in landings].index(l["package"]) if l["package"] in ready else -1)
        dry = bool(opts.get("dry_run"))
        sent, failed = ([], {}) if dry else land_each(client, landings)
        failed = with_rings(failed, [n for n, _ in landings], needs)
        for line in lines:
            if line.get("state") == "landed":
                why = failed.get(line["package"])
                line.update(ok=not why, landed=not why and not dry, **({"refused": "not landed: " + why} if why else {}))
            line["end"] = now()
            emit(line, opts.get("log", True))
        summary_line = {"all": True, "land": True, "at": now(), "packages": len(names), "landings": len(landings), "dry_run": dry,
                        "batches": len(sent), "batch": sent, "ok": all(l["ok"] for l in lines), "seconds": round(time.time() - started, 1)}
        if failed:
            summary_line["refused"] = "not landed: %s" % "; ".join("%s: %s" % f for f in failed.items())
        emit(summary_line, opts.get("log", True))
    return lines + [summary_line]


def kept_plans(client, roots, names, opts):
    """(B, kept, reuse): the brain to plan against and, when a dry run of exactly this install kept its plans and the brain
    still answers every read they were made from as it did (wire.replay), those plans. reuse says which, and why not"""
    from . import plancache
    if flagged(names):                                  # a recheck found what the fast path missed: read whole, plan now
        B = wire.LiveBrain(client)
        B.narrow = False
        return B.warm(), None, {"used": False, "why": "the recheck flagged %s: read whole" % ", ".join(flagged(names))}
    if opts.get("reuse", True) is False or not hasattr(client, "origin"):
        return wire.LiveBrain(client).warm(), None, {"used": False, "why": "off"}
    B = wire.LiveBrain(client)
    try:
        key = plancache.key_of(client.origin, B.caller, roots, names, opts)
    except Exception as e:                              # never a reason to fail an install: plan as before
        return B.warm(), None, {"used": False, "why": "no key: %s: %s" % (type(e).__name__, e)}
    kept, why = plancache.load(key)
    reuse = {"used": False, "why": why, "key": key}
    if kept:
        replayed, differ = wire.replay(client, kept["log"], B.caller)
        if not differ:
            return replayed, kept, dict(reuse, used=True, why=None, reads=len(kept["log"]["ids"]))
        reuse["why"] = "the brain moved since the kept plan: %s%s" % ("; ".join(differ[:3]), " and %d more" % (len(differ) - 3) if len(differ) > 3 else "")
    return B.warm(), None, reuse


def wide_early(B, manifest_of, names, done=lambda: False):
    """under a shared brain lock, install.brain_wide_alone for each named package from its compiled source and its Installed
    record alone, beside the batch's read of the brain: a batch the caller must plan again alone is refused for a compile and two
    reads, without waiting for the read phase (UI/UX's fixed trial, 17 Dec 2026: 7.3 s lost on a new Type). Its refusal, or None. Anything else
    it meets (a package that will not compile here, a read that fails) is left to the full plan, which runs the same check;
    so is every package not reached once done() says the read phase has ended: it never holds the batch past that."""
    if brain_lock_mode() != "shared":
        return None
    from .install import brain_wide_alone
    for name in names or []:
        if done():
            return None
        try:
            brain_wide_alone(B, manifest_of(name))
        except Refused as e:
            if BRAIN_WIDE in str(e):
                return str(e)
        except Exception:                               # never a reason to fail here: the full plan finds and says it
            pass
    return None


def run_all(client, roots, names, opts):
    """--all: one lock, one plan over every package, one batch (and the landings' own)"""
    holder = opts.get("holder") or default_holder(roots)
    opts = dict(opts, holder=holder)
    sources, where = from_disk(*roots), folders(*roots)
    after = []                                          # the unpublish ops combined() kept back: written once the lock is let go
    with lock_for(client.origin, holder, opts) as lock:
        from .compiler import compile_package
        started, calls = time.time(), {t: list(v) for t, v in wire.CALLS.items()}
        run_sql, run_timed = wire.stmts_now(), wire.timed_now()
        box = {}                                        # the read phase runs beside the early brain-wide check, so a check that
        def read_phase():                               # passes costs nothing, and one that refuses returns without waiting for it
            try:
                box["got"] = kept_plans(client, roots, names, opts)
            except BaseException as e:                  # raised again below, in this thread
                box["err"] = e
        reader = threading.Thread(target=read_phase, name="pkg-read-phase", daemon=True)   # reads only: left behind on a refusal
        # Only a shared lock needs the early check. Both readers use the same fixed caller.
        fork = getattr(client, "fork", None) if brain_lock_mode() == "shared" else None
        if fork and isinstance(client, wire.Mcp) and client.fixed_token:
            client.caller()  # populate the caller cache before copying it into the second client
        early_client = fork() if fork else None
        reader.start()
        early = wide_early(wire.LiveBrain(early_client), lambda n: json.loads(compile_package(sources, n)["release.json"]), names,
                           lambda: not reader.is_alive()) if fork else None
        if early:                                       # the caller plans the batch again holding the brain lock alone
            emit({"at": now(), "packages": names, "ok": False, "refused": early, "early": True,
                  "seconds": round(time.time() - started, 1)}, opts.get("log", True))
            return [{"ok": False, "refused": early}]
        reader.join()
        if "err" in box:
            raise box["err"]
        B, kept, reuse = box["got"]
        opts = dict(opts, phases={"read": round(time.time() - started, 2)})   # where the install's time goes, by phase
        was = lambda t: calls.get(t, [0, 0.0, 0.0, 0])
        read_calls = {t: [v[0] - was(t)[0], round(v[1] - was(t)[1], 2), round(v[2] - was(t)[2], 2), v[3] - was(t)[3]]
                      for t, v in wire.CALLS.items() if v[0] - was(t)[0]}   # [calls, s, core s, bytes]: what the read phase asked
        by_kind = {}                                    # the read phase's records by kind: [records, bytes, links, facts]
        for kind, size, links, facts in wire.SIZES.values():
            k = by_kind.setdefault(str(kind), [0, 0, 0, 0])
            k[0] += 1; k[1] += size; k[2] += links; k[3] += facts
        read_calls["by_kind"] = dict(sorted(by_kind.items(), key=lambda x: -x[1][1])[:8])
        read_calls["biggest"] = sorted(wire.SIZES.values(), key=lambda x: -x[1])[:5]
        read_calls["setups"] = {"narrow": bool(getattr(B, "setups_narrow", False)), "whole_of": getattr(B, "setups_whole_of", None),
                                 "why_all": getattr(B, "setups_why", None)}
        try:
            todo = order(names, B, sources, where)
        except Refused as e:
            emit({"at": now(), "packages": names, "ok": False, "refused": str(e)}, opts.get("log", True))
            return [{"ok": False, "refused": str(e)}]
        if kept and [list(t) for t in todo] != kept["todo"]:
            reuse = dict(reuse, used=False, why="another order of packages")
            kept = None
        sources = live_sources(sources, where, {n for n, _ in todo})
        futures = []
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 8) as pool:
            if opts.get("tests", True):
                futures = beside(pool, OPEN, [n for n, _ in todo], where)
            lines, summary_line = combined(client, roots, todo, opts, B, sources, where, kept=kept, reuse=reuse)
            after = summary_line.pop("_after", [])
            summary_line["seconds"] = round(time.time() - started, 1)
            phases = summary_line["phases"] = opts["phases"]
            phases["rest"] = round(summary_line["seconds"] - sum(phases.values()), 2)
            say("phases: %s" % ", ".join("%s %.1f s" % kv for kv in phases.items()))
            if "startup_s" in opts:
                summary_line["startup_s"] = opts["startup_s"]
            summary_line["read_calls"] = read_calls
            summary_line["sql"] = wire.stmts_since(run_sql)  # the core's statements over the whole run, by name: [count, ms]
            summary_line["timing"] = wire.timed_since(run_timed)   # the parts the core timed itself (each link trigger), by name: [count, ms]
            summary_line["lock_waited_s"] = lock.waited     # one install per brain at a time: time spent behind another
            for line in lines:
                line["end"] = now()
                emit(line, opts.get("log", True))
            emit(summary_line, opts.get("log", True))
            results = lines + [summary_line]
            wrote = [l["package"] for l in lines if l.get("write") or l.get("ops") or l.get("applied_ops") or l.get("state") == "unlanded"]
            skipped = [l["package"] for l in lines if str(l.get("planned", "")).startswith("not:")]   # "same", not planned
            again = (wrote if summary_line.get("batches") else []) + [n for n in skipped if n not in wrote]
            if not opts.get("dry_run") and again:
                summary_line["recheck"] = beside_recheck(client, roots, again, opts)
            if futures:
                results.append(report_beside(futures, opts.get("log", True)))
    if after:                                           # outside the lock: another install goes on while these are written
        started = time.time()
        line = {"at": now(), "holder": holder, "unpublish_after": wire.write_after(client, after, install=opts.get("land", True))}
        line["seconds"] = round(time.time() - started, 1)
        failed = line["unpublish_after"]["failed"]
        if failed:                                      # never silent: an older release stays seen by all until the next install
            line["refused"] = "the install is in, but %d older release(s) are still seen by all (the package's next install ends them): %s" % (
                len(failed), "; ".join(failed[:3]))
            say(line["refused"])
            for r in results:                           # on the summary line the caller reads, not only in the log
                if isinstance(r, dict) and r.get("all"):
                    r["unpublish_failed"] = failed      # the install itself is in: ok stays as it was
        emit(line, opts.get("log", True))
        results.append(line)
    if opts.get("log", True):
        drift(flag_only=True)
    return results


def beside_recheck(client, roots, names, opts):
    """the recheck beside a write: started, never waited for (a stand-in client, or --no-recheck: none)"""
    if opts.get("recheck", True) is False or not isinstance(client, wire.Mcp):
        return None
    try:
        return spawn_recheck(client.origin, roots, names, opts)
    except OSError as e:
        return "not started: %s" % e


def owners():
    """{package: the session that owns it}: <run>/hot-owners.txt, "<Package> <owner> ..." per line (one writer per package).
    No file, an empty one or one of comments names no owner. One that is there and cannot be read refuses."""
    path = os.path.join(run_dir(), "hot-owners.txt")
    try:
        lines = open(path).read().splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise Refused("the owners file %s cannot be read (%s): no install until it can" % (path, type(e).__name__))
    return {w[0].lower(): w[1] for w in (line.split() for line in lines if line.strip() and not line.startswith("#"))
            if len(w) > 1 and w[0].lower() != "others"}


def default_holder(roots):
    return os.environ.get("VEXA_SESSION") or "%s@%s:%s" % (getpass.getuser(), socket.gethostname().split(".")[0],
                                                           os.path.dirname(os.path.abspath(roots[0])))


# ── --all: an empty brain (was pkg.everything) ─────────────────────────────────────────────────────────────────────────────

EVERYONE = "00000000-0000-0000-0000-000000000001"


def gaps(client, pairs):
    """--gap key=file: a record no package on main makes but a brain needs before its first read (operator:limits), written
    first, readable by "all", and printed as a GAP line: the fix is a package that seeds it, never this flag. A record already at
    the key is left as it is, and the line says so"""
    for pair in pairs:
        key, path = pair.split("=", 1)
        caller = client.caller()
        try:
            wire.write_batch(client, [{"op": "node", "key": key, "body": open(path).read()},
                                      {"op": "link", "src": EVERYONE, "dst": wire.key_id(caller, key), "kind": "see"}], False)
        except wire.Held:
            print(json.dumps({"gap": key, "existing": True}), flush=True)
            continue
        print(json.dumps({"gap": key, "from": os.path.relpath(path), "fix": "no package on main seeds it"}), flush=True)
    for _ in range(30 if pairs else 0):            # the core reads the Limits record through its change listener: a moment
        try:
            client.call("find", {"kind": "Setup", "lim": 1})
            return
        except wire.Refused as e:
            if '"status": 503' not in str(e):
                raise
            time.sleep(1)


STAND_ENV = "VEXA_STAND_ORIGIN"            # exported by a non-local stand's launcher only; never set by seed.py, never for a real brain
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
NEVER_STAND = "vexa.ai"                     # the real brains: never a stand, even when $VEXA_STAND_ORIGIN names one


def is_stand(origin, env=None):
    """True when origin is a stand: a local host (localhost, 127.0.0.1, ::1, *.localhost, *.test) or exactly the origin the stand
    launcher named in $VEXA_STAND_ORIGIN. Never vexa.ai or any host under it (brain.vexa.ai), whatever the env says."""
    env = os.environ if env is None else env
    host = (urllib.parse.urlsplit(origin).hostname or "").lower().rstrip(".")
    if host == NEVER_STAND or host.endswith("." + NEVER_STAND):
        return False
    if host in LOCAL_HOSTS or host.endswith((".localhost", ".test")):
        return True
    named = (env.get(STAND_ENV) or "").strip()
    return bool(named) and wire.same_origin(origin, named)


def everything(origin, root, token=None, only=(), skip=(), gap=(), land=True, stand=False):
    """every package of root (or only these), layer by layer, into one brain: --all, as a function (shared/stand/fixtures/dev-stand/seed.py).
    The stand seed: no boundary, no crawl, sweeps over empty kinds lifted. So it refuses, before any call, unless stand=True AND
    the origin is a stand (is_stand): a real brain is installed by `pkg install` only, with every stop."""
    if not stand:
        raise SystemExit("pkg.hot.everything is the stand seed: pass stand=True (shared/stand/fixtures/dev-stand/seed.py); a brain is installed "
                         "with `pkg install`")
    if not is_stand(origin):
        raise SystemExit("pkg.hot.everything: %s is not a stand (a local host, *.localhost, *.test, or $%s): refused, nothing sent"
                         % (origin, STAND_ENV))
    client = wire.Mcp(origin, token).open()
    gaps(client, gap)
    root = os.path.abspath(root)
    names = [n for n in folders(root) if (not only or n in only) and n not in skip]
    done = run(client, [root], names, {"land": land, "keep_going": True, "tests": False, "log": False, "git": False, "seed": True})
    return [d for d in done if "package" in d]


# ── --watch: the hot loop ──────────────────────────────────────────────────────────────────────────────────────────────────

def stamp(roots):
    newest = 0.0
    for folder, dirs, files in [w for root in roots for w in os.walk(root)]:
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            try:
                newest = max(newest, os.stat(os.path.join(folder, f)).st_mtime)
            except OSError:
                pass
    return newest


def folder_hashes(where):
    out = {}
    for name, folder in where.items():
        h = hashlib.sha256()
        for root, dirs, files in sorted(os.walk(folder)):
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "tests"))
            for f in sorted(files):
                with open(os.path.join(root, f), "rb") as fh:
                    h.update(f.encode() + b"\0" + fh.read())
        out[name] = h.hexdigest()
    return out


def watch(client, roots, opts, skip, args):
    say("pkg install --watch  %s  <- %s  (skipped: %s)" % (client.origin, ", ".join(roots), ", ".join(sorted(skip)) or "none"))
    code, seen, hashes, B = stamp([HERE]), None, {}, None
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 8) as pool:
        while True:
            time.sleep(0.2)
            current = stamp(list(roots) + [HERE])
            if current == seen or time.time() - current < 0.5:  # wait until saving stops: a change across files lands whole
                continue
            seen = current
            if stamp([HERE]) != code:                            # pkg itself changed: install with the new code
                say("pkg changed: restarting")
                os.execv(sys.executable, [sys.executable, "-u", "-m", "pkg", "install"] + list(args))
            now_hashes = folder_hashes(folders(*roots))
            names = [n for n in now_hashes if n not in skip and hashes.get(n) != now_hashes[n]]
            hashes = now_hashes
            if names:
                B = B or wire.LiveBrain(client).warm()
                done = run(client, roots, names, dict(opts, quiet_same=True, keep_going=True), B=B, pool=pool)
                if any(not d.get("ok") for d in done if "package" in d):
                    B = None
                hashes = folder_hashes(folders(*roots))          # a --bump edits package.py: not a change of its own


# ── the command ────────────────────────────────────────────────────────────────────────────────────────────────────────────

GONE = {"--commit": "--commit is gone: an install is hot from the working tree as it stands; check out that commit in a worktree",
        "--branch": "--branch is gone: an install is hot from the working tree as it stands; PR when the tree is where you want it"}


def parse(args):
    for flag in args:
        if flag.split("=", 1)[0] in GONE:
            raise SystemExit("pkg install: %s" % GONE[flag.split("=", 1)[0]])
    named, words, i = {}, [], 0
    while i < len(args):
        if args[i] in BOOLS:
            named[args[i]] = True
            i += 1
        elif args[i].startswith("--"):
            named[args[i]] = args[i + 1]
            i += 2
        else:
            words.append(args[i])
            i += 1
    return named, words


def precompile(roots, names):
    """compile each named package from the tree, as the install will, before the brain is reached. A definition the compiler
    refuses (a field that is no field, a loosened base, an icon the Shell lacks, a LinkKind with no code) refuses here in
    ~1 s with the compiler's own words, one line per package as run() emits them, then the batch's refused line the caller reads
    as its summary. Returns True when it refused. Only the compiler's own checks run: what needs the brain (the releases
    installed, the order, the plan) stays where it was."""
    from .compiler import PrecompileSources, compile_package
    sources, refused = from_disk(*roots), []
    if len(names) > 1:
        sources = PrecompileSources(sources)
    for name in names:
        try:
            compile_package(sources, name)
        except Refused as e:
            refused.append((name, str(e)))
    for name, why in refused:
        emit({"at": now(), "package": name, "ok": False, "refused": why, "before_brain": True})
    if refused:
        emit({"at": now(), "packages": [n for n, _ in refused], "ok": False, "before_brain": True,
              "refused": "; ".join(why for _, why in refused)})
    return bool(refused)


def main(args):
    raw = os.environ.pop("PKG_PREP_FD", None)
    if raw is None:
        return install_cli(args)
    from . import prepare_fd
    with prepare_fd.channel(raw) as sock:
        return install_cli(args, sock)


def install_cli(args, sock=None):
    started_cli = time.monotonic()
    named, words = parse(args)
    if sock is not None:
        from . import prepare_fd
        top = os.path.realpath(os.path.dirname(OPEN))
        prepare_fd.validate(named, words, top)
    if named.get("--drift"):
        drift()
        return 0
    if named.get("--recheck"):                          # the process an install starts beside itself (spawn_recheck)
        token = open(named["--token-file"]).read().strip() if named.get("--token-file") else None
        return recheck(wire.Mcp(wire.brain_origin(named.get("--brain")), token).open(), named["--recheck"])
    if named.get("--replay"):
        if len(words) != 2:
            raise SystemExit("python3 -m pkg install --replay <package> <new worktree folder>")
        return replay(*words)
    roots = [os.path.abspath(w) for w in words if os.path.isdir(w)] or [PACKAGES]
    names = [w for w in words if not os.path.isdir(w)]
    split = lambda v: tuple(filter(None, (v or "").split(",")))
    skip = set(split(named.get("--skip")))
    if not names and not named.get("--all") and not named.get("--watch"):
        raise SystemExit(__doc__)
    if named.get("--accept-stops") and not (named.get("--words") or "").strip():
        raise SystemExit("pkg install: " + NO_WORDS)           # before any brain is reached
    if named.get("--land") and (not names or named.get("--all") or named.get("--watch") or named.get("--no-land") or named.get("--gap") or "--judge" in named):
        raise SystemExit("pkg install: --land goes with the names of the packages to land, each as <name>@<version>, and with nothing that plans")
    if "--judge" in named and (named.get("--watch") or named.get("--gap")):     # the one writes with no judge, the other before it is asked
        raise SystemExit("pkg install: --judge goes with neither --watch nor --gap")
    judge = None
    if "--judge" in named:                              # --dry-run with it: an installer that does not know --judge then writes nothing
        if named["--judge"] != JUDGE or not (named.get("--all") and named.get("--dry-run")):
            raise SystemExit("pkg install: --judge %s goes with --all --dry-run; not --judge %s" % (JUDGE, named["--judge"]))
        judge = Judge()                                 # before anything starts a process
    precompile_s = 0.0
    if not (named.get("--land") or named.get("--watch")):
        asked = [n for n in folders(*roots) if n not in skip] if named.get("--all") else \
            [n for n in names if n not in skip and n != "changed"]
        if sock is not None:
            fingerprint = prepare_fd.snapshot(top, asked, skip)
        before_compile = time.monotonic()
        if precompile(roots, asked):                    # before any brain is reached: a definition the compiler refuses
            return 1                                    # costs ~1 s here, not a lock, a bearer and a brain read
        precompile_s = round(time.monotonic() - before_compile, 3)
    origin = wire.brain_origin(named.get("--brain"))
    if sock is None:
        token = open(named["--token-file"]).read().strip() if named.get("--token-file") else None
    else:
        def unchanged():
            current = [n for n in folders(*roots) if n not in skip]
            prepare_fd.require(prepare_fd.snapshot(top, current, skip) == fingerprint)
        unchanged()
        token = prepare_fd.ready(sock, fingerprint, precompile_s)
        sock.close()
        unchanged()
    opening = time.monotonic()
    client = wire.Mcp(origin, token).open()
    startup = {"prepare": round(opening - started_cli, 3), "precompile": precompile_s, "connect": round(time.monotonic() - opening, 3)}
    opts = {"bump": bool(named.get("--bump")), "dry_run": bool(named.get("--dry-run")), "land": not named.get("--no-land"),
            "accept": split(named.get("--accept-misfits")), "accept_stops": split(named.get("--accept-stops")), "words": named.get("--words"),
            "crawled": named.get("--crawled"), "holder": named.get("--holder"),
            "wait": float(named.get("--wait", 1800)), "tests": not named.get("--no-tests"), "out": named.get("--out"),
            "recheck": not named.get("--no-recheck"), "token_file": named.get("--token-file"), "apply_only": named.get("--apply-only")}
    if named.get("--land"):
        return exit_code(land_installed(client, roots, names, opts))
    if judge:                                           # one run: planned as the real one is (the crawl, the saved patch, the
        opts.update(judge=judge, dry_run=False)         # boundary), and written only on the judge's yes
    if opts["dry_run"]:
        for pair in split(named.get("--gap")):          # a dry run writes nothing, the gap records included
            print(json.dumps({"gap": pair.split("=", 1)[0], "dry_run": True}), flush=True)
    else:
        gaps(client, split(named.get("--gap")))
    if named.get("--watch"):
        try:
            watch(client, roots, opts, skip, args)
        except KeyboardInterrupt:
            return 0
    if named.get("--all"):                              # every package, ONE plan, ONE batch (combined)
        opts["startup_s"] = startup
        done = run_all(client, roots, [n for n in folders(*roots) if n not in skip], opts)
        return exit_code(done)
    elif names == ["changed"]:
        names = [n for n in changed_packages(wire.LiveBrain(client).warm(), from_disk(*roots), folders(*roots)) if n not in skip]
        if not names:
            print(json.dumps({"changed": [], "at": now()}))
            return 0
    names = [n for n in names if n not in skip]
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 8) as pool:
        done = run(client, roots, names, opts, pool=pool)
    return exit_code(done)


def exit_code(done):
    """0 when every package line (and --all's summary) is ok, a dry run that would write included; 1 on a refusal, stop or
    error. The tests-beside line counts for nothing: tests run beside, never in front."""
    return 0 if all(d.get("ok") for d in done if "package" in d or "all" in d or "refused" in d) else 1


if __name__ == "__main__":                                 # pkg.hot was the hot loop: it still is
    try:
        sys.exit(main(sys.argv[1:] + ["--watch"]))
    except KeyboardInterrupt:
        pass
