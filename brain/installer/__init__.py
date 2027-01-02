"""Puts Packages into a Brain."""


class Refused(Exception):
    """No, and nothing was written, but for `no_answer`: then nobody knows. `reason` is one word, `why` a plain sentence, `where` a file and its
    line, or the Node it is about. `answer`: what the Brain would change, when that is why it says no."""

    def __init__(self, reason, why, where=None, answer=None):
        super().__init__("%s: %s" % (where, why) if where else why)
        self.reason, self.why, self.where, self.answer = reason, why, where, answer
