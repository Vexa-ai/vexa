"""A fresh brain on this machine: a new Postgres, core/sql/create-database.sh, brain-api, and a sign-in provider that says yes. For tests only.

Needs PostgreSQL 16 or later (initdb on the PATH, or its folder in PG_BIN) and brain/core/api/requirements.txt.
Everything is under one temporary folder and on loopback ports the system gave; close() stops what was started and removes the folder.
"""
import base64
import hashlib
import http.client
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
BRAIN = os.path.join(REPO, "brain")
CORE = os.path.join(BRAIN, "core")
CLIENT = "example.apps.googleusercontent.com"
OPERATOR = "operator@example.com"


def tool(name):
    """a PostgreSQL program: from PG_BIN, else the PATH; None when it is not here"""
    folder = os.environ.get("PG_BIN")
    return shutil.which(name, path=folder) if folder else shutil.which(name)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pack(claims):
    return base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()


class Provider(http.server.BaseHTTPRequestHandler):
    """the provider's token door: the code it is given is the id token's claims, packed by browser()"""
    def do_POST(self):
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        answer = json.dumps({"access_token": "a", "id_token": "e30." + form["code"] + ".sig"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


def get(url, cookie=None):
    """one GET, redirects not followed -> (status, where it sends the browser, its cookies)"""
    at = urllib.parse.urlsplit(url)
    c = http.client.HTTPConnection(at.hostname, at.port, timeout=30)
    c.request("GET", at.path + ("?" + at.query if at.query else ""), headers={"Cookie": cookie} if cookie else {})
    r = c.getresponse()
    r.read()
    c.close()
    return r.status, r.getheader("Location") or "", "; ".join(v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie")


def browser(url, email="priya@example.com"):
    """what a person does in the browser at sign-in: open the brain's sign-in, say yes at the provider, and go back where the brain sends the browser"""
    origin = "http://" + urllib.parse.urlsplit(url).netloc
    status, provider, cookie = get(url)
    asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(provider).query))
    now = int(time.time())
    code = pack({"iss": "https://accounts.google.com", "aud": CLIENT, "sub": "sub-" + hashlib.sha256(email.encode()).hexdigest()[:16],
                 "email": email, "email_verified": True, "hd": "example.com", "nonce": asked.get("nonce"), "iat": now, "exp": now + 600})
    status, back, _ = get(origin + "/api/auth/callback/google?" + urllib.parse.urlencode({"state": asked.get("state", ""), "code": code}), cookie)
    if status not in (302, 303) or not back.startswith("http://127.0.0.1:"):
        raise SystemExit("the sign-in did not come back: %s %s" % (status, back))
    get(back)


class FreshBrain:
    def __init__(self):
        self.folder, self.started = os.path.realpath(tempfile.mkdtemp(prefix="fresh-brain-")), []
        try:
            self.start()
        except BaseException:
            self.close()
            raise

    def path(self, *names):
        return os.path.join(self.folder, *names)

    def run(self, *args, **kw):
        done = subprocess.run(args, capture_output=True, text=True, **kw)
        if done.returncode:
            raise RuntimeError("%s: %s" % (args[0], (done.stderr or done.stdout)[-2000:]))
        return done.stdout

    def background(self, log, *args, **kw):
        with open(self.path(log), "a") as f:
            self.started.append(subprocess.Popen(args, stdout=f, stderr=subprocess.STDOUT, **kw))
        return self.started[-1]

    def wait(self, port, process, log):
        for _ in range(300):
            if process.poll() is not None:
                break
            try:
                return socket.create_connection(("127.0.0.1", port), 0.2).close()
            except OSError:
                time.sleep(0.1)
        with open(self.path(log)) as f:
            raise RuntimeError("%s did not start: %s" % (log, f.read()[-2000:]))

    def start(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "BRAIN_", "VEXA_", "PKG_"))}
        env["LC_ALL"] = "C"                             # PostgreSQL on macOS starts only with a locale named
        db, api, self.door = free_port(), free_port(), http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=self.door.serve_forever, daemon=True).start()
        self.run(tool("initdb"), "-D", self.path("pg"), "-U", "owner", "-A", "trust", "-E", "UTF8", "--locale=C", env=env)
        postgres = self.background("postgres.log", tool("postgres"), "-D", self.path("pg"), "-p", str(db), "-k", "",
                                   "-c", "listen_addresses=127.0.0.1", env=env)
        self.wait(db, postgres, "postgres.log")
        psql = "%s -h 127.0.0.1 -p %d -U owner -X -q -v ON_ERROR_STOP=1" % (tool("psql"), db)
        for _ in range(100):                            # the port opens a moment before the server answers
            if subprocess.run(psql.split() + ["-d", "postgres", "-c", "SELECT 1"], capture_output=True, env=env).returncode == 0:
                break
            time.sleep(0.1)
        self.run(*psql.split(), "-d", "postgres", "-c", "CREATE DATABASE brain", env=env)
        self.run("bash", os.path.join(CORE, "sql", "create-database.sh"), "brain", env=dict(env, PSQL=psql, FIRST_OPERATOR_EMAIL=OPERATOR))
        self.operator = self.run(*psql.split(), "-d", "brain", "-A", "-t", "-c", "SELECT core_operator()", env=env).strip()
        os.mkdir(self.path("keys"))
        self.run(sys.executable, "-m", "core.api.request.caller_tokens", "keygen", self.path("keys"), env=dict(env, PYTHONPATH=BRAIN))
        for name, held in (("client_secret", "secret\n"), ("state.key", os.urandom(16).hex())):
            with open(self.path(name), "w") as f:
                f.write(held)
        self.origin = "http://127.0.0.1:%d" % api
        server = self.background("api.log", sys.executable, "-m", "core.api.server.app", env=dict(
            env, PYTHONPATH=BRAIN, BRAIN_DSN="host=127.0.0.1 port=%d dbname=brain user=core_app" % db, API_PORT=str(api), WEBAPP_PORT="0", PANEL_ORIGIN=self.origin,
            BRAIN_PUBKEY=self.path("keys", "signer.pub"), BRAIN_BUILD="fresh", BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_CLIENT_ID=CLIENT,
            BRAIN_GOOGLE_SECRET_FILE=self.path("client_secret"), BRAIN_GOOGLE_ALLOW=OPERATOR + ",priya@example.com,tom@example.com", BRAIN_GOOGLE_HD="example.com",
            BRAIN_GOOGLE_OPERATOR=OPERATOR, BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % self.door.server_port,
            BRAIN_SESSION_KEY_FILE=self.path("state.key"), BRAIN_SESSION_EPOCH="1"))
        self.wait(api, server, "api.log")

    def close(self):
        for process in reversed(self.started):
            process.terminate()
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if hasattr(self, "door"):
            self.door.shutdown()
            self.door.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)
