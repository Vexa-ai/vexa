"""What stands outside, for real: the database, other services, the internet. start.py puts it into request/outside.py; tests put in stand-ins."""

import http.client
import os
import socket
import ssl
import time
import urllib.request

from core.api.request import outside, pool
from shared import postgres


def real(settings, keys) -> outside.Outside:
    """What a running Brain is made with."""
    service = Service()
    return outside.Outside(
        database=Database(settings["dsn"], settings["listen_dsn"] or settings["dsn"], settings["pool_max"]),
        broker=service, sign_in=service, web=Web(), clock=time.time, chance=os.urandom, settings=settings, keys=keys)


class Database:
    """The pool is all this process takes of the database, but for the few connections of its own: the listener's and the leader's."""

    def __init__(self, dsn, straight, most):
        self.straight = straight        # past a pooler: LISTEN and a lock belong to one connection
        self.pool = pool.Pool(lambda seconds: _connect(dsn, seconds), most)

    def connection(self, seconds): return self.pool.connection(seconds)

    def own_connection(self): return _connect(self.straight)


def _connect(address, seconds=5):
    """The rules of access are planned once for each connection and not at every question. Who acts is said anew in each write, so a kept plan never
    carries an Account. One that waits says nothing for hours: so it asks the other end whether it is there, and breaks after half a minute without an answer."""
    return postgres.connect(address, keeps=True, connect_timeout=max(1, min(5, int(seconds))), keepalives=1, keepalives_idle=10, keepalives_interval=5, keepalives_count=4, tcp_user_timeout=30_000)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


class Service:
    """HTTP straight to the address of a service: no proxy of the environment, and a redirect is an error like any other status."""

    def __init__(self): self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def open(self, request, timeout): return self._opener.open(request, timeout=timeout)


class Web:
    def addresses(self, host): return sorted({str(found[4][0]) for found in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})

    def get(self, address, host, target, headers, seconds, hold):
        class Pinned(http.client.HTTPSConnection):
            """To the address that was judged, while the certificate is checked for the name. Each socket is handed over before anything is waited
            for on it, so whoever counts the time can shut it in the middle of the handshake too."""
            def connect(self):
                raw = socket.create_connection((address, 443), seconds)
                hold(raw)
                self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host, do_handshake_on_connect=False)
                hold(self.sock)         # the first one is empty from now on
                self.sock.do_handshake()
        connection = Pinned("[%s]" % host if ":" in host else host, 443, timeout=seconds)
        connection.request("GET", target, headers=dict(headers))
        answer = connection.getresponse()
        return answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer
