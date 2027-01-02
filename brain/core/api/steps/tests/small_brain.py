"""A Brain of a few invented Nodes in memory, for the tests of this folder: what the doors of nodes, connections and the database answer."""

import contextlib
import copy
import datetime
import json
from unittest import mock

from core.api.connections import ask, grant
from core.api.nodes import find, read
from core.api.nodes import write as nodes
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.steps import alike, ask_service, inputs, write
from core.api.steps import map as mapped
from shared.stand.database import StandInDatabase


def id_of(n): return "00000000-0000-4000-8000-%012d" % n


WORKS, ANNA, OTHER, RUN = id_of(1), id_of(2), id_of(3), id_of(9)        # the Account of the Automation, a person, somebody else
GRANT = id_of(5)
SETTINGS = {"linked_nodes": 5000, "request_pieces": 20, "mapping_items": 500}
NOW = datetime.datetime(2030, 1, 31, 9, 0, tzinfo=datetime.timezone.utc)


class SmallBrain:
    def __init__(self):
        self.nodes, self.names, self.writes, self.grant = {}, {}, [], None
        self.hidden = set()                         # (who reads, or for whom; the Node): they do not see it
        self.database = StandInDatabase(core_answer_of=[None])      # nothing was written under this number yet
        self.asked, self.service = [], []           # what a service was asked, and what it will answer, one after the other

    def add(self, n, body, by=WORKS, **more):
        self.nodes[id_of(n)] = {"id": id_of(n), "kind": body["kind"], "rev": 1, "by": by, "owner": by, "body": body, "may_change": True, "may_share": True,
                                "trusted": False, "facts": [], "links": [], "rights": [], **more}
        return id_of(n)

    def get_node(self, caller, node, wants=None):
        if node not in self.nodes or (caller.acts_for or caller.account, node) in self.hidden: raise Refusal(404, "not_found")
        return copy.deepcopy(self.nodes[node])

    def get_node_by_name(self, caller, key, within=None, wants=None):
        if key not in self.names: raise Refusal(404, "not_found")
        return self.get_node(caller, self.names[key])

    def get_nodes(self, caller, ids, wants=None):
        return {"nodes": [self.get_node(caller, one) for one in ids if one in self.nodes], "missing": [i for i in ids if i not in self.nodes], "unread": []}

    def find(self, caller, kind=None, where=None, fields=None, after=None, most=50):
        """Only by its name: so a Connection is found."""
        return {"nodes": [node for node in self.nodes.values() if node["kind"] == kind and node["body"].get("name") == where["args"][1]]}

    def ask(self, caller, connection, name, inputs, number=None):
        self.asked.append((caller, name, inputs, number))
        return self.service.pop(0)

    def text(self, node): return json.dumps(self.nodes[node]["body"])

    def write(self, caller, ops, request=None, try_only=False, sent=None, first=None, last=None):
        if first: first(self)
        self.writes.append((caller, ops, request))
        return {"results": [{"id": op.get("id") or id_of(100 + i)} for i, op in enumerate(ops)]}

    def answers(self, **told):
        """Nothing but this is answered from now on: {function: its rows, or what gives them}."""
        self.database.told = told

    def execute(self, sql, values=()): return self.database.own_connection().execute(sql, values).fetchall()

    @contextlib.contextmanager
    def as_caller(self, caller): yield self

    @contextlib.contextmanager
    def in_place(self):
        with contextlib.ExitStack() as all_of_it:
            doors = [(read, "get_node", self.get_node), (read, "get_node_by_name", self.get_node_by_name), (read, "get_nodes", self.get_nodes),
                     (find, "find", self.find), (nodes, "write", self.write), (grant, "grant_of", lambda *_: self.grant), (ask, "ask", self.ask)]
            doors += [(module, "as_caller", self.as_caller) for module in (alike, ask_service, inputs, mapped, write)]
            for module, name, own in doors:
                all_of_it.enter_context(mock.patch.object(module, name, own))
            yield self


def a_grant(**more): return {"id": GRANT, "state": "active", "automation": WORKS, "calls": ["read"], **more}


def automation(**more):
    return {"caller": Caller(WORKS, "automation", automation={"automation": RUN}), "through": {"kind": "Automation", "id": RUN, "rev": 1, "package": None,
            "group": id_of(7)}, "gather": None, "work": "run/1", "need_run": None, "before_write": None, "place": None, "save_place": None, **more}


def tool():
    return dict(automation(), caller=Caller(ANNA, "browser", group=id_of(7)), gather=[], told=[],
                through={"kind": "Tool", "id": id_of(8), "rev": 1, "package": id_of(6), "package_name": "places", "group": id_of(7)})


def so_far(**more):
    return {"inputs": {}, "node": None, "rev": None, "record": None, "prev": None, "fact": None, "fact_from": None, "trigger": None, "caller": ANNA, "each": None,
            "answer": None, "steps": {}, "failure": None, "made": [], "now": NOW, "settings": SETTINGS, **more}
