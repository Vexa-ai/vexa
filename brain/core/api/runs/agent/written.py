"""When there is something to ask: each of the agent's queues is read again only after a record of a kind it waits for was written.

The change listener names every record that changed. `Written` asks once what kinds those records are, in the person's own sight, and each
queue has a `Look` that says whether one of its kinds was among them since its last look that found nothing. A record can also come into
sight with nothing written on it (a right given on the folder it is in), so every queue is read once in SLOW_S whatever was named. While the
listener is down nothing names a change, and each queue is read at every turn.
"""
import threading
import time

ANY = object()   # any kind may have been written; a record without a kind is named as None, and no queue waits for one
SLOW_S = 60.0   # a queue is read at least this often
NAMED_MAX = 1000   # records named and not yet looked at; past it their kinds are not asked, and every queue is read


class Written:
    """One person's changed records. `changes` is the core's: subscribe(fn), up() and kinds(person, ids)."""
    def __init__(self, changes, person):
        self.changes, self.person = changes, person
        self.lock, self.named, self.every = threading.Lock(), set(), True   # held for a moment only: the listener takes it
        self.asking = threading.Lock()   # held while the kinds are asked, so that no queue looks before the answer is in
        self.turn, self.last = 0, {}   # the turn a kind was last named in; under ANY, one in which any kind may have been
        changes.subscribe(self.on_nodes)

    def on_nodes(self, nodes):
        """on the listener's thread, so it only keeps the ids; None: any record may have changed"""
        with self.lock:
            if nodes is None or len(self.named) + len(nodes) > NAMED_MAX:
                self.named, self.every = set(), True
            elif not self.every:
                self.named.update(nodes)

    def read(self):
        """what was named since the last call, by kind -> the turn"""
        with self.asking:
            with self.lock:
                named, every = self.named, self.every
                self.named, self.every = set(), False
            if named or every:
                self.turn += 1
                try:
                    kinds = [ANY] if every else self.changes.kinds(self.person, list(named))
                except Exception:
                    kinds = [ANY]   # not known
                self.last.update(dict.fromkeys(kinds, self.turn))
            return self.turn

    def since(self, turn, kinds):
        return any(self.last.get(kind, 0) > turn for kind in (ANY, *kinds))


class Look:
    """One queue's own place in what was written."""
    def __init__(self, written, *kinds):
        self.written, self.kinds = written, kinds
        self.turn, self.at = None, 0.0

    def due(self):
        """Is there reason to read the queue now? Until done() is called there is: a read that failed, or left something, is made again."""
        self.now = self.written.read()
        due = (self.turn is None or not self.written.changes.up() or time.monotonic() - self.at >= SLOW_S
               or self.written.since(self.turn, self.kinds))
        if due:
            self.turn = None
        return due

    def done(self, *kinds):
        """The queue was read and nothing in it can go on by itself: quiet until one of its kinds is written (kinds: these, from now on)."""
        self.kinds = kinds or self.kinds
        self.turn, self.at = self.now, time.monotonic()
