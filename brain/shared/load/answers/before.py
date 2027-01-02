"""How is a Brain of version 1.6 asked the same?   Each question of today is put into the words of before, and its answer into those of today.

All that is known of the words of before stands here, and how such a Brain is started in older.py. Both go when the move goes."""
import json
import os
import urllib.parse

from shared import postgres

from answers.world import ORDERS
from asked import ask

INCLUDED = "body,facts,links,grants"


class Before:
    """`keys`: {name: its key}, made by older.py. The same functions as Today has."""

    def __init__(self, people, keys): self.people, self.key_of = people, keys

    def ask(self, who, method, path, body=None):
        where, _, query = path.partition("?")
        query = {name: value for name, value in urllib.parse.parse_qsl(query)}
        key = self.key_of.get(who)
        if where == "/v1/batch":
            status, answer = ask(method, where, batch(body), key)
            return status, {"results": answer["results"]} if status == 200 else answer
        if method != "GET":
            raise ValueError("%s %s has no words of before" % (method, where))
        said = question(where, query)
        status, answer = ask("GET", where + ("?" + urllib.parse.urlencode(said) if said else ""), key=key)
        return status, answer_of(answer) if status == 200 else answer

    def rows(self, sql):
        with postgres.connect(os.environ["OLDER_DSN"]) as c:
            return c.execute(sql).fetchall()

    def accounts(self, people):
        """Whoever comes writes their own Node. The first Keeper is there from the start."""
        for name, id in people.items():
            status, answer = ask("POST", "/v1/node", {"id": id, "body": {"kind": "Person", "name": name.title()}}, self.key_of[name])
            if status not in (200, 201):
                raise RuntimeError("%s could not come in: %s %s" % (name, status, answer))
        # what lists of a Kind may be ordered by had to be said by whoever kept the Brain
        ask("POST", "/v1/node", {"key": "type:Task", "body": {"kind": "Type", "name": "Task", "label": "Task", "fields": {}, "links": [],
                                                              "list_orders": list(ORDERS)}}, self.key_of["keeper"])
        return self.people

    @staticmethod
    def join(owner, member, group):
        """The owner lends the Right to change the Group, the person joins, the owner takes it back."""
        member_, group_ = "{%s}" % member, "{%s}" % group
        lend = {"src": member_, "dst": group_, "kind": "change"}
        steps = [(member, {"op": "link", "src": member_, "dst": group_, "kind": "member"})]
        if owner != member:
            steps = [(owner, {"op": "link", **lend}), *steps, (owner, {"op": "unlink", **lend})]
        return [*steps, (member, {"op": "link", "src": group_, "dst": member_, "kind": "see"})]


# ---- Questions

def question(where, query):
    """The arguments of an address, by the names they had."""
    more = {new: query[old] for old, new in (("after", "cursor"), ("most", "lim"), ("fields", "fields"), ("depth", "depth"), ("node", "node"), ("kind", "kind"),
                                              ("way", "dir"), ("in", "in"), ("words", "q"), ("right_of", "held_by"), ("ids", "ids"), ("field", "field"), ("group", "group"))
            if old in query}
    if where.startswith("/v1/node"):
        return {**more, "include": INCLUDED} if "/rev/" not in where else {}
    if query.get("ended") == "true":
        more["ended"] = "1"
    if "where" in query:
        more["where"] = json.dumps(condition(json.loads(query["where"])))
    if "right_of" in query:
        more["held"] = "see"
    order = query.get("order", "new")
    if order not in ("new", "-new"):
        more["order"] = {"changed": "at"}.get(order.lstrip("-"), order.lstrip("-"))
    if order.startswith("-"):
        more["desc"] = "0"
    return more


def condition(said):
    """{"op", "args": [{"op": "get", "args": [path]}, value]} was {"path", "op", "value"}."""
    for both in ("all", "any"):
        if both in said:
            return {both: [condition(one) for one in said[both]]}
    where, *value = said["args"]
    return {"path": where["args"][0], "op": said["op"], **({"value": value[0]} if value else {})}


def batch(body):
    said = {"ops": [operation(op) for op in body["ops"]]}
    if "request" in body: said["request_id"] = body["request"]
    if "try_only" in body: said["dry_run"] = body["try_only"]
    return said


def operation(op):
    op = {name: value[1:] if isinstance(value, str) and value.startswith("$") else value for name, value in op.items()}      # $name was name
    kind = op.pop("op")
    if kind == "make": return {"op": "node", **op}
    if kind == "add_fact": return {"op": "fact", **op}
    if kind == "end": return {"op": "end", "id": op["id"], "reason": "obsolete"}
    if kind == "bring_back": return {"op": "unend", "id": op["id"], "reason": "restored"}
    if kind == "edit":
        change = op.pop("change")
        if "body" in change: return {"op": "edit", **op, "body": change["body"]}
        return {"op": "edit", **op, **({"set": change["fields"]} if "fields" in change else {}), **({"unset": change["without"]} if "without" in change else {})}
    return {"op": kind, **op}


# ---- Answers

def answer_of(answer):
    if "results" in answer:
        return {"nodes": [node(one) for one in answer["results"]], **({"next": answer["cursor"]} if answer.get("cursor") else {})}
    if "nodes" in answer and "missing" in answer:
        return {"nodes": [node(one) for one in answer["nodes"]], "missing": answer["missing"]}
    return node(answer) if "can_change" in answer else {**answer, "body": as_a_record(answer["body"])} if "body" in answer else answer


def as_a_record(body):
    """A text that says a record was given as it was written, and today it is given as the record."""
    try: return json.loads(body)
    except (TypeError, ValueError): return body


def node(said):
    """A Node as it is given today, as far as both can say it."""
    body = as_a_record(said.get("body"))
    if body is not None: said = {**said, "body": body}
    renamed = {"kind": body.get("kind", "") if isinstance(body, dict) else "", "may_change": said.get("can_change")}
    kept = {name: said[name] for name in ("id", "rev", "by", "body", "facts", "path", "ended") if said.get(name) is not None}
    links = {"links": [{"id": link["id"], "kind": link["kind"], "way": link["dir"]} for link in said["links"]]} if said.get("links") else {}
    return {**renamed, **kept, **links}
