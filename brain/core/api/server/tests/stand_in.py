"""Somebody who asks, and the server without a socket: who they are is given here, and all behind the addresses is a stand-in."""

import json
import unittest
from unittest import mock
from urllib.parse import parse_qs

from core.api.keys.encrypted import Key
from core.api.keys.token import Token
from core.api.request import outside, time_limit
from core.api.request.forms import Request
from core.api.server import answer, caller, request
from core.api.signin.forms import Login, Way
from core.api.signin.host import Host
from shared.stand.database import StandInDatabase
from shared.stand.people import id_of

NOW = 1_893_488_400                 # 2030-01-01T09:00:00Z
SETTINGS = {"panel_origin": "https://main.example", "confirm_origin": "https://confirm.example", "pages_host": None, "build": "a-build",
            "signin_services": ()}
HOSTS = {name: Host(name, "https://%s.example" % name, Key(bytes(32))) for name in ("main", "confirm")}


def login_of(name, again=False, by_code=False):
    way = Way("ours", "house", "https://house.example", name, "%s@example.test" % name.lower(), None)
    return Login("a-login", id_of(name), way, NOW - 60, again, by_code, "another" if by_code else None, NOW + 3600)


def key_of(kind, name=None):
    """What a key of this kind says. A program and a job act for a person, the agent beside the core for nobody."""
    acts_for = {"program": {"acts_for": id_of("Anna")}, "job": {"session": "s", "job": "j", "grant": "g", "model": {"name": "a-small-model"}}}
    return Token("a-key", kind, id_of(name) if name else None, NOW + 3600, **acts_for.get(kind, {}))


class Server(unittest.TestCase):
    def setUp(self):
        self.login = self.token = None
        self.database = StandInDatabase()
        self.enterContext(mock.patch.object(outside, "_in_use", outside.Outside(database=self.database, clock=lambda: NOW, chance=bytes, settings=SETTINGS)))
        self.enterContext(mock.patch.dict(caller.HOSTS, HOSTS))
        self.enterContext(mock.patch.object(caller, "account_of_login", lambda host, request: self.login))
        self.enterContext(mock.patch.object(caller, "check_token", lambda text: self.token))
        self.enterContext(mock.patch.object(caller.admit, "person_still_there", lambda host, token: True))
        self.enterContext(mock.patch.object(caller, "signed_in_again", lambda login: login.again and not login.by_code))
        self.enterContext(mock.patch.object(time_limit, "STOPPING", False))

    def ask(self, method, address, body=None, headers=None, site="main", inside=True, host=None):
        """-> (status, what the answer says)"""
        path, _, query = address.partition("?")
        headers = {**({"authorization": "Bearer made-up"} if self.token else {}), **(headers or {})}
        asked = Request("0123456789abcdef", site, method, host or site + ".example", path, parse_qs(query), headers, {}, b"", "192.0.2.1", inside)
        content = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        _, given = request.handle(asked, lambda most, file: content)
        reply = answer.reply(asked, given)
        return reply.status, json.loads(reply.body) if dict(reply.headers).get("Content-Type") == "application/json" else reply.body.decode()
