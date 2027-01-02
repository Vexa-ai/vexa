"""The story of site.txt: what goes out by a Site, and what never does. It runs on core/sql up to reading, for a guest finds things there too."""
import json
import pathlib

from shared.stand import people
from shared.stand.database import play

KEEP, IN, OWNED_BY, LIES_IN, SHOWN_IN, INSTALLED, WITHIN, MET = 4, 5, 6, 7, 10, 110, 120, 121
FIND = "SELECT id, place FROM core_find(NULL, NULL, NULL, NULL, NULL, 'new', false, %s::jsonb, 2)"
TIE, UNTIE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", "SELECT true WHERE core_end_link(%s, %s, %s)"


class Story:
    def __init__(self, database): self.database, self.ids = database, {name: one["id"] for name, one in people.accounts().items()}

    def as_who(self, who):
        """-> what is said to core_act_as"""
        name, _, site = who.partition(" at ")
        if site: return {"account": self.ids[name], "through": "site", "site": self.ids[site]}
        if who.endswith(", signed in again"): return {"account": self.ids[who.partition(",")[0]], "fresh": True}
        if who == "Anna's machine": return {"account": self.ids["Anna"], "through": "machine"}
        return {"account": self.ids[who]}

    def ask(self, who, sql, *values):
        with self.database.as_caller(**self.as_who(who)) as write:
            done = write.execute(sql, values)
            return done.fetchall() if done.description else done.rowcount

    def did(self, who, sql, *values): return "yes" if self.ask(who, sql, *values) else "nothing was changed"

    def named(self, id): return next(name for name, one in self.ids.items() if str(one) == str(id))

    def writes(self, who, name, kind="Note", group=None):
        [(self.ids[name],)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, beside => %s)", json.dumps({"kind": kind, "name": name}), group and self.ids[group])
        return "yes"

    def says_what_brings(self, who):
        """An install is of packages/, which is not loaded here: the lines it would write, past every guard."""
        owner = self.database.owner
        with owner.transaction():
            owner.execute("SET LOCAL session_replication_role = replica")
            setup, line = [owner.execute("INSERT INTO node (body, by, owner) VALUES (%s, %s, %s) RETURNING id", (json.dumps(body), people.ALL, people.ALL)).fetchone()[0]
                           for body in ({"kind": "Setup", "name": "made-up"}, {"kind": "LinkKind", "code": WITHIN, "name": "Within", "brings": True})]
            for src, dst, kind in ((line, setup, IN), (people.ALL, setup, INSTALLED)):
                owner.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, %s, %s)", (src, dst, kind, people.ALL))
        return "yes"

    def says_it_no_more(self, who):
        """As when the last Group that had it takes the Package out: all it brought ends, and keeps its place."""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            self.database.owner.execute("UPDATE node SET ended = 1 WHERE kind IN ('Setup', 'LinkKind')")
        return "yes"

    def marks(self, who, name):
        return self.did(who, "UPDATE node SET inside_only = true, rev = rev + 1 WHERE id = %s", self.ids[name])

    def opens(self, who, name):
        by_wall = self.ask(who, "SELECT id FROM node WHERE id = %s", self.ids[name])
        by_door = self.ask(who, "SELECT id FROM core_read_nodes(ARRAY[%s::uuid], '{\"body\": true}')", self.ids[name])
        return "one of the two" if bool(by_wall) != bool(by_door) else "opened" if by_door else "not there"

    def finds(self, who):
        found, place = [], None
        while True:
            *page, (_, place) = self.ask(who, FIND, json.dumps(place) if place else None)
            found += [self.named(id) for id, _ in page]
            if place is None: return ", ".join(found) or "nothing"

    def brings(self, who, name):
        said = {self.named(id): "%d and %d" % (goes, stays) for id, goes, stays in self.ask(who, "SELECT * FROM core_site_brings(%s)", self.ids[name])}
        return ", ".join("%s %s" % one for one in sorted(said.items())) or "nothing"

    def lacks(self, who, name, asked):
        rows = self.ask(who, "SELECT * FROM core_site_lacks(%s, %s::uuid[])", self.ids[name], [self.ids[one] for one in asked.split(", ")])
        return ", ".join(sorted("%s %s" % (self.named(id), "stays inside by %s" % by if kept else "was not put in") for id, kept, by in rows))

    def met(self, who, name):
        return ", ".join(name for _, name in self.ask(who, "SELECT * FROM core_names_linked(ARRAY[%s::uuid], %s::smallint, 'in', 'Note', 50)", self.ids[name], MET)) or "nobody"

    def comes(self, who, name, signed_in=None):
        """As the API does it, once a page was given to them. who: a person, or the Node of a link, with signed_in at that browser."""
        with self.database.as_caller(people.WORKER, through="signin") as write:
            [(noted,)] = write.execute("SELECT core_note_opened(%s, %s, %s)", (self.ids[name], self.ids[who], signed_in and self.ids[signed_in])).fetchall()
        return "noted" if noted else "not noted"

    def opened(self, who, name):
        return ", ".join(self.named(id) if id else "somebody" for id, _ in self.ask(who, "SELECT * FROM core_site_opened(%s, 50)", self.ids[name])) or "nobody"

    def proves(self, who, address):
        """As the sign-in does it when a service said that the address is theirs."""
        with self.database.as_caller(people.WORKER, through="signin") as write: write.execute("SELECT core_came_for(%s, %s)", (address, self.ids[who]))
        return "yes"

    def lets(self, _, whom, right, name):
        self.database.lets(self.ids[whom], right, self.ids[name])
        return "yes"

    def lets_no_more(self, _, whom, name):
        self.database.lets_no_more(self.ids[whom], self.ids[name])
        return "yes"

    def asks_in(self, who, address, group):
        self.ask(who, "SELECT core_invite(%s, %s)", self.ids[group], address)
        return "yes"


SET = "SELECT core_set_setting(%s, %s)"
VERBS = {
    r"makes the Site (\w+)": lambda s, who, name: s.writes(who, name, "Site"),
    r"makes the Collection (\w+)": lambda s, who, name: s.writes(who, name, "Collection"),
    r"puts (\w+) in (\w+)": lambda s, who, name, place: s.did(who, TIE, s.ids[name], s.ids[place], IN),
    r"takes (\w+) out of (\w+)": lambda s, who, name, place: s.did(who, UNTIE, s.ids[name], s.ids[place], IN),
    r"writes (\w+)": Story.writes,
    r"writes (\w+) in (\w+)": lambda s, who, name, group: s.writes(who, name, group=group),
    r"changes (\w+)": lambda s, who, name: s.did(who, "UPDATE node SET body = body || ' ', rev = rev + 1 WHERE id = %s", s.ids[name]),
    r"marks (\w+)": Story.marks,
    r"takes the mark off (\w+)": lambda s, who, name: s.did(who, "UPDATE node SET inside_only = false, rev = rev + 1 WHERE id = %s", s.ids[name]),
    r"ends (\w+)": lambda s, who, name: s.did(who, "SELECT core_end_node(%s, 'over')", s.ids[name]),
    r"brings (\w+) back": lambda s, who, name: s.did(who, "SELECT core_bring_back(%s, 'over')", s.ids[name]),
    r"opens (\w+)": Story.opens,
    r"finds all": Story.finds,
    r"shows (\w+) in (\w+)": lambda s, who, name, site: s.did(who, TIE, s.ids[name], s.ids[site], SHOWN_IN),
    r"says that (\w+) is owned by (\w+)": lambda s, who, name, site: s.did(who, TIE, s.ids[name], s.ids[site], OWNED_BY),
    r"asks what is to come": lambda s, who: ", ".join(s.named(id) for id, in s.ask(who, "SELECT id FROM core_site_next()")) or "nothing",
    r"says that Within brings": Story.says_what_brings,
    r"says no more that Within brings": Story.says_it_no_more,
    r"says that (\w+) is within (\w+)": lambda s, who, name, place: s.did(who, TIE, s.ids[name], s.ids[place], WITHIN),
    r"says no more that (\w+) is within (\w+)": lambda s, who, name, place: s.did(who, UNTIE, s.ids[name], s.ids[place], WITHIN),
    r"says that (\w+) met (\w+)": lambda s, who, name, other: s.did(who, TIE, s.ids[name], s.ids[other], MET),
    r"asks who met (\w+)": Story.met,
    r"lets (\w+) (see|change) (\w+)": Story.lets,
    r"takes from (\w+) the Right on (\w+)": Story.lets_no_more,
    r"asks whom (\w+) does not reach": lambda s, who, name: str(s.ask(who, "SELECT core_mark_misses(%s)", s.ids[name])[0][0]),
    r"shows (\w+) in (\w+) no more": lambda s, who, name, site: s.did(who, UNTIE, s.ids[name], s.ids[site], SHOWN_IN),
    r"lets scripts go to others": lambda s, who: s.did(who, SET, "scripts_for_others", "true"),
    r"closes every Site to guests": lambda s, who: s.did(who, SET, "scripts_for_guests", "false"),
    r"opens the Sites to guests": lambda s, who: s.did(who, SET, "scripts_for_guests", "true"),
    r"lets nothing go outside": lambda s, who: s.did(who, SET, "share_outside", "false"),
    r"lets things go outside": lambda s, who: s.did(who, SET, "share_outside", "true"),
    r"asks what (\w+) brings": Story.brings,
    r"comes to (\w+)": Story.comes,
    r"comes to (\w+) by (\w+)": lambda s, who, name, link: s.comes(link, name, signed_in=who),
    r"asks who opened (\w+)": Story.opened,
    r"asks for the key of (\w+) to (\w+)": lambda s, who, link, site: "given" if s.ask(who, "SELECT core_is_my_link(%s, %s)", s.ids[site], s.ids[link])[0][0] else "not given",
    r"proves the address (\S+)": Story.proves,
    r"makes the Group (\w+)": lambda s, who, name: s.writes(who, name, "Group"),
    r"asks (\S+@\S+) into (\w+)": Story.asks_in,
    r"asks (\w+) to keep in (\w+)": lambda s, who, whom, group: s.did(who, "SELECT core_invite(%s, %s, gives => 'keep')", s.ids[group], s.ids[whom]),
    r"lets (\w+) keep (\w+) no more": lambda s, who, whom, group: s.did(who, UNTIE, s.ids[whom], s.ids[group], KEEP),
    r"leaves (\w+)": lambda s, who, group: s.did(who, "SELECT core_leave(%s)", s.ids[group]),
    r"shares (\w+) with (\w+)": lambda s, who, name, group: s.did(who, TIE, s.ids[name], s.ids[group], LIES_IN),
    r"says yes to (\w+)": lambda s, who, name: "yes" if s.ask(who, "SELECT core_accept(%s)", s.ids[name])[0][0] else "it was so already",
    r"asks what is missing in (\w+) of ([\w, ]+)": Story.lacks,
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="reading"))
