"""Keys that hold until a moment of their own, in this process: a state or a code used once, a session ended here, an answer kept a while.

A replica knows only its own. What must hold on every replica is written in the database as well, and these keep only what this process
has seen. At most `most` keys are held: when full, the keys whose moment has passed go first; when every key is still live, a new one is
not taken, and `add` says so (the caller refuses rather than forget another's key)."""

import threading
import time


class Expiring:
    def __init__(self, most=20000):
        self.most = most
        self.lock = threading.Lock()
        self.until: dict = {}           # key -> (the moment it ends, on time.time(); its value)
        self.full_until = 0.0           # full of live keys: the first of their ends; no pass over them before it

    def add(self, key, until, value=True):
        """holds key until `until` -> True when it was not held already and there was room"""
        with self.lock:
            now = time.time()
            if self._live(key, now): return False
            if len(self.until) >= self.most:
                if now < self.full_until: return False
                for k in [k for k, (t, _) in self.until.items() if t <= now]: del self.until[k]
                if len(self.until) >= self.most: self.full_until = min(t for t, _ in self.until.values()); return False
            self.until[key] = (until, value); self.full_until = min(self.full_until, until)
            return True

    def put(self, key, until, value=True):
        """holds key until `until` with `value`, whether it was held or not -> False only when there is no room"""
        self.drop(key)
        return self.add(key, until, value)

    def get(self, key, default=None):
        """the value of a key still held, or default"""
        with self.lock:
            hit = self._live(key, time.time())
            return hit[1] if hit else default

    def drop(self, key):
        with self.lock: self.until.pop(key, None)

    def __contains__(self, key): return self.get(key, None) is not None

    def _live(self, key, now):
        hit = self.until.get(key)
        if hit and hit[0] <= now: del self.until[key]; return None
        return hit
