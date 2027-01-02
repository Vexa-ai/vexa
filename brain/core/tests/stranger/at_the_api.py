"""Somebody without any Right tries every address, and gets nothing, not even that the Node is there.

Each address of `shared/contracts/api/addresses.json` is asked with Anna's Node and once more with one that never was. A stranger must not see the difference:
the same status, the same words. And nothing of hers may stand in any answer."""

import json
import re
import unittest
import uuid
from urllib.parse import quote

from core.tests import brain

ADDRESSES = json.loads((brain.ROOT / "shared/contracts/api/addresses.json").read_text())["addresses"]
SECRET, NAME = "The heron stands on Tuesday", "herons:tuesday"          # what is written in Anna's Node, and its name
NOWHERE, NO_NAME = str(uuid.UUID(int=0xdead)), "nothing:here-it-is"      # as long as the others: an answer that repeats what was asked is then as long too
A_CALL = "words"                             # what a Connection is asked, where an address names it. With any other sign in it the address would not be found at all
NOT_SIGNED_IN = (303, 401, 403, 404)        # 303: a page sends whoever is not signed in there first
# what is asked behind the question mark, for the addresses that take a Node there. {node} and {name} stand for hers
QUESTIONS = {
    "/v1/nodes": ("ids={node}", "key={name}", "key={name}&or_none=true"), "/v1/find": ("in={node}", "right_of={node}", "words=heron"),
    "/v1/walk": ("node={node}&kind=in", "node={node}&kind=in&way=in", "node={node}&kind=see"),
    "/v1/tally": ("where=" + quote('{"kind": "Note", "within": "{node}"}', safe="{}"),), "/v1/changes": ("nodes={node}",), "/v1/setting": ("at={node}",),
    "/v1/runs": ("automation={node}",), "/v1/people": ("ids={node}", "group={node}"),
    "/api/auth/signins": ("", "account={node}"), "/api/auth/programs": ("", "program={node}")}
# what is sent, for those that take a Node in the body
BODIES = {
    ("PUT", "/v1/node/{id}"): ({"rev": 1, "change": {"fields": {"title": "Mine"}}}, {"rev": 99, "change": {"fields": {"title": "Mine"}}}),
    ("POST", "/v1/node"): ({"body": {"kind": "Note"}, "key": "{name}", "in": "{node}"}, {"body": {"kind": "Note"}, "in": "{node}"}),
    ("POST", "/v1/link"): tuple({"src": "{me}", "dst": "{node}", "kind": kind} for kind in ("see", "change", "keep", "in", "at_most_see"))
    + ({"src": "{node}", "dst": "{me}", "kind": "owned_by"}, {"src": "{node}", "dst": "{node}", "kind": "lies_in"}),
    ("DELETE", "/v1/link"): ({"src": "{anna}", "dst": "{node}", "kind": "change"},),
    ("POST", "/v1/fact"): ({"node": "{node}", "body": {"said": "yes"}, "source": "person"},),
    ("POST", "/v1/batch"): tuple({"ops": [op], "try_only": only} for only in (False, True) for op in (
        {"op": "end", "id": "{node}"}, {"op": "bring_back", "id": "{node}"}, {"op": "invite", "group": "{node}", "who": "eve@example.test", "gives": "keep"},
        {"op": "add_name", "node": "{node}", "key": "mine"}, {"op": "leave", "group": "{node}"},
        {"op": "accept", "node": "{node}"}, {"op": "decline", "node": "{node}"},
        {"op": "invite", "group": "{node}", "who": "eve@example.test"})),
    ("PUT", "/v1/bytes/{id}"): (b"mine",), ("POST", "/v1/bytes"): (b"mine",),
    ("POST", "/v1/setting"): ({"key": "file_bytes", "value": 1, "at": "{node}"}, {"key": "file_bytes", "value": 1, "for": "{node}"}),
    ("POST", "/v1/runs"): ({"run": "{node}"}, {"automation": "{node}", "on": True, "group": "{node}"}),
    ("POST", "/v1/tool"): ({"name": "{name}", "inputs": {"node": "{node}"}},),
    ("POST", "/v1/install"): ({"in_force": ["{name}"], "group": "{node}"},),
    ("DELETE", "/api/auth/signins"): ({"way": "{node}"},), ("POST", "/api/auth/programs"): ({"program": "{node}", "group": "{node}"},),
    ("POST", "/api/connections/{id}/ask/{name}"): ({"inputs": {}, "number": NOWHERE},)}


class AtTheApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.here = cls.enterClassContext(brain.whole("stranger"))
        cls.anna = cls.here.sign_in("Anna")
        made = cls.anna.write({"op": "make", "body": {"kind": "Note", "title": SECRET, "text": SECRET}, "key": NAME})
        if made.status != 200: raise AssertionError(made)
        cls.node = made.body["results"][0]["id"]

    def test_somebody_who_is_signed_in(self): self.tries(self.here.sign_in("Eve"))

    def test_nobody(self): self.tries(self.here.nobody)

    def test_a_key_that_is_made_up(self):
        for line in ADDRESSES:
            if line["site"] != "main" or "anyone" in line["who"]: continue
            for method in line["methods"]:
                with self.subTest(method=method, path=line["path"]):
                    answer = self.here.nobody.ask(method, filled(line["path"], self.node, A_CALL, self), Authorization="Bearer made-up")
                    self.assertIn(answer.status, (404,) if line.get("inside") else NOT_SIGNED_IN)

    def test_what_is_only_for_the_inside(self):
        for line in ADDRESSES:
            if line["site"] == "main" and line.get("inside"):
                for method in line["methods"]:
                    with self.subTest(line["path"]): self.assertEqual(self.anna.ask(method, line["path"], {} if method == "POST" else None).status, 404)

    def test_anna_herself_is_answered(self):
        """Else all of the above would hold because nothing works."""
        self.assertIn(SECRET, self.anna.reads(self.node).body["body"]["text"])
        self.assertEqual([one["id"] for one in self.anna.ask("GET", "/v1/find?words=heron").body["nodes"]], [self.node])
        self.assertEqual(self.anna.reads(self.node).body["rev"], 1)          # and nobody has changed it meanwhile

    def tries(self, who):
        came = 0
        for line in ADDRESSES:
            for method in line["methods"]:
                for question in QUESTIONS.get(line["path"], ("",)):
                    for body in BODIES.get((method, line["path"]), (None if method == "GET" else {},)):
                        came += 1
                        with self.subTest(who=who.name, method=method, path=line["path"], question=question, body=body): self.one(who, line, method, question, body)
        self.assertGreater(came, len(ADDRESSES))

    def one(self, who, line, method, question, body):
        if line["path"] == "/api/auth/signout": return                       # it would end the login all the others are tried with
        hers = self.asked(who, line, method, question, body, self.node, NAME)
        self.assertLess(hers[0], 500)
        if any(place in line["path"] + question + str(body) for place in ("{id}", "{node}", "{name}", "{page}", "{file}")):
            self.assertEqual(hers, self.asked(who, line, method, question, body, NOWHERE, NO_NAME))
        if who.account is None and "anyone" not in line["who"]: self.assertIn(hers[0], NOT_SIGNED_IN)

    def asked(self, who, line, method, question, body, node, name):
        """(status, the answer), with what differs from one answer to the next taken out."""
        path = filled(line["path"].replace("{name}", A_CALL), node, name, self) + ("?" + filled(question, node, name, self) if question else "")
        if isinstance(body, dict): body = json.loads(filled(json.dumps(body), node, name, self, who))
        answer = who.ask(method, path, body, site="pages" if line["site"] in ("page", "published") else line["site"])
        said = answer.body.decode(errors="replace") if isinstance(answer.body, bytes) else json.dumps(answer.body, sort_keys=True)
        self.assertNotIn(SECRET, said)
        if self.node not in path + str(body): self.assertNotIn(self.node, said)
        return answer.status, re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}|[A-Za-z0-9_-]{40,}|\d[\d:.T+-]+Z?|" + "|".join((NAME, NO_NAME)), "?", said)


def filled(text, node, name, test, who=None):
    for what, value in (("{id}", node), ("{node}", node), ("{name}", name), ("{anna}", test.anna.account), ("{me}", (who and who.account) or NOWHERE), ("{rev}", "1"),
                        ("{service}", "house"), ("{page}", name), ("{file}", name)):
        text = text.replace(what, value)
    return text


if __name__ == "__main__": unittest.main()
