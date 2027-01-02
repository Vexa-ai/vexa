"""A small Brain in memory, beside the stand-in of the Broker, to which a test gives the answers. Every name, service and key is made up.

Rights are tried with the database, and what the Broker judges is tried there. Only what this folder stands on is refused here as there: an erase asks no
service, the Grants of somebody whose Account is shut are told to nobody else, the Broker sees and writes only where it was let in, and `$name` stands for a
new Node only in the fields nodes/ knows.
"""

import itertools
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.api.connections import (ask, behind_node, broker, broker_right, broker_stream, connect, described, disconnect, ending, events, grant,
                                  list as listed, live, model, prove)
from core.api.keys.encrypted import Key
from core.api.keys.our_keys import Keys
from core.api.keys.sign import SigningKey
from core.api.nodes.write import IDS
from core.api.request import outside
from core.api.request.forms import BROKER, WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from shared.stand.database import StandInDatabase
from shared.stand.service import StandInBroker

FOLDER = (ask, behind_node, broker, broker_right, broker_stream, connect, described, disconnect, ending, events, grant,
          listed, live, model, prove)
NOW = 1_900_000_000
ANNA, BORIS, NOTES, CALENDAR, KEYED, TEAM, MEETING = ("00000000-0000-4000-8000-0000000000%02d" % number for number in range(1, 8))
SETTINGS = {"grant_days": 365, "connect_minutes": 10, "key_gone_minutes": 2, "right_asked_every_seconds": 15, "words_read_every_seconds": 3,
            "words_reads_a_minute": 150, "words_reads_a_minute_person": 25,
            "streams_at_once": 4, "files_at_once": 2, "follow_at_once": 4, "stream_longest_seconds": 60, "model_month_most_cents": 100000, "paying_key": None,
            "models": [{"id": "example-model", "name": "An example", "says": "For most work", "window": 1000000, "answer": 4096, "effort": "medium",
                        "prices": [{"in": 300, "out": 1500}], "search": 1}]}
SIGN_IN = "https://signin.example/authorize"                  # where the made-up calendar asks a person
# What the Broker answers, in the form `by_hand` of its contract
SEEN = {"status": "ok", "kind": "key", "id": KEYED, "title": "A shop", "host": "shop.example", "address": "https://shop.example", "warning": "", "why": "to see orders",
        "key_hint": "From its page.", "key_in": "a header", "headers": {}, "calls": [{"path": "/orders", "args": [], "reads": "orders"}], "checked": True, "replaces": None,
        "hash": "5b" * 32}
CONSENT = {"label": "Notes.", "web": "May search.", "chat": "May talk.", "chat_tools": "May read.", "for_all": "It pays for all.", "detail": "Paid by this key.", "web_most": {"example-model": 320}}
SAVED = {"version": "one.1", "purpose": "chat", "limits": {"unit": 5, "month": 9}, "stands_still": False, "for_all": False}
CONNECTED = {"status": "connected", "title": "A shop"}
ENDED = {"status": "disconnected", "rid": KEYED}
DECLARED = {"account.grant:calendar": {"connection": "calendar", "automation": NOTES, "days": 90, "calls": ["events.list"], "gets": ["your meetings"]}}


def by_hand(account=ANNA): return Caller(account, "browser", fresh=True)


def at(seconds): return datetime.fromtimestamp(NOW + seconds, timezone.utc)


class Brain(StandInDatabase):
    """nodes: {id: {kind, body, owner, by, wrote: who wrote each of its versions, None for one that was cleared, trusted, may_change, ended, facts, links, tied}}. `links` are [(src, kind, until)] onto the Node: who may read it. `tied` are
    [(the other end, kind, way, by)]. shut: the Accounts that are being erased. groups: those of whoever asks who they are.
    A write that fails leaves everything as it was."""

    def __init__(self):
        super().__init__()
        self.kept, self.number = ({}, {}, set()), itertools.count(100)
        self.shut, self.groups = set(), []
        self.whose, self.stand = ANNA, {}   # in whose own Group a Node stands, and those that stand with somebody else
        self.says_no = set()                # (Account, act, Node): a question to which the database says no
        self.hidden = set()                 # (Account, Node): the Right to see it was taken back
        self.cost = 0                       # what the answers of a model cost, as the job has it
        self.over = False                   # the job is taken back while the model is at its answer

    nodes, places, used = (property(lambda self, which=which: self.kept[which]) for which in range(3))
    caller = property(lambda self: self.acted[-1])

    def put(self, id, kind, owner=WORKER, trusted=True, **body):
        self.nodes[id] = {"id": id, "kind": kind, "owner": owner, "by": owner, "wrote": [owner], "trusted": trusted, "may_change": True, "may_share": True, "ended": False,
                          "body": {"kind": kind, **body}, "facts": [], "links": []}

    def grants(self, **named):
        for node in self.nodes.values():
            body, kinds = node["body"], {fact["body"].get(word) for fact in node["facts"] for word in ("kind", "state")}
            if node["kind"] != "Grant" or node["ended"] or kinds & {"revoked", "expired"} or datetime.fromisoformat(body["expires"]) <= at(self.passed): continue
            row = {"account": body["person"], "automation": body["automation"], "connection": body["connection"]}
            if row["account"] in self.shut and self.caller.through != "erase": continue
            if all(value in (None, row[name]) for name, value in named.items()):
                yield {"id": node["id"], **row, "active": "active" in kinds, "until": datetime.fromisoformat(body["expires"])}

    def core_living_grants(self, automation=None, connection=None, account=None, after=None, most=100):
        if self.caller.through == "browser" and account != self.caller.account: raise Refusal(404, "not_found")
        return [*self.grants(automation=automation, connection=connection, account=account)]

    def core_end_grants(self, connection):
        if self.caller.through not in ("browser", "confirm", "machine", "erase"): raise Refusal(403, "not_allowed")
        mine = self.caller.account
        lived = len([*self.grants(account=mine, connection=connection)])
        for node in self.nodes.values():
            if node["kind"] == "Grant" and node["owner"] == mine and connection in (None, node["body"]["connection"]): node["ended"] = True
        return [lived]

    def core_use_once(self, key, until):
        first = key not in self.used
        self.used.add(key); return [first]

    def core_let_broker_read(self, node, until=None): self._at(node)["links"].append((BROKER, "see", until)); return [None]

    def core_broker_reads_no_more(self, connection, only_tried=False):
        links = self._at(connection)["links"]
        links[:] = [link for link in links if link[0] != BROKER or only_tried and link[2] is None]; return [None]

    def core_broker_reads(self, connection): return [(BROKER, "see", None) in self._at(connection)["links"]]

    def core_may(self, act, what, to=None):
        """`decide` is for the owner here; everything else anybody may who has a key that does something, unless a test says no."""
        no = self.caller.through in ("erase", "signin", "nobody", "agent") or (self.caller.account, act, what) in self.says_no
        return ["a made-up why not" if no or act == "decide" and self.nodes[what]["owner"] != self.caller.account else "yes"]

    def core_gets_live(self): return [self.caller.through != "site"]

    def core_must(self, act, what, to=None):
        if self.core_may(act, what, to) != ["yes"]: raise Refusal(403, "not_allowed")
        return [None]

    def core_sign_in_first(self, act):
        if not self.caller.fresh: raise Refusal(403, "sign_in_again")
        return [None]

    def core_place_of(self, reader, what, source=None, node=None):
        return [{"value": self.places[source, node], "at": at(0)}] if (source, node) in self.places else []

    def core_save_place(self, reader, what, source, node, value): self.places[source, node] = value; return [None]

    def core_whose_own(self, nodes): return [{"node": id, "person": self._stands_with(id)} for id in nodes if id in self.nodes]

    def select_node(self, ids, person, automation):
        """Of these, those that stand in this person's own Group and that this Automation alone ever wrote."""
        return [{"id": id} for id in ids if id in self.nodes and set(self.nodes[id]["wrote"]) == {automation} and self._stands_with(id) == person == self.caller.account]

    def select_link(self, node, kind, automation, of_kind, field, _, most):
        """What this Automation tied to that Node."""
        tied = [self.nodes[id] for id, called, way, by in self.nodes[node].get("tied", ()) if (called, way, by) == (kind, "in", automation)]
        return [{"id": one["id"]} for one in tied if of_kind in (None, one["kind"]) and (field is None or field in one["body"])][:most]

    def core_ask_model(self, session, answered=False):
        if self.over and answered: raise Refusal(401, "sign_in")
        return [True]

    def core_add_cost(self, job, micro_usd): self.cost += micro_usd; return [None]

    # ---- in place of the doors of nodes/

    def get_node(self, caller, id, wants=None):
        node = self.nodes.get(id)
        if not node or not self._let_in(caller, node): raise Refusal(404, "not_found")
        links = [{"id": other, "kind": kind, "way": way, "by": by} for other, kind, way, by in node.get("tied", ())]
        return {**node, "links": links}

    def get_nodes(self, caller, ids, wants=None): return {"nodes": [self.get_node(caller, id) for id in ids if id in self.nodes]}

    def find(self, caller, kind, where=None, ended=False, **more):
        nodes = [self.get_node(caller, id) for id, node in reversed(self.nodes.items()) if node["kind"] == kind and (ended or not node["ended"])]
        if where:
            field, value = where["args"][0]["args"][0].removeprefix("record."), where["args"][1]
            nodes = [node for node in nodes if node["body"].get(field) == value]
        return {"nodes": nodes}

    def write(self, caller, ops, first=None, last=None, **more):
        with as_caller(caller) as base:
            if first: first(base)
            results, named = [], {}
            for op in ops:
                op = {field: named.get(value, value) if field in IDS else value for field, value in op.items()}
                if any(isinstance(value, str) and value.startswith("$") for value in op.values()): raise Refusal(400, "invalid")
                if op["op"] == "make":
                    id = "00000000-0000-4000-8000-%012d" % next(self.number)
                    self.put(id, op["body"]["kind"], caller.account, **{field: value for field, value in op["body"].items() if field != "kind"})
                    if "as" in op: named["$" + op["as"]] = id
                elif op["op"] == "link":
                    self._at(op["src"]).setdefault("tied", []).append((op["dst"], op["kind"], "out", caller.account))
                elif op["op"] == "unlink":
                    tied = self._at(op["src"]).get("tied", [])
                    gone = [one for one in tied if one[:3] == (op["dst"], op["kind"], "out")]
                    if not gone: raise Refusal(404, "not_found")
                    for one in gone: tied.remove(one)
                    id = op["dst"]
                elif op["op"] == "add_fact":
                    if op["node"] not in self.nodes or not self._let_in(caller, self.nodes[op["node"]]): raise Refusal(404, "not_found")
                    facts, id = self._at(op["node"])["facts"], "a-fact"
                    if any(fact["body"].get("event_id") == op["body"].get("event_id") is not None for fact in facts): raise Refusal(409, "taken")
                    facts.append({"by": caller.account, "for": caller.acts_for, "body": op["body"], "source": op["source"]})
                results.append({"id": id} if op["op"] != "link" else {})
            if last: last(base, results)
            return {"results": results}

    def who_am_i(self, caller): return {"groups": [{"id": id, "body": None, "name": "A team", "for_work": True} for id in self.groups]}

    def _let_in(self, caller, node):
        """The Broker sees what it was let read, and writes there. The Worker sees no Group."""
        if (caller.account, node["id"]) in self.hidden: return False
        if caller.account == WORKER: return node["kind"] != "Group"
        if caller.account != BROKER: return True
        return any(src == BROKER for src, _, _ in node["links"])

    def _stands_with(self, id):
        """In whose own Group it stands. None: in that of several people."""
        return self.stand.get(id, self.whose)

    def _at(self, id):
        return self.nodes.setdefault(id, {"id": id, "kind": "Account", "owner": id, "by": id, "trusted": True, "may_change": False, "may_share": False, "ended": False,
                                          "body": {"kind": "Account"}, "facts": [], "links": []})


class Connections(unittest.TestCase):
    """What every test of this folder begins with: a calendar that a Package brought, and a service Anna described herself."""

    def setUp(self):
        self.now, self.brain, self.broker = NOW, Brain(), StandInBroker()
        self.brain.passed = 0
        self.brain.put(CALENDAR, "Connection", name="calendar", title="A calendar", host="calendar.example", auth="person", calls={"events.list": {}},
                       sign_in={"authorize": SIGN_IN})
        self.brain.nodes[CALENDAR]["links"].append((BROKER, "see", None))              # as its Package gives it
        self.brain.put(KEYED, "Connection", ANNA, service="A shop", host="shop.example", key_in="bearer", calls={"orders": {}})
        self.random = itertools.count(1)
        outside.use(outside.Outside(database=self.brain, broker=self.broker, clock=lambda: self.now, settings={"broker_address": "https://broker.example"},
                                    chance=lambda size: next(self.random).to_bytes(size, "big"),
                                    keys=Keys(encrypting=Key(bytes(32)), signing=SigningKey(Ed25519PrivateKey.generate()),
                                              broker_person=b"p" * 32)))
        brain = self.brain
        for name, instead in {"write": brain.write, "get_node": brain.get_node, "value_of": SETTINGS.get}.items():
            for module in FOLDER:
                if hasattr(module, name): self.enterContext(mock.patch.object(module, name, instead))
        self.enterContext(mock.patch.object(listed, "find", brain.find))
        self.enterContext(mock.patch("core.api.nodes.find.find", brain.find))
        self.enterContext(mock.patch("core.api.nodes.read.get_node", brain.get_node))
        self.enterContext(mock.patch("core.api.nodes.read.get_nodes", brain.get_nodes))
        self.enterContext(mock.patch("core.api.nodes.in_force.declared", lambda: DECLARED))
        self.enterContext(mock.patch("core.api.nodes.link_kinds.number_of", lambda name: name))
        self.enterContext(mock.patch("core.api.nodes.whoami.who_am_i", brain.who_am_i))
        self.enterContext(mock.patch.object(broker_right, "people", lambda eyes, **more: {"people": [{"id": ANNA}, {"id": BORIS}]}))
        listed.NOTED.kept.clear()

    def later(self, seconds):
        self.now += seconds
        self.brain.passed += seconds

    def refused(self, why, function, *what):
        with self.assertRaises(Refusal) as said: function(*what)
        self.assertEqual(said.exception.why, why)
        return said.exception

    def granted(self, account=ANNA):
        """This person connected the calendar, and the Broker has the key. -> the id of the Grant"""
        given = grant.give(by_hand(account), CALENDAR, connect.start(by_hand(account), CALENDAR)["until"])
        self.brain.nodes[given["id"]]["facts"].append({"by": BROKER, "for": None, "body": {"kind": "grant", "state": "active"}, "source": "broker"})
        return given["id"]

    def who_reads(self, id):
        """the Broker, until when, and the Groups it was shared with"""
        node = self.brain.nodes[id]
        return {**{src: until for src, _, until in node["links"]}, **{group: None for group, kind, way, _ in node.get("tied", ()) if (kind, way) == ("lies_in", "out")}}


def tomorrow(): return described.as_text(at(0) + timedelta(days=1))
