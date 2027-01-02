"""A clock that a test moves. Being woken every few minutes, silence and the end of a key are tried by it without waiting for them."""

import threading
from datetime import datetime


class StandInClock:
    """Called, it says the time in seconds: the form of `now` everywhere."""

    def __init__(self, at="2030-01-01T09:00:00Z"):
        self.at = datetime.fromisoformat(at).timestamp()
        self.moved = threading.Condition()

    def __call__(self): return self.at

    def go_on(self, seconds):
        """Whatever waited so long comes back."""
        with self.moved:
            self.at += seconds
            self.moved.notify_all()
