"""A stand-in browser. The stand-in brain is shared by more than this folder: doubles/brain.py."""


class FakeBrowser:
    """Keeps every address it was asked to show; `follow` is what the person then does with it"""

    def __init__(self, follow=None):
        self.follow, self.opened = follow, []

    def open(self, address):
        self.opened.append(address)
        if self.follow:
            self.follow(address)
