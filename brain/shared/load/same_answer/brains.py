"""Start a brain from a source tree, beside another one, for as long as a comparison takes.

A brain here is a database, the Core's own install, its API and the example packages. Two of them get the same first operator, so a record
made under the same key has the same id in both and answers can be compared as they are.
"""
import http.client
import importlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

OPERATOR = "0aa00000-0000-4000-8000-000000000001"
TRACE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "trace")
BROKER = "0aa00000-0000-4000-8000-000000000002"        # who a broker would be; packages with connections ask for it
PACKAGES = ("base", "shell", "starter")
MADE_AT_RANDOM = "SELECT gen_random_uuid() AS operator"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def clean_env():
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "BRAIN_", "VEXA_", "PKG_", "CORE_"))}
    return dict(kept, LC_ALL="C", PYTHONDONTWRITEBYTECODE="1")


def run(*args, **kw):
    done = subprocess.run(args, capture_output=True, text=True, **kw)
    if done.returncode:
        raise RuntimeError("%s: %s" % (" ".join(map(str, args))[:200], (done.stderr or done.stdout)[-2000:]))
    return done.stdout


def api_part(tree, one, before):
    """How to run a part of a tree's API: `one` is its module now, `before` its file in a tree from before the API's folders."""
    if os.path.isdir(tree + "/core/api/request"):
        return [sys.executable, "-m", "core.api." + one], dict(clean_env(), PYTHONPATH=tree)
    return [sys.executable, tree + "/core/api/" + before], clean_env()


def api_module(tree, one, before):
    """The same part, imported."""
    new = os.path.isdir(tree + "/core/api/request")
    sys.path.insert(0, tree if new else tree + "/core/api")
    return importlib.import_module("core.api." + one if new else before[:-3])


def repository(folder):
    """The installer takes packages only from a git repository, and records its commit."""
    git = ["git", "-C", folder, "-c", "user.name=made", "-c", "user.email=made@example.com", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
    if not os.path.exists(folder + "/.git"):
        run(*git, "init", "-q", env=clean_env())
    run(*git, "add", "-A", env=clean_env())
    run(*git, "commit", "-q", "--allow-empty", "-m", "made", env=clean_env())
    return folder


def told(log):
    """The lines of an install log, none when there is no log yet"""
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return [json.loads(line) for line in f]


class Server:
    """A PostgreSQL of its own on this machine. PG_BIN names the folder of its programs when they are not on the PATH.
    `settings` are its own, as ("name=value", ...); without them it writes nothing safely to the disk, which only a comparison may do.
    `data` is the folder of a database that was stopped: this one starts from a copy of it."""
    def __init__(self, folder, settings=(), data=None):
        self.folder, self.port, self.process = folder, free_port(), None
        bin_ = os.environ.get("PG_BIN")
        self.program = lambda name: shutil.which(name, path=bin_) if bin_ else shutil.which(name)
        env = clean_env()
        if data:
            run("cp", "-a", data, folder + "/pg")
        else:
            run(self.program("initdb"), "-D", folder + "/pg", "-U", "owner", "-A", "trust", "-E", "UTF8", "--locale=C", env=env)
        self.log = open(folder + "/postgres.log", "w")
        self.process = subprocess.Popen(
            [self.program("postgres"), "-D", folder + "/pg", "-p", str(self.port), "-k", "", "-c", "listen_addresses=127.0.0.1",
             *[part for one in settings or ("max_wal_size=128MB", "min_wal_size=32MB", "fsync=off") for part in ("-c", one)]], stdout=self.log, stderr=self.log, env=env)
        self.psql = "%s -h 127.0.0.1 -p %d -U owner -X -q -v ON_ERROR_STOP=1" % (self.program("psql"), self.port)
        for _ in range(300):
            if subprocess.run(self.psql.split() + ["-d", "postgres", "-c", "SELECT 1"], capture_output=True, env=env).returncode == 0:
                return
            time.sleep(0.2)
        raise RuntimeError("postgres did not start: " + open(folder + "/postgres.log").read()[-1000:])

    def close(self):
        if self.process:
            self.process.send_signal(signal.SIGINT)      # postgres stops at once, whoever is still connected
            self.process.wait(300)            # it writes what it holds in memory first
        self.log.close()


class Brain:
    """`core` is the tree the database comes from, `api` the one the API comes from, `installer` the one packages are installed with.
    They are the same tree unless one part is compared alone."""
    def __init__(self, name, folder, core, api=None, installer=None, settings=(), data=None, worker=False):
        self.settings, self.data, self.worker = settings, data, worker
        self.name, self.folder = name, os.path.join(folder, name)
        self.core, self.api, self.installer = core, api or core, installer or core
        self.seconds, self.process, self.server = {}, None, None
        os.mkdir(self.folder)
        try:
            self.take_packages()
            self.start()
        except BaseException:
            self.close()
            raise

    def start(self):
        self.server = Server(self.folder, self.settings, self.data)
        if not self.data:
            run(*self.server.psql.split(), "-d", "postgres", "-c", "CREATE DATABASE brain", env=clean_env())
            self.timed("install the core", self.install_core)
        keys = self.folder + "/keys"
        os.mkdir(keys)
        self.sign("keygen", keys)
        self.key, self.port = keys + "/signer.key", free_port()
        self.origin = "http://127.0.0.1:%d" % self.port
        self.log = open(self.folder + "/api.log", "w")
        server, env = api_part(self.api, "server.app", "server.py")
        self.process = subprocess.Popen(
            server, stdout=self.log, stderr=self.log,
            env=dict(env, BRAIN_DSN=self.dsn("core_app"), API_PORT=str(self.port), WEBAPP_PORT="0", PANEL_ORIGIN=self.origin,
                     BRAIN_PUBKEY=keys + "/signer.pub", BRAIN_BUILD="same", BRAIN_BROKER_IDENTITY=BROKER, **({"BRAIN_OPERATOR": OPERATOR} if self.worker else {})))
        self.wait()
        self.ask("POST", "/v1/node", {"id": BROKER, "body": {"kind": "Person", "name": "Broker"}}, self.token(BROKER))

    def sign(self, *args):
        program, env = api_part(self.api, "request.caller_tokens", "testsigner.py")
        return run(*program, *args, env=env)

    def install_core(self):
        """The core's own install, but the first operator gets a known id where the install would draw one."""
        wrapper = self.folder + "/psql"
        with open(wrapper, "w") as f:
            f.write("#!/bin/bash\nset -o pipefail\nsed \"s/%s/SELECT '%s'::uuid AS operator/\" | %s \"$@\"\n" % (MADE_AT_RANDOM, OPERATOR, self.server.psql))
        os.chmod(wrapper, 0o755)
        said = run("bash", self.core + "/core/install.sh", "brain",
                   env=dict(clean_env(), PSQL=wrapper, FIRST_OPERATOR_EMAIL="operator@example.com"))
        if OPERATOR not in said:
            raise RuntimeError("%s: the install did not take the known operator, so ids would differ: %s" % (self.name, said[-300:]))

    def take_packages(self):
        """The installer and the packages in a repository of their own, where a comparison may add and change packages."""
        self.tree = self.folder + "/tree"
        shutil.copytree(self.installer, self.tree, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
        self.packages = self.tree + "/packages"
        repository(self.tree)

    def add_packages(self, root, instead=False):
        """Those of a folder too, or `instead` of the tree's own."""
        if instead:
            shutil.rmtree(self.packages)
        shutil.copytree(root, self.packages, dirs_exist_ok=True, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
        repository(self.tree)

    def install_packages(self, names=PACKAGES, home="home", trace=None):
        """In one batch, with the tree's own installer, which `trace` (settings for trace/sitecustomize.py) can watch. The lines it prints are kept: what it planned, wrote and how long each phase took."""
        token = "%s/%s.token" % (self.folder, home)
        with open(token, "w") as f:
            f.write(self.sign("issue", self.key, OPERATOR))
        os.chmod(token, 0o600)
        base = run("git", "-C", self.tree, "rev-parse", "HEAD").strip()
        run("git", "-C", self.tree, "update-ref", "refs/remotes/origin/main", base)   # the installer takes a named base only from a shared branch
        os.makedirs(self.folder + "/" + home, exist_ok=True)
        log = self.folder + "/" + home + "/.config/pkg/installs.jsonl"
        before = len(told(log))
        done = subprocess.run([sys.executable, "-m", "pkg", *self.asked(names), "--brain", self.origin, "--token-file", token],
                              cwd=self.tree, capture_output=True, text=True,
                              env=dict(clean_env(), **(trace or {}), PYTHONPATH=self.tree + "/installer" + (":" + TRACE if trace else ""), GIT_OPTIONAL_LOCKS="0", PKG_PACKAGES=self.packages, VEXA_PKG_BASE=base, HOME=self.folder + "/" + home))
        lines = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        for one in told(log)[before:]:           # the installer of one request prints words, and keeps what it did here
            lines += [{"package": name, "version": version, "ok": done.returncode == 0, "ended": one["ended"], "seconds": one["seconds"]} for name, version in one["packages"].items()]
        return {"status": done.returncode, "lines": lines, "said": (done.stdout + done.stderr)[-3000:]}

    def asked(self, names):
        """The command for these packages: the installer of one request takes their names, the one before it all but the others."""
        if not os.path.exists(self.tree + "/installer/pkg/hot.py"):
            return ["install", *names]
        others = sorted({re.sub(r"^\d+_", "", d) for d in os.listdir(self.packages)} - set(names))
        return ["install", self.packages, "--all", *(["--skip", ",".join(others)] if others else []), "--no-tests"]

    def timed(self, what, act, *args):
        t = time.perf_counter()
        answer = act(*args)
        self.seconds[what] = round(time.perf_counter() - t, 2)
        return answer

    def dsn(self, role):
        return "host=127.0.0.1 port=%d dbname=brain user=%s" % (self.server.port, role)

    def wait(self):
        for _ in range(300):
            if self.process.poll() is not None:
                break
            try:
                if self.ask("GET", "/readyz")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("%s: the API did not start: %s" % (self.name, open(self.folder + "/api.log").read()[-2000:]))

    def token(self, person):
        return self.sign("issue", self.key, person, "7200").strip()

    def ask(self, method, path, body=None, token=None, headers=None):
        """(status, answer): JSON when it is JSON, else the text and its type."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        said = dict(headers or {})
        if token:
            said["Authorization"] = "Bearer " + token
        if body is not None:
            said["Content-Type"] = "application/json"
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, said)
            r = c.getresponse()
            raw, kind = r.read(), r.getheader("Content-Type") or ""
        finally:
            c.close()
        if kind.startswith("application/json"):
            return r.status, json.loads(raw or b"null")
        return r.status, {"type": kind, "text": raw.decode(errors="replace")}

    def close(self):
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.log.close()
        if self.server:
            self.server.close()


class Folder:
    """A temporary folder, removed afterwards unless it is to be kept."""
    def __init__(self, keep=False):
        self.keep = keep

    def __enter__(self):
        self.path = os.path.realpath(tempfile.mkdtemp(prefix="same-answer-"))
        return self.path

    def __exit__(self, *_):
        if not self.keep:
            shutil.rmtree(self.path, ignore_errors=True)
