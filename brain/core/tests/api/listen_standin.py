"""listen_standin.py · the one test stand-in of the change listener (core/api/records/listener.py): the module (S.listen: dsn, ensure, L) and
its Listener, driven by the test's own hands (tick: a tick that named nodes; bump: the tool counter moved). Every test that stands in
for S.listen takes it from here, so a change to the change listener's interface breaks here, loudly, and once: at import the stand-in is checked
against listener.py's source (read with ast, so no psycopg is needed) both ways, by name and by argument count:
  * every public function, class and lowercase name of the module (and L) is on the stand-in module;
  * every public method of listener.Listener is on the stand-in Listener, and every attribute its __init__ sets is on an instance;
  * the stand-in adds no public method of its own beyond DRIVE (a fake must not invent interface the core does not have).
Not core code: no rule lives here.
  import listen_standin; S.listen = listen_standin.standin()        # S.listen.L is the stand-in Listener the test drives"""
import ast, os, threading, types

LISTEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "api", "records", "listener.py")
DRIVE = ("tick", "bump")      # the test's hands: what listener.py's own thread does (_wake, _tools), not interface the core calls
EXTRA = ("held",)             # the stand-in's own state: the lock got on alone()'s session while the listener is down


def _nargs(f):
    return len(f.args.args) + len(f.args.kwonlyargs) + bool(f.args.vararg) + bool(f.args.kwarg)


def _real():
    """(module names -> arg count or None, Listener methods -> arg count, Listener.__init__ attributes) from listener.py's source"""
    tree = ast.parse(open(LISTEN).read(), LISTEN)
    mod, meths, attrs = {}, {}, set()
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("_"): mod[n.name] = _nargs(n)
        elif isinstance(n, ast.ClassDef) and not n.name.startswith("_"):
            mod[n.name] = None
            if n.name != "Listener": continue
            for f in n.body:
                if not isinstance(f, ast.FunctionDef): continue
                if not f.name.startswith("_"): meths[f.name] = _nargs(f)
                if f.name == "__init__":
                    for a in ast.walk(f):
                        if isinstance(a, ast.Attribute) and isinstance(a.ctx, ast.Store) and isinstance(a.value, ast.Name) \
                                and a.value.id == f.args.args[0].arg and not a.attr.startswith("_"):
                            attrs.add(a.attr)
        elif isinstance(n, ast.Assign):
            for t in n.targets:   # the process's state (L); ALL_CAPS names are configuration, read by listener.py itself
                if isinstance(t, ast.Name) and not t.id.startswith("_") and (t.id == "L" or not t.id.isupper()): mod[t.id] = None
    return mod, meths, attrs


class Listener:
    """the stand-in of listener.Listener: up and the leader by default; alone() as W3 (the lock on the listener's session, up or
    down: held says whether alone()'s own session got it while down)"""
    def __init__(s, dsn=""):
        s.dsn, s.lk = dsn, threading.Lock()
        s.by_node, s.every = {}, set()
        s.up, s.conn, s.last_error = True, None, None
        s.counts = {"ticks": 0, "changed": 0, "wakes": 0, "connects": 0, "failures": 0, "tool_moves": 0, "drained": 0, "drain_failures": 0}
        s.tools_ver, s.tool_subs, s.tools_fn = 0, [], False
        s.leader, s.held = True, True
        s.pid, s.tag, s.pooled = None, "standin", None      # F: the session's pin and whether it was found pooled (never, here)
        s.fill_fn, s.filled = False, False
        s.drain_fn = False                                   # step 98: the stand-in never drains the search queue
        s.seq_fn = False                                     # the stand-in never numbers the change stream
        s.by_pos, s.doc_fn = False, False                    # nor reads the stream by place, nor fills the search table
        s.fills = None                                       # nor asks whether the fills have ended
        s.search_queue = None
        s.tool_lookup = None                                 # the stand-in never looks at the tools
        s.conn_lk = threading.Lock()
        s.worker_ok = False
        s.node_subs = []
        s.last_ok, s.schema = 0.0, None

    def register(s, nodes):
        w = types.SimpleNamespace(ev=threading.Event(), nodes=tuple(nodes) if nodes else None)
        with s.lk:
            if w.nodes is None: s.every.add(id(w)); s.by_node.setdefault(None, {})[id(w)] = w
            else:
                for n in w.nodes: s.by_node.setdefault(n, {})[id(w)] = w
        return w

    def unregister(s, w):
        with s.lk:
            for ws in s.by_node.values(): ws.pop(id(w), None)
            s.every.discard(id(w))

    def subscribe_nodes(s, fn):
        with s.lk:
            if fn not in s.node_subs: s.node_subs.append(fn)

    def subscribe_tools(s, fn):
        with s.lk:
            if fn not in s.tool_subs: s.tool_subs.append(fn)

    def alone(s): return s.leader if s.up else s.held

    def run(s): pass

    def start(s): return s

    # ---- the test's hands (DRIVE) ------------------------------------------------------------------------------------------
    def tick(s, nodes):
        """a tick that named these nodes (None: "any"): the waiters on them woken, then every node subscriber told"""
        with s.lk:
            ws = list(s.by_node.get(None, {}).values())
            for n in (nodes if nodes is not None else [k for k in s.by_node if k is not None]): ws += list(s.by_node.get(n, {}).values())
            subs = list(s.node_subs)
        for w in ws: w.ev.set()
        for fn in subs: fn(nodes)

    def bump(s):
        """the tool counter moved: every tool subscriber told"""
        with s.lk: s.tools_ver += 1; subs = list(s.tool_subs)
        for fn in subs: fn()


class Waiter:
    """listen.Waiter's shape (the stand-in's register returns one of these fields)"""
    __slots__ = ("ev", "nodes")
    def __init__(s, nodes): s.ev, s.nodes = threading.Event(), nodes


def standin(L=None):
    """a stand-in of the listen module: dsn() as listen.dsn (a string), ensure(dsn) answers the module's L, as listen.ensure"""
    m = types.SimpleNamespace(Listener=Listener, Waiter=Waiter, L=L if L is not None else Listener())
    m.dsn = lambda: "standin"
    m.ensure = lambda dsn: m.L
    return m


def check():
    """the stand-in against listener.py, both ways; an AssertionError names every difference"""
    mod, meths, attrs = _real()
    m, l, bad = standin(), Listener(), []
    for name, n in sorted(mod.items()):
        if not hasattr(m, name): bad.append("module: listen.%s is not on the stand-in" % name)
        elif n is not None and callable(getattr(m, name)) and getattr(m, name).__code__.co_argcount != n:
            bad.append("module: listen.%s takes %d argument(s), the stand-in %d" % (name, n, getattr(m, name).__code__.co_argcount))
    mine = {k: v for k, v in vars(Listener).items() if callable(v) and not k.startswith("_")}
    for name, n in sorted(meths.items()):
        if name not in mine: bad.append("Listener.%s is not on the stand-in" % name)
        elif mine[name].__code__.co_argcount != n: bad.append("Listener.%s takes %d argument(s), the stand-in %d" % (name, n, mine[name].__code__.co_argcount))
    for name in sorted(set(mine) - set(meths) - set(DRIVE)): bad.append("the stand-in's Listener.%s is not in listener.Listener (nor DRIVE)" % name)
    for name in sorted(attrs - set(vars(l))): bad.append("Listener().%s (set in listener.Listener.__init__) is not on the stand-in" % name)
    assert not bad, "core/tests/api/listen_standin.py no longer matches core/api/records/listener.py:\n  " + "\n  ".join(bad)


check()
