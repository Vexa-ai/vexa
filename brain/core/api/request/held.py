"""Requests that go on after their thread has returned: a socket kept for a stream, and an answer that another thread gives later."""

SOCKETS: set = set()       # sockets the server leaves open when their request's thread returns; whoever keeps one closes it


def keep(sock): SOCKETS.add(sock)


def kept(sock):
    """True once for a kept socket: the server asks before it would close it"""
    if sock not in SOCKETS: return False
    SOCKETS.discard(sock); return True
