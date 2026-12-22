"""host_test.py · a web host is a package declaration: web.host:<hostname> =
{paths: {path: node id}}, landed on "all" by a setup that holds every id (core/sql/64-declarations.sql). The request's Host header
picks the map; a host no setup declared is not served (the edge's question answers 404, so it gets no certificate), and the panel's
own host never reads as a package's. Offline: declared() is a stand-in, no database.
  python3 core/api/host_test.py"""
import importlib.abc, importlib.machinery, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # as pub_cache_test.py: server.py loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")
from client import Checks
import server as S

C = Checks()
PAGE, IDX, DOC = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a2", "00000000-0000-0000-0000-0000000000a3"
DECL = {"web.host:docs.example.com": {"paths": {"/": PAGE, "/guide/index.html": IDX, "/a?x=1": DOC}},
        "web.host:brain.example.org": {"paths": {"/": PAGE}},
        "web.path:/": PAGE}
S.declared = lambda: DECL
S.PANEL_ORIGIN = "https://brain.example.org"


class Ask:
    def __init__(s): s.sent = None
    def send(s, status, body=None, **k): s.sent = status


def ask(host):
    a = Ask()
    try: S.W.host_ask(a, "GET", "/.well-known/vexa-host", {"domain": [host]})
    except S.Fail as f: return f.status
    return a.sent


def target(h, p, full=None):
    try: return S.host_target(h, p, full or p)
    except S.Fail as f: return f.status


h = S.web_host("docs.example.com")
C.add("a declared host reads its map", h == {"host": "docs.example.com", "paths": DECL["web.host:docs.example.com"]["paths"]}, h)
C.add("the edge's question: a declared host -> 200", ask("docs.example.com") == 200, ask("docs.example.com"))
C.add("the declared host serves its path's node", target(h, "/") == PAGE, target(h, "/"))
C.add("...a directory by its index.html", target(h, "/guide/") == IDX, target(h, "/guide/"))
C.add("...the full path (with its query) before the path", target(h, "/a", "/a?x=1") == DOC, target(h, "/a", "/a?x=1"))
C.add("...and a path not in its map answers 404", target(h, "/nope") == 404, target(h, "/nope"))
C.add("an undeclared host is no host: web_host is None", S.web_host("other.example.com") is None)
C.add("the edge's question: an undeclared host -> 404", ask("other.example.com") == 404, ask("other.example.com"))
C.add("the old operator record web:host:<host> is not read (no declaration, no host)", S.web_host("nohost.example.com") is None)
C.add("the panel's own host never reads as a package's, even if declared", S.web_host("brain.example.org") is None and ask("brain.example.org") == 404)
C.add("a host that is not lowercase DNS is none", S.web_host("Docs.example.com") is None and S.web_host("docs.example.com:443") is None
      and S.web_host("a" * 250 + ".com") is None)
C.done("host_test")
