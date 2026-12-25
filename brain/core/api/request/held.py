"""Sockets the server leaves open after their request's thread returns, for a stream; whoever keeps one closes it."""

SOCKETS: set = set()       # sockets the server leaves open when their request's thread returns; whoever keeps one closes it


def keep(sock): SOCKETS.add(sock)


def kept(sock):
    """True once for a kept socket: the server asks before it would close it"""
    if sock not in SOCKETS: return False
    SOCKETS.discard(sock); return True
