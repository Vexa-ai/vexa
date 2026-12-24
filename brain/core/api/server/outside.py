"""The real services behind core/api/ports.py: HTTP to the deployment's own services, the open web, Postgres."""

import http.client
import socket
import ssl
import urllib.request

import psycopg
from psycopg_pool import ConnectionPool

from core.api import ports


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


class Door:
    """HTTP straight to a service's address: a proxy of the environment is not used, a redirect is an error like any other status"""
    def __init__(self): self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    def open(self, request, timeout): return self._opener.open(request, timeout=timeout)


class OpenWeb:
    def addresses(self, host): return sorted({str(x[4][0]) for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})

    def get(self, address, host, target, headers, timeout, sockets):
        class Pinned(http.client.HTTPSConnection):
            def connect(self):
                raw = socket.create_connection((address, 443), timeout); sockets.append(raw)
                self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        c = Pinned("[%s]" % host if ":" in host else host, 443, timeout=timeout)
        c.request("GET", target, headers=dict(headers))
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r


class Database:
    def pool(self, dsn, least, most, options, made): return ConnectionPool(dsn, min_size=least, max_size=most, open=True, kwargs=options, configure=made)
    def connect(self, dsn, **options): return psycopg.connect(dsn, autocommit=True, **options)


def real():
    """what a deployment runs with"""
    door = Door()
    return ports.Wired(broker=door, sign_in=door, open_web=OpenWeb(), database=Database())
