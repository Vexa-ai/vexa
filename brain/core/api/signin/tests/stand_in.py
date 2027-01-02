"""A Brain in memory for the tests of this folder: what the doors of core/sql/access keep about signing in, one service to sign in with, a
clock that is set by hand. It decides nothing about Rights: that the database does is tried with the database.
"""

import base64
import collections
import contextlib
import datetime
import itertools
import json
import types
import unittest
import urllib.parse
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.api.keys.encrypted import Key
from core.api.keys.our_keys import Keys
from core.api.keys.sign import SigningKey
from core.api.nodes import settings
from core.api.request import a_minute, outside
from core.api.request.forms import Request
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.signin import admit, login, round_trip
from core.api.signin.forms import Proved
from core.api.signin.host import Host
from core.api.signin.provider import Service
from shared.stand.database import StandInDatabase

NOW = 1_900_000_000
MAIN, CONFIRM = (Host(name, "https://%s.example" % name, Key(bytes(32))) for name in ("main", "confirm"))     # even with the same key
SERVICE = Service("house", "House", ("https://house.example",), "https://house.example/authorize", "https://house.example/token", "brain", "secret",
                  trusted=True, domain_claim="domain")
OTHER = Service("other", "Other", ("https://other.example",), "https://other.example/authorize", "https://other.example/token", "brain", "secret")
USUAL = {"sign_in_services": None, "own_people": ["anna@ours.example"], "own_domains": ["ours.example"], "let_in": "nobody", "invited": [],
         "login_days": 30, "login_longest_days": 90, "sign_in_again": True, "signed_in_again_minutes": 10, "connect_minutes": 10, "code_minutes": 5, "link_minutes": 10, "sign_ins_a_minute": 5,
         "new_accounts_a_minute": 30, "codes_a_minute": 20, "codes_in_all_a_minute": 300, "code_tries_a_minute": 10,
         "program_addresses": ["https://assistant.example/back"], "program_key_minutes": 60, "program_unused_days": 30, "program_longest_days": 90,
         "program_pages_a_minute": 30, "program_pages_in_all_a_minute": 300}

Behind = collections.namedtuple("Behind", "account way ended")


class Kept:
    """What a write changes. When it fails, all of it is as before."""

    def __init__(self):
        self.behind = {}            # the key of a way in -> [account, way]
        self.given = []             # Accounts that got what Packages give everybody
        self.ended = set()          # Accounts, and hashes of logins and keys
        self.used = set()
        self.codes = {}             # the key of a code -> {"said", "approved", "account", "used"}
        self.programs = {}          # (person, key of the program) -> [its Account, name, given, the key of the way in it goes with]
        self.writes_in = {}         # the Account of a program -> the Group its person chose
        self.waits = set()          # addresses that something waits for
        self.facts = []             # (account, what)
        self.proved = {}            # an address -> the Account that proved it first
        self.signed = set()


class Database(StandInDatabase):
    """What the doors of core/sql/access answer. person: how the last one who came is shown."""

    def __init__(self):
        super().__init__(core_access=[{"id": None, "may_change": True, "may_share": True}])
        self.kept, self.away, self.first_keeper, self.number, self.person, self.program_goes = Kept(), False, None, itertools.count(1), {}, 2

    def connection(self, seconds):
        if self.away: raise Refusal(503, "busy")
        return super().connection(seconds)

    def new_id(self): return "00000000-0000-0000-0000-%012d" % (1000 + next(self.number))

    def core_settings_seen(self, at=None, only_key=None): return [*self.settings.items()]

    def core_account_behind(self, key, before=None):
        found = self.kept.behind.get(key)
        return [Behind(found[0], found[1], found[0] in self.kept.ended)] if found else []

    def core_make_person(self, key, way, before):
        kept = self.kept
        known = key in kept.behind and kept.behind[key][0] not in kept.ended
        kept.behind[key] = [kept.behind[key][0] if known else before or self.new_id(), way]
        return [kept.behind[key][0]]

    def core_ways_in(self, account, program):
        kept, since = self.kept, datetime.datetime.fromtimestamp(NOW, datetime.UTC)
        by = [way for (person, _), (its, _, _, way) in kept.programs.items() if person == account and its == program and its not in kept.ended]
        return [{"key": key, "way": way, "since": since} for key, (whose, way) in kept.behind.items()
                if whose == account and whose not in kept.ended and (program is None or key in by)]

    def core_sign_in_first(self, act):
        if not self.acted[-1].fresh: raise Refusal(403, "sign_in_again")
        return [None]

    def core_add_signin(self, key, way):
        self.kept.behind[key] = [self.acted[-1].account, way]; return [None]

    def core_end_signin(self, account, key):
        kept = self.kept
        if account != self.acted[-1].account or kept.behind.get(key, [None])[0] != account: raise Refusal(404, "not_found")
        if [whose for whose, _ in kept.behind.values()].count(account) == 1: raise Refusal(409, "last_way")
        del kept.behind[key]
        kept.ended |= {its for its, _, _, way in kept.programs.values() if way == key}; return [None]

    def core_waits_at(self, address): return [address in self.kept.waits or address == self.first_keeper]

    def core_came_for(self, address, account):
        whose = self.kept.proved.get(address)
        still = any(its == whose and way["address"] == address for its, way in self.kept.behind.values())          # they come in by it, so it stays theirs
        if whose not in (None, account, *self.kept.ended) and still: raise Refusal(409, "taken")
        self.kept.proved[address] = account
        self.kept.waits.discard(address)
        return [None]

    def core_account_at(self, address): return [self.kept.proved.get(address)]

    def core_first_keeper(self, account, address): return [address == self.first_keeper]

    def core_keys(self): return [("program", self.program_goes)]

    def core_is_guest(self, account): return [all(way["brought"] for whose, way in self.kept.behind.values() if whose == account)]

    def core_give_new_account(self, account):
        self.kept.given.append(account); return [{"key": None, "node": None, "said": "given"}]

    def core_use_once(self, key, until):
        first = key not in self.kept.used
        self.kept.used.add(key); return [first]

    def core_was_used(self, key): return [key in self.kept.used]

    def core_end_login(self, key, until): self.kept.ended.add(key); return [None]

    def core_login_ended(self, key, account): return [key in self.kept.ended or account in self.kept.ended]

    def core_save_code(self, key, until, said):
        self.kept.codes[key] = {"said": said, "approved": False, "account": None, "used": False}; return [True]

    def core_look_at_code(self, key): return [self.kept.codes[key]] if key in self.kept.codes else []

    def core_approve_code(self, key, account, said=None):
        code = self.kept.codes[key]
        first = not code["approved"]
        if first: code.update(approved=True, account=account, said=said)
        return [first]

    def core_use_code(self, key):
        code = self.kept.codes[key]
        first, code["used"] = not code["used"], True
        return [code] if first else []

    def core_note_login(self, account, what): self.kept.facts.append((account, what)); return [len(self.kept.facts)]

    def core_let_program(self, account, program_key, name, home, given, way_key):
        was = self.kept.programs.get((account, program_key))
        its = was[0] if was and was[0] not in self.kept.ended else self.new_id()
        self.kept.programs[account, program_key] = [its, name, given, way_key]
        self.kept.facts.append((account, {"did": "program_let_in", "program": its, "name": name, "home": home}))
        return [its]

    def core_program_works_in(self, account, program, group): self.kept.writes_in[program] = group; return [None]

    def core_end_program(self, account, program):
        if self.acted[-1].through != "browser": raise Refusal(403, "not_allowed")
        self.kept.ended.add(program); return [None]

    def core_note_signed(self, content, signer):
        if content["hash"] in self.kept.signed: raise Refusal(409, "taken")
        self.kept.signed.add(content["hash"]); return [1]

    def core_addresses_of(self, people):
        """The newest Fact of each that says one."""
        said = {account: what["address"] for account, what in self.kept.facts if what["did"] == "address_proved"}
        return [{"account": account, "address": said[account]} for account in people if account in said]


class AtTheService:
    """The one address of the service that is asked. `says` is what it would say of whoever stands before it now."""

    def __init__(self): self.says, self.nonce = {}, None

    @contextlib.contextmanager
    def open(self, request, timeout):
        said = {"iss": "https://house.example", "aud": "brain", "exp": NOW + 10 ** 7, "nonce": self.nonce, "email_verified": True, **self.says}
        part = base64.urlsafe_b64encode(json.dumps(said).encode()).rstrip(b"=").decode()
        yield types.SimpleNamespace(read=lambda most: json.dumps({"id_token": "head.%s.sign" % part}).encode())


class SignIn(unittest.TestCase):
    """What every test of this folder begins with."""

    def setUp(self):
        self.now, self.database, self.service = NOW, Database(), AtTheService()
        self.database.settings = dict(USUAL)
        self.person = self.database.person
        self.enterContext(mock.patch("core.api.nodes.write.write", self.write))
        self.enterContext(mock.patch("core.api.nodes.read.get_node", lambda caller, id, wants: {"id": id, "rev": 1, "body": self.person}))
        self.random = itertools.count(1)
        self.own_key = Ed25519PrivateKey.generate()
        self.machine = {"signin_services": (SERVICE, OTHER), "own_keys": {}}
        outside.use(outside.Outside(database=self.database, sign_in=self.service, clock=lambda: self.now, settings=self.machine,
                                    chance=lambda size: next(self.random).to_bytes(size, "big"), keys=Keys(signing=SigningKey(Ed25519PrivateKey.generate()))))
        self.later(0)
        a_minute.COUNTED.clear()

    def write(self, caller, ops, last=None, **more):
        """In place of nodes/write: only how a person is shown is kept, and what must stand in the same write is asked."""
        for op in ops: self.person.update(op.get("change", {}).get("fields", {}))
        with as_caller(caller) as base:
            if last: last(base, [])
        return {"results": [{} for _ in ops]}

    def later(self, seconds):
        """Time goes on, and what this process kept for some seconds is forgotten."""
        self.now += seconds
        settings.forget()
        for memory in (login.ENDED, admit.WAYS): memory.kept.clear()

    def goes(self, came): return login.account_of_login(MAIN, request(cookies=came.cookies)) is not None

    def set(self, **changed): self.database.settings.update(changed); self.later(0)

    def refused(self, why, function, *what):
        with self.assertRaises(Refusal) as said: function(*what)
        self.assertEqual(said.exception.why, why)
        return said.exception

    def proved(self, address="anna@ours.example", **other):
        said = {"service": "house", "issuer": "https://house.example", "subject": address, "address": address, "trusted": True,
                "domain": address.split("@")[1], "name": None, "picture": None, "again": True, "at": self.now, "why": "signin", "to": "/", "keep": {},
                "asked_by": None}
        return Proved(**{**said, **other})

    def goes_and_comes_back(self, says, **back):
        """The whole way: they leave, sign in there, and the browser brings back what it was given."""
        sent = round_trip.send_to(MAIN, "house", {"why": "signin", "to": "/", **back})
        asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(sent.to).query))
        self.service.nonce, self.service.says = asked["nonce"], {"iat": self.now, **says}
        return request("GET", {"state": asked["state"], "code": "code"}, sent.cookies)


def request(method="GET", query=None, cookies=(), form=None, host=MAIN, **headers):
    """As it comes from a browser of this host. `cookies`: as an answer set them."""
    held = dict(cookie.split(";")[0].split("=", 1) for cookie in cookies)
    if method != "GET": headers = {"origin": host.origin, "sec-fetch-site": "same-origin", **headers}
    return Request("1", host.name, method, host.origin[8:], "/", {name: [value] for name, value in (query or {}).items()}, headers, held,
                   urllib.parse.urlencode(form or {}, doseq=True).encode(), "192.0.2.1", False)
