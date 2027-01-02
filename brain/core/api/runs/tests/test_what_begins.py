"""What begins: for the right person alone, by the Broker's word alone, and never lost."""

import unittest
from collections import namedtuple
from unittest import mock

from core.api.request.forms import BROKER
from core.api.request.refusal import Refusal
from core.api.runs import changed, claim, queue as runs, seen, started_by
from core.api.runs.load import Automation
from core.api.runs.tests.stand_in import NOW, use

ON_EVENT = {"on": "fact", "fact_kind": "hook", "kind": "Connection"}
NOTES = Automation("notes", 3, {"run_as": "worker-of-notes", "trigger": ON_EVENT, "steps": []}, "group", "collection", None, "notes")
GRANT = {"id": "grant", "account": "anna", "state": "active", "automation": "worker-of-notes"}
A_KEEPER = object()         # who calls, handed on and never looked at


class ForWhom(unittest.TestCase):
    def ask(self, whose, grant):
        """These persons have a living Grant and the Node for their own."""
        use(core_grants_for=[{"account": person} for person in whose])
        answers = {"side_effect": grant} if isinstance(grant, Exception) else {"return_value": grant}
        with mock.patch.object(claim, "connection_of", return_value="calendar"), mock.patch.object(claim, "grant_of", **answers):
            return claim.for_whom(NOTES, "node", "calendar")

    def test_only_the_one_whose_own_it_is_and_who_lets_it(self):
        self.assertEqual(self.ask(["anna"], GRANT), GRANT)
        self.assertIsNone(self.ask(["anna", "ben"], GRANT))
        self.assertIsNone(self.ask([], GRANT))
        self.assertIsNone(self.ask(["anna"], None))
        self.assertIsNone(self.ask(["anna"], {**GRANT, "state": "waiting"}))
        self.assertIsNone(self.ask(["anna"], {**GRANT, "automation": "another"}))

    def test_where_the_person_sees_no_connection_its_keepers_hear_why(self):
        with mock.patch.object(claim, "put_aside") as told:
            self.assertIsNone(self.ask(["anna"], None))             # she gave none: that is her choice, and nobody is told
            told.assert_not_called()
            self.assertIsNone(self.ask(["anna"], Refusal(404, "not_found")))
            told.assert_called_once_with(NOTES, "connection_unseen")

    def test_that_nobody_could_say_is_no_no(self):
        with self.assertRaises(Refusal): self.ask(["anna"], Refusal(503, "busy"))


class Begins(unittest.TestCase):
    def test_an_event_is_only_what_the_broker_brought(self):
        change = started_by.Change(7, 70, "node", {"kind": "hook"}, "broker:calendar", BROKER, NOW)
        with mock.patch.object(started_by, "get_node", return_value={"kind": "Connection"}), \
             mock.patch.object(started_by, "_collections_of", return_value=[{"id": "collection"}]):
            self.assertEqual(started_by.started_by(change, NOTES)["event"], 70)
            self.assertIsNone(started_by.started_by(change._replace(by="anna"), NOTES))
            self.assertIsNone(started_by.started_by(change._replace(source="calendar"), NOTES))

    def test_what_it_wrote_for_a_person_starts_the_others_of_its_package_and_not_itself(self):
        """They act as one Account, so who wrote it does not tell them apart; what caused it does."""
        by_grant = NOTES._replace(body={**NOTES.body, "trigger": {"on": "create", "kind": "Meeting", "grant": "calendar"}})
        made = started_by.Change(7, 70, "node", {"op": "node.create", "rev": 1, "cause": {"automation": "notes"}}, "core", "worker-of-notes", NOW)
        with mock.patch.object(started_by, "for_whom", return_value=GRANT), mock.patch.object(started_by, "get_node", return_value={"kind": "Meeting"}):
            self.assertIsNone(started_by.started_by(made, by_grant))
            self.assertEqual(started_by.started_by(made, by_grant._replace(id="others"))["person"], "anna")

    def test_a_write_is_read_in_the_one_group_where_its_node_stands(self):
        """Without a Group nobody who works by itself recalls anything, so nothing would begin; and what did not fit into one answer is asked for again."""
        stands = {"a": "here", "b": None, "c": "there"}         # of b it may not hear where it stands
        def heads(caller, ids, wants):
            self.assertIsNone(caller.group)
            return {"nodes": [{"id": ids[0], "stands_in": stands[ids[0]]}], "unread": ids[1:]}
        def news(caller, after, upto, nodes):
            return [started_by.Change(n, n, node, {"op": "node.create"}, source, "anna", NOW) for node in nodes for n, source in ((caller.group, "core"), (caller.group, "notes"))]
        with mock.patch.object(changed, "get_nodes", side_effect=heads), mock.patch.object(changed, "_read", side_effect=news):
            told = changed._writes(NOTES, ["a", "b", "c"], 7, 9)
        self.assertEqual([(change.node, change.number, change.source) for change in told], [("a", "here", "core"), ("b", "group", "core"), ("c", "there", "core")])

    def test_a_change_of_a_field_is_read_as_the_run_will_work(self):
        on_change = NOTES._replace(body={**NOTES.body, "trigger": {"on": "change", "kind": "Meeting", "field": "stage"}})
        by_grant = on_change._replace(body={**NOTES.body, "trigger": {**on_change.body["trigger"], "grant": "calendar"}})
        asked = []
        def text(caller, node, rev):
            asked.append((caller.group, caller.grant))
            return {"stage": "over" if rev == 2 else "on"}
        with mock.patch.object(started_by, "for_whom", return_value=GRANT), mock.patch.object(started_by, "in_scope", return_value=True), \
             mock.patch.object(started_by, "get_node", return_value={"kind": "Meeting", "stands_in": "here"}), mock.patch.object(started_by, "text_at", side_effect=text):
            self.assertEqual(started_by.meets(on_change, on_change.triggers[0], "node", 2), (True, None))
            self.assertEqual(started_by.meets(by_grant, by_grant.triggers[0], "node", 2), (True, "anna"))
            self.assertEqual(started_by.meets(on_change, on_change.triggers[0], "node", 4), (False, None))
        self.assertEqual(asked[0], ("here", None))
        self.assertEqual(asked[2][1], "grant")

    def test_the_place_is_kept_only_when_all_is_queued(self):
        """Else a process that stops here would lose what the change calls for."""
        # The last line says that there is more, but that is past what is read now.
        news = [started_by.Change(8, 80, "node", {}, "notes", "anna", NOW),
                {**dict.fromkeys(("id", "node", "body", "source", "by", "at")), "number": 8, "more": True, "lost": False}]
        start = {"chain": {"by": "anna"}, "order": "node"}
        with mock.patch.object(changed, "automations", return_value=[NOTES]), mock.patch.object(changed, "started_by", return_value=start), \
             mock.patch.object(changed.link_kinds, "names"), \
             mock.patch.object(runs.settings, "value_of", return_value=10), \
             mock.patch.object(runs, "queue_run", side_effect=Refusal(503, "busy")) as queue:
            database = use(core_places_behind=[], core_place_of=[{"value": {"pos": 7}}], core_changes=news, core_save_place=[None])
            with self.assertRaises(Refusal): changed.read_on()
            self.assertEqual(database.was_asked("core_save_place"), [])
            queue.side_effect = None
            changed.read_on()
            self.assertEqual(database.was_asked("core_save_place")[0]["value"], {"pos": 8})

    def test_one_group_with_too_many_waiting_is_late_and_loses_nothing(self):
        """Others go on past it. What it called for is queued later, each once and in its order."""
        others = NOTES._replace(id="others", group="another")
        places, queued, room = {None: {"pos": 7}}, [], {"group": 1, "another": 9}

        def queue(automation, cause, order, start, result):
            if (automation, cause) in queued: return False
            if not room[start["share"]]: raise Refusal(429, "limit", what="runs_waiting_group_most")
            room[start["share"]] -= 1
            return not queued.append((automation, cause))

        def save(reader, what, source, node, value): places.update({source: value}) if value else places.pop(source)
        def news(account, after, upto): return [started_by.Change(n, n, "node", {}, "notes", "anna", NOW) for n in range(after + 1, upto + 1)]

        with mock.patch.object(changed, "automations", return_value=[NOTES, others]), mock.patch.object(changed, "_read", side_effect=news), \
             mock.patch.object(changed, "started_by", return_value={"chain": {"by": "anna"}, "order": None}), mock.patch.object(changed, "newest_change", return_value=10), \
             mock.patch.object(changed, "places_behind", side_effect=lambda base: {share: at["pos"] for share, at in places.items() if share}), \
             mock.patch.object(changed, "place_of", side_effect=lambda *_: places[None]), mock.patch.object(changed, "save_place", side_effect=save), \
             mock.patch.object(changed.link_kinds, "names"), mock.patch.object(runs.settings, "value_of", return_value=100), mock.patch.object(runs, "queue_run", side_effect=queue):
            use()
            changed.read_on()
            self.assertEqual(queued, [("notes", "event/8"), ("others", "event/8"), ("others", "event/9"), ("others", "event/10")])
            self.assertEqual(places, {None: {"pos": 10}, "group": {"pos": 8}})
            changed.read_on()                               # still no room: nothing moves
            self.assertEqual((len(queued), places["group"]), (4, {"pos": 8}))
            room["group"] = 5
            changed.read_on()
            self.assertEqual(queued[4:], [("notes", "event/9"), ("notes", "event/10")])
            self.assertEqual(places, {None: {"pos": 10}})

    def test_what_cannot_be_judged_is_seen_and_holds_up_nobody(self):
        change = started_by.Change(7, 70, "node", {"kind": "said"}, "notes", "anna", NOW)
        on_facts = NOTES._replace(body={**NOTES.body, "trigger": {"on": "fact", "fact_kind": "said", "kind": "Page"}})
        with mock.patch.object(runs, "queue_run") as queue, mock.patch.object(started_by, "meets", side_effect=KeyError()), \
             mock.patch.object(started_by.fault, "say_fault"), \
             mock.patch.object(runs.settings, "value_of", return_value=10):
            changed._start(change, on_facts, {}, lambda share: True)
        _, _, _, start, result = queue.call_args.args
        self.assertEqual(result, {"state": "failed", "why": "fault"})
        self.assertEqual((start["rev"], start["not_judged"]), (on_facts.rev, "fault"))          # so `again` can ask once more


class Seen(unittest.TestCase):
    def test_a_stranger_hears_that_it_is_not_there(self):
        with mock.patch.object(seen, "as_caller", side_effect=Refusal(403, "not_allowed")), self.assertRaises(Refusal) as no:
            seen.runs_of(A_KEEPER, "00000000-0000-0000-0000-0000000000a1")
        self.assertEqual(no.exception.status, 404)

    def test_what_stopped_and_what_is_off_are_two_lists(self):
        row = namedtuple("Row", "automation state ended")
        rows = [row("a", "failed", NOW), row("b", "off", NOW), row("c", "refused", NOW)]
        with mock.patch.object(seen, "as_caller") as caller:
            caller.return_value.__enter__.return_value.execute.side_effect = [rows, [({"what": "key_open"},)]]
            said = seen.stopped(A_KEEPER)
        self.assertEqual(([one["automation"] for one in said["waiting"]], [one["automation"] for one in said["off"]], said["trouble"]), (["a", "c"], ["b"], [{"what": "key_open"}]))


if __name__ == "__main__": unittest.main()
