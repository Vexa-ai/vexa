"""The story of runs.txt: a run is done once, whoever loses it changes nothing more, and no work is lost. It runs on core/sql up to work."""
import json
import pathlib

from shared.stand import people
from shared.stand.database import play

WORKER, BROKER = "00000000-0000-0000-0000-000000000002", "00000000-0000-0000-0000-000000000003"
EVERY = json.dumps({"every": 60})


class Story:
    """Two Workers have one Account. `has`: the run and the lease each of them had last. `began`: whether each run
    still has the time at which it began, and that time."""

    def __init__(self, database):
        self.database, self.has, self.began, self.event = database, {}, {}, None
        self.ids = {name: account["id"] for name, account in people.accounts().items()}
        self.writes("Dana", "Dana's other")

    def ask(self, who, sql, *values):
        is_worker = who.endswith("Worker")
        name, _, again = who.partition(", ")
        with self.database.as_caller(WORKER if is_worker else self.ids[name], through="worker" if is_worker else "browser", fresh=bool(again)) as write:
            return write.execute(sql, values).fetchall()

    def writes(self, who, name):
        """in «all», where those of the whole Brain stand"""
        [(id,)] = self.ask(who, "SELECT id FROM core_make_at(NULL, %s, %s)", json.dumps({"kind": "Automation", "title": name}), people.ALL)
        self.ids[name] = str(id)
        return "yes"

    def queues(self, who, cause, name, **more):
        [(new,)] = self.ask(who, "SELECT core_queue_run(%s, %s, %s)", self.ids[name], json.dumps({"cause": cause, **more}), None if "share" in more else "one line of " + name)
        return "yes" if new else "it was queued before"

    def takes(self, who):
        rows = self.ask(who, "SELECT run, lease, input->>'cause', step, began FROM core_claim_run(60)")
        if not rows: return "nothing waits"
        [(run, lease, cause, step, began)] = rows
        self.has[who] = (run, lease)
        same, before = self.began.get(run, (True, began))
        if (began == before) != same: return "%s, and it began at the wrong time" % cause
        self.began[run] = (True, began)
        return cause if step is None else "%s, after step %d" % (cause, step)

    def is_silent(self, who):
        self.database.owner.execute("UPDATE run SET until = now() - interval '1 second' WHERE id = %s", (self.has[who][0],))
        return "yes"

    def is_silent_again_and_again(self, who, times):
        for _ in range(int(times)):
            self.takes(who)
            self.is_silent(who)
        return "yes"

    def of_the_run(self, who, sql, *more):
        [(said,)] = self.ask(who, sql, *self.has[who], *more)
        return "no" if said is False else "yes"

    def still_at_it(self, who):
        [(had,)] = self.ask(who, "SELECT core_hold_runs(%s::uuid[], %s::uuid[], 60)", *([one] for one in self.has[who]))
        return "yes" if had else "it is no longer theirs"

    def gives_back(self, who):
        """What nobody had tried before did not begin."""
        run, _ = self.has[who]
        self.began[run] = (False, self.began[run][1])
        return self.of_the_run(who, "SELECT core_give_back(%s, %s)")

    def take_together(self, who, other):
        came = self.database.together([lambda w=w: self.takes(w) for w in (who, other)])
        return "two different ones" if len(set(map(str, came))) == 2 and "nothing waits" not in came else str(came)

    def stopped(self, who):
        names = {id: name for name, id in self.ids.items()}
        return ", ".join("%s %s" % (names[str(id)], state) for id, state in self.ask(who, "SELECT automation, state FROM core_what_stopped()")) or "nothing"

    def switches(self, who, name, on, group):
        self.ask(who, "SELECT core_switch_automation(%s, %s, %s)", self.ids[name], people.id_of(group), on == "on")
        return "yes"

    def again(self, who, cause, name, aside):
        [(run,)] = self.database.owner.execute("SELECT id FROM run WHERE automation = %s AND body->'input'->>'cause' = %s", (self.ids[name], cause)).fetchall()
        return self.ask(who, "SELECT core_run_again(%s, %s)", run, aside)[0][0]

    def last_slot(self, who, name):
        [(slot,)] = self.ask(who, "SELECT slot FROM core_due(%s, %s)", self.ids[name], EVERY)
        return "never" if slot is None else slot

    def among_nodes(self, who, name):
        self.ask(who, "SELECT core_save_place(%s, 'schedule', %s, NULL, '{\"slot\": 1}')", self.ids[name], self.ids[name])
        return "yes"

    def old_event(self, who, name):
        """past every guard, for no door writes a Fact of last week"""
        with self.database.owner.transaction():
            self.database.owner.execute("SET LOCAL session_replication_role = replica")
            [(self.event,)] = self.database.owner.execute(
                "INSERT INTO fact (node, source, body, by, at) VALUES (%s, 'broker:made-up', '{\"kind\": \"hook\", \"event_id\": \"1\"}', %s, now() - interval '7 days') RETURNING id",
                (self.ids[name], BROKER)).fetchall()
        return "yes"

    def sets(self, who, key, value):
        self.ask(who, "SELECT core_set_setting(%s, %s)", key, value)
        return "yes"

    def clocks_waited(self, who):
        self.database.owner.execute("UPDATE run SET at = now() - interval '2 minutes' WHERE sched AND ended IS NULL")
        return "yes"

    def end_events(self, who):
        """an inside door: health/upkeep.sql calls it"""
        return self.database.owner.execute("SELECT core_end_events(100)").fetchone()[0]

    def end_all(self, who):
        self.database.owner.execute("UPDATE run SET ended = now(), result = '{\"state\": \"done\"}', lease = NULL, until = NULL WHERE ended IS NULL OR result->>'state' = 'failed'")
        return "yes"


VERBS = {
    r"writes (\w+)": Story.writes,
    r"queues (event-\d+) for (.+)": Story.queues,
    r"queues (event-\d+) on account of (\w+)": lambda s, who, cause, whose: s.queues(who, cause, "Robot", share=str(s.ids[whose])),
    r"lets (\d+) runs wait for one": lambda s, who, many: s.sets(who, "runs_waiting_group_most", many),
    r"lets (\d+) go at one time": lambda s, who, many: s.sets(who, "run_threads", many),
    r"queues slot (\d+) for (\w+)": lambda s, who, slot, name: s.queues(who, "clock/" + slot, name, slot=int(slot)),
    r"queues that event for (\w+)": lambda s, who, name: s.queues(who, "that event", name, event=s.event),
    r"takes the next one": Story.takes,
    r"takes the next one, and is silent, (\d+) times": Story.is_silent_again_and_again,
    r"is silent for too long": Story.is_silent,
    r"says that step (\d+) is done": lambda s, who, step: s.of_the_run(who, "SELECT core_reached(%s, %s, %s, '{}')", int(step)),
    r"ends it as (\w+)": lambda s, who, state: s.of_the_run(who, "SELECT core_finish_run(%s, %s, %s)", json.dumps({"state": state})),
    r"says that it is still at it": Story.still_at_it,
    r"gives it back": Story.gives_back,
    r"and (.+) take the next one at the same moment": Story.take_together,
    r"asks what stopped": Story.stopped,
    r"switches (\w+) (on|off) in (.+)": Story.switches,
    r"runs (\S+) of (\w+) again": lambda s, who, cause, name: s.again(who, cause, name, False),
    r"puts (\S+) of (\w+) aside": lambda s, who, cause, name: s.again(who, cause, name, True),
    r"asks when the clock of (\w+) last started": Story.last_slot,
    r"writes down how far the clock of (\w+) got among its Nodes": Story.among_nodes,
    r"brings an event of long ago to (\w+)": Story.old_event,
    r"hears that the clock's have waited for two minutes": Story.clocks_waited,
    r"ends the events that had their days": Story.end_events,
    r"ends all that is open as done": Story.end_all,
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="work"))
