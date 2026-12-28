"""Work that failed waits before it is tried again: `first` seconds, then twice as long each time, `most` at the longest.

One Backoff a kind of work, in this process; a key is one piece of it. At most `bound` keys are held: when full, a new failure waits the
longest, unrecorded, so a flood of failures never pushes out the waits already counted."""

import threading
import time


class Backoff:
    def __init__(self, first, most, bound=20000):
        self.first, self.most, self.bound = first, most, bound
        self.lock = threading.Lock()
        self.keys: dict = {}            # key -> (not before, on the monotonic clock; the seconds last waited; the failures one after another)

    def ready(self, key):
        """whether the key may be tried now"""
        with self.lock:
            hit = self.keys.get(key)
            return not hit or time.monotonic() >= hit[0]

    def failed(self, key):
        """one more failure of the key -> the seconds it now waits, and the failures one after another"""
        with self.lock:
            _, waited, n = self.keys.get(key, (0, 0, 0))
            wait = min(self.most, waited * 2 or self.first)
            if key in self.keys or len(self.keys) < self.bound: self.keys[key] = (time.monotonic() + wait, wait, n + 1)
            else: wait = self.most
            return wait, n + 1

    def waiting(self):
        """the keys that may not be tried yet; the others are forgotten"""
        with self.lock:
            now = time.monotonic()
            for k in [k for k, v in self.keys.items() if v[0] <= now]: del self.keys[k]
            return list(self.keys)

    def passed(self, key):
        """the key worked: it waits no more"""
        with self.lock: self.keys.pop(key, None)

    def only(self, keys):
        """forget every key not in `keys`: the work that is still there"""
        with self.lock:
            for k in set(self.keys) - set(keys): del self.keys[k]
