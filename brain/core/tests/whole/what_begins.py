"""An Automation begins by what was made, changed or ended, and by the clock: by the Grant of a person on what is their own, and without one in the Group of its Package. When one does not
begin nothing says so: what should have been done is only missing. So each beginning is tried here once, with the Worker as it goes at work and a Package made for this."""

import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from a_new_person import ByPerson

from core.api.connections import grant
from core.api.nodes.write import write
from core.api.request.forms import BROKER, WORKER, Caller
from core.tests import brain
from installer.install import nodes_of
from installer.read.package import read
from installer.send.brain import send
from installer.send.bundle import bundle, put_in

THE_PACKAGE = """
from installer.words import (Automation, Collection, Connection, Declaration, Field, Group, Key, Kind, Package, change_on, create_on, do, end_on, every, missing, node, own,
                             own_identity, record, trigger)

package = Package("Watchers", "1.0.0")

# names in the Group of the Package: what is made under them stands there
CAME = Key("watchers:group", "came")
CHANGED = Key("watchers:group", "changed")
WENT = Key("watchers:group", "went")

class Desk(Group):
    '''Where the Automations of this Package work by themselves'''
    key = "watchers:group"
    name = "Watchers"
    members = [own_identity()]

class Lake(Collection):
    key = "watchers:lake"

class Notes(Collection):
    name = "Notes of birds"
    each = True

class Feed(Connection):
    '''A service that a person connects'''
    name = "feed"
    title = "Feed"
    host = "feed.example.test"
    auth = "person"
    grant_days = 30
    sign_in = {"authorize": "https://accounts.google.com/o/oauth2/v2/auth"}
    calls = {"look": {"method": "GET", "path": "/look", "args": [], "money": False}}

class FeedGrant(Declaration):
    key = "account.grant:feed"
    value = {"connection": "feed", "automation": "@identity:automations:watchers", "days": 30, "gets": ["what it saw"], "calls": ["look"]}

class Bird(Kind):
    '''A bird that a person saw'''
    title = Field(max=40, required=True)
    seen = Field(max=40)
    rung = Field(max=40)

class Buoy(Kind):
    '''What lies in the Group of the Package'''
    title = Field(max=40, required=True)
    seen = Field(max=40)
    rung = Field(max=40)

class Heard(Kind):
    '''That an Automation began'''
    of = Field(max=40, required=True)
    by = Field(max=20, required=True)

class BirdCame(Automation):
    '''A bird came'''
    scope = Lake
    trigger = create_on(Bird, grant=Feed)
    steps = [do.make(within=own(Notes, of=trigger.person, grant=Feed), key=f"heard:{node}/create", body={"kind": Heard, "of": node, "by": "create"})]

class BirdChanged(Automation):
    '''A bird was seen elsewhere'''
    scope = Lake
    trigger = change_on(Bird, field=Bird.seen, grant=Feed)
    steps = [do.make(within=own(Notes, of=trigger.person, grant=Feed), key=f"heard:{node}/change", body={"kind": Heard, "of": node, "by": "change"})]

class BirdWent(Automation):
    '''A bird went'''
    scope = Lake
    trigger = end_on(Bird, grant=Feed)
    steps = [do.make(within=own(Notes, of=trigger.person, grant=Feed), key=f"heard:{node}/end", body={"kind": Heard, "of": node, "by": "end"})]

class BirdByTheClock(Automation):
    '''Each bird gets a ring'''
    scope = Lake
    trigger = every(60, for_each={"kind": Bird, "when": missing(record.rung), "grant": Feed})
    steps = [do.edit(node=node, fields={"rung": "yes"})]

class BuoyCame(Automation):
    '''A buoy came'''
    scope = Lake
    trigger = create_on(Buoy)
    steps = [do.make(key=CAME(node), body={"kind": Heard, "of": node, "by": "create"})]

class BuoyChanged(Automation):
    '''A buoy lies elsewhere'''
    scope = Lake
    trigger = change_on(Buoy, field=Buoy.seen)
    steps = [do.make(key=CHANGED(node), body={"kind": Heard, "of": node, "by": "change"})]

class BuoyWent(Automation):
    '''A buoy went'''
    scope = Lake
    trigger = end_on(Buoy)
    steps = [do.make(key=WENT(node), body={"kind": Heard, "of": node, "by": "end"})]

class BuoyByTheClock(Automation):
    '''Each buoy gets a ring'''
    scope = Lake
    trigger = every(60, for_each={"kind": Buoy, "when": missing(record.rung), "within": Desk})
    steps = [do.edit(node=node, fields={"rung": "yes"})]
"""
LIES_IN_A_COLLECTION = 5
A_START = 45                # seconds: a change is read at once, or five seconds later
A_CLOCK = 130               # its next minute, and the one after it when the first was begun before all was written


def package():
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "package.py").write_text(THE_PACKAGE)
        watchers = read(folder)
    return put_in(watchers, nodes_of(watchers))


class WhatBegins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.here = here = cls.enterClassContext(brain.whole("what_begins"))
        keeper = ByPerson(here.sign_in("Dana"))
        look = send(bundle([package()]), keeper, None)
        send(bundle([package()], seen=look.seen), keeper, None)
        cls.nora, cls.boris = here.sign_in("Nora"), here.sign_in("Boris")
        [(feed,)] = here.owner.execute("SELECT id::text FROM node WHERE kind = 'Connection' AND ended IS NULL").fetchall()
        until = (datetime.now(timezone.utc) + timedelta(days=20)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        given = grant.give(Caller(cls.nora.account, "browser"), feed, until)
        write(Caller(BROKER, "connection", acts_for=cls.nora.account, grant=given["id"]),
              [{"op": "add_fact", "node": given["id"], "source": "broker:feed", "body": {"kind": "grant", "state": "active"}}])

    # ---- what is there, past every wall

    def rows(self, sql, *values): return self.here.owner.execute(sql, values).fetchall()
    def heard(self, node): return [by for by, in self.rows("SELECT body::json->>'by' FROM node WHERE kind = 'Heard' AND body::json->>'of' = %s ORDER BY seq", node)]

    def runs(self):
        """for whoever reads why it failed"""
        return self.rows("SELECT n.body::json->>'name', r.body, r.result FROM run r JOIN node n ON n.id = r.automation ORDER BY r.seq DESC LIMIT 20")

    def until(self, is_so, what, seconds=A_START):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if is_so(): return
            time.sleep(0.3)
        self.fail("%s. The runs: %s" % (what, self.runs()))

    def in_the_group(self, sql, *values):
        """as the Brain writes by itself: no person is in the Group of a Package"""
        with self.here.owner.transaction():
            self.here.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (WORKER,))
            self.here.owner.execute("SELECT core_begin_by_itself()")
            return self.here.owner.execute(sql, values).fetchall()

    # ---- by the Grant of a person

    def test_by_their_grant_on_what_is_their_own(self):
        other = self.boris.makes(kind="Bird", title="Of somebody who let nobody in")
        bird = self.nora.makes(kind="Bird", title="A heron")
        self.until(lambda: self.heard(bird) == ["create"], "nothing began by what Nora made")
        self.until(lambda: self.nora.reads(bird).body["body"].get("rung") == "yes", "the clock passed her by", A_CLOCK)

        read = self.nora.reads(bird).body
        for fields in ({"title": "A grey heron"}, {"seen": "by the lake"}):             # the first is another field, and begins nothing
            said = self.nora.ask("PUT", "/v1/node/" + bird, {"rev": read["rev"], "change": {"fields": fields}})
            self.assertEqual(said.status, 200, said.body)
            read = self.nora.reads(bird).body
        self.until(lambda: self.heard(bird) == ["create", "change"], "nothing began by what she changed")
        self.assertEqual(self.nora.write({"op": "end", "id": bird}).status, 200)
        self.until(lambda: self.heard(bird) == ["create", "change", "end"], "nothing began by what she ended")

        self.assertEqual([self.boris.reads(id).status for id, in self.rows("SELECT id::text FROM node WHERE kind = 'Heard' AND body::json->>'of' = %s", bird)], [404] * 3)
        self.assertEqual((self.heard(other), self.boris.reads(other).body["body"].get("rung")), ([], None))

    # ---- without one, where the Package works by itself

    def test_in_the_group_of_the_package(self):
        [(group, lake)] = self.rows("SELECT (SELECT id::text FROM node WHERE kind = 'Group' AND body::json->>'name' = 'Watchers'), "
                                    "(SELECT id::text FROM node WHERE kind = 'Collection' AND body::json->>'name' = 'Lake')")
        [(buoy,)] = self.in_the_group("WITH n AS (INSERT INTO node (body, stands) VALUES (%s, %s) RETURNING id) INSERT INTO link (src, dst, kind) SELECT id, %s, %s FROM n RETURNING src::text",
                                      json.dumps({"kind": "Buoy", "title": "The red one"}), group, lake, LIES_IN_A_COLLECTION)
        self.until(lambda: self.heard(buoy) == ["create"], "nothing began by what came")
        self.until(lambda: self.rows("SELECT body::json->>'rung' FROM node WHERE id = %s", buoy) == [("yes",)], "the clock with `within` passed it by", A_CLOCK)
        self.in_the_group("UPDATE node SET body = (body::jsonb || %s::jsonb)::text, rev = rev + 1 WHERE id = %s RETURNING rev", json.dumps({"seen": "by the shore"}), buoy)
        self.until(lambda: self.heard(buoy) == ["create", "change"], "nothing began by what was changed")
        [(itself, rev, works)] = self.rows("SELECT id::text, rev, body::json->>'run_as' FROM node WHERE kind = 'Automation' AND ended IS NULL LIMIT 1")
        looks = json.dumps({"automation": itself, "rev": rev, "item": itself, "depth": 1})
        with self.here.owner.transaction():                     # by the Account of the Package: nobody else has a Right there
            self.here.owner.execute("SELECT core_act_as(account => %s, through => 'automation', at_group => %s, automation => %s::jsonb)", (works, group, looks))
            self.here.owner.execute("SELECT core_end_node(%s, 'over')", (buoy,))
        self.until(lambda: self.heard(buoy) == ["create", "change", "end"], "nothing began by what ended")


if __name__ == "__main__": unittest.main()
