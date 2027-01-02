"""An event is written once, for the person whose it is, and never for whom it names."""

from core.api.connections import events
from core.api.connections.tests.stand_in import ANNA, BORIS, CALENDAR, Connections


def event(id="an-event", **said):
    return {"node": CALENDAR, "source": "broker:calendar", "body": {"kind": "hook", "connection": "calendar", "event_id": id, "body": said}}


class AnEvent(Connections):
    def facts(self, id): return self.brain.nodes[id]["facts"]

    def test_it_is_written_once(self):
        events.came(event())
        self.assertIn("already exists", self.refused("taken", events.came, event()).say)
        self.assertEqual(len(self.facts(CALENDAR)), 1)

    def test_whose_it_is_the_grant_says(self):
        id = self.granted()
        for said in (event("connect:" + id, person=BORIS), event("connect:" + CALENDAR, person=ANNA)):      # nothing is written, and the Broker asks no more
            self.assertIn("already exists", self.refused("taken", events.came, said).say)
        events.came(event("connect:" + id, person=ANNA))
        self.assertEqual([fact["for"] for fact in self.facts(CALENDAR)], [ANNA])

    def test_it_is_of_its_form_and_about_what_a_package_brought(self):
        self.refused("invalid", events.came, {**event(), "source": "broker:another"})
        self.brain.nodes[CALENDAR]["trusted"] = False
        self.refused("not_found", events.came, event())
