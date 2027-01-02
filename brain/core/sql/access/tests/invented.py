"""Brains that nobody thought up: Groups standing in each other at random, people with their agents, Notes, and Rights and limits thrown at random, for Groups too. What is right in them is not
said here, and an act that is thrown may be one they may not do. invented.sql puts them in."""
import random
from pathlib import Path

SQL = (Path(__file__).resolve().parent / "invented.sql").read_text(encoding="utf-8")
SEE, CHANGE, KEEP = 1, 2, 3                                                         # Rights as rules.sql counts them
RIGHT, LIES_IN, LIMIT, INSTALLED = 1, 7, 11, 110                                    # link.kind: a Right counts from the first, a limit from the third
IN, OWNED_BY, SHOWN_IN, WITHIN = 5, 6, 10, 120                                      # lies in a Collection; ends with; goes out by a Site; comes along with, by a LinkKind the test brings
ACTS = ("give", "give", "take", "limit", "lift", "share", "take_out", "close", "move", "edit", "end", "bring_back", "make", "write")
MORE_ACTS = ("tie", "mark", "accept", "for_good")                                    # what only a walk that asks for it tries


def brain(name, people, groups, notes, rights=(), limits=(), lies=(), on=(), ended=(), **more):
    """A case. people: {person: their agent or None}. groups: {Group: (the one around it, closed)}, the outermost first. notes: {Note: where it stands}. rights, limits: [(who, Group, how far)].
    lies: [(Note, Group)]. on: where the Package is put on. Each Account has a closed Group of its own, and that of an agent stands in the one of its person, who keeps it too."""
    nodes, links = [[group, "Group", None, around, closed, group in ended] for group, (around, closed) in groups.items()], []
    for who, person in [*((person, None) for person in people), *((agent, person) for person, agent in people.items() if agent)]:
        nodes += [["Home " + who, "Group", who, person and "Home " + person, True, False], [who, "Program" if person else "User", person, "Home " + who, False, who in ended]]
        links += [[keeper, "Home " + who, RIGHT + KEEP] for keeper in (who, person) if keeper]
    nodes += [[note, "Note", None, stands, False, note in ended] for note, stands in notes.items()]
    if on: nodes.append(["Pack", "Setup", None, on[0], False, False])
    # of two Rights of one in the same Group the later one, as if it had been changed
    links += [[who, group, RIGHT + most] for (who, group), most in {(who, group): most for who, group, most in rights}.items()]
    links += [[who, group, LIMIT + most] for (who, group), most in {(who, group): most for who, group, most in limits}.items()]
    links += [[note, group, LIES_IN] for note, group in sorted(set(lies))] + [[group, "Pack", INSTALLED] for group in sorted(set(on))]
    return {"brain": name, "nodes": nodes, "links": links, **more}


def thrown(dice, name, whole=False, limited=True, package=True):
    """whole: the outermost Group is that of the whole Brain, and some have no Right in it. limited: with limits. package: one is put on in two Groups."""
    groups = {}
    for n in range(dice.randint(3, 7)): groups["G%d" % n] = (dice.choice([*groups][-3:]) if groups else None, dice.random() < 0.4)
    people = {"P%d" % n: dice.choice((None, "A%d" % n)) for n in range(dice.randint(3, 6))}
    notes = {"N%d" % n: dice.choice([*groups]) for n in range(dice.randint(3, 6))}
    accounts, all_of_them = [*people, *filter(None, people.values())], [*groups]
    def around(group): return [group, *around(groups[group][0])] if group else []
    rights = [(who, group, dice.choice((SEE, CHANGE, KEEP, KEEP))) for who, group in _pairs(dice, [*accounts, *all_of_them], all_of_them, 3 * len(groups)) if who != group]
    # a limit for a Group stands in one around it, and nowhere else
    limits = [(who, group, dice.choice((0, 1, 1, 2))) for who, group in _pairs(dice, [*accounts, *all_of_them], all_of_them, limited * 2 * len(groups)) if who not in groups or group in around(who)[1:]]
    return brain(name, people, groups, notes, rights, limits, [(note, group) for note, group in _pairs(dice, [*notes], all_of_them, 4) if notes[note] != group], on=dice.sample(all_of_them, 2 * package), yes=True,
                 jobs={agent: dice.choice([*notes]) for agent in people.values() if agent}, **({"all": "G0"} if whole else {}))


def _pairs(dice, ones, others, most): return [(dice.choice(ones), dice.choice(others)) for _ in range(most)]


def an_act(dice, case, who, called, by=None, acts=ACTS):
    """Something this one could try, whether they may or not. by: how they come, as tried.comes has it. called: what is made is called so. acts: of these. A limit is tried for a Note too,
    where a walk names its acts."""
    kinds = {name: kind for name, kind, *_ in case["nodes"] if not name.startswith("Home ")}
    groups, notes = ([name for name, kind in kinds.items() if kind == one] for one in ("Group", "Note"))
    accounts = [name for name, kind in kinds.items() if kind in ("User", "Program")]
    act, group, note, to = dice.choice(acts), dice.choice(groups), dice.choice(notes), dice.choice(groups)
    said = {"act": act, "who": who, "by": by or ("program" if kinds[who] == "Program" else "browser")}
    things = [name for name, kind in kinds.items() if name not in accounts]
    if act == "tie": return {**said, "what": dice.choice(things), "to": dice.choice(things), "kind": dice.choice((IN, OWNED_BY, SHOWN_IN, WITHIN))}
    if act == "mark": return {**said, "what": dice.choice(things)}
    if act == "accept": return {**said, "what": group}
    if act == "for_good": return {**said, "what": group, "other": who}
    if act in ("give", "take", "limit", "lift"):
        return {**said, "what": group, "other": dice.choice([one for one in (*accounts, *groups, *(notes if act == "limit" and acts is not ACTS else ())) if one != group]), "right": dice.randint(0, 2) if act == "limit" else dice.randint(SEE, KEEP)}
    if act in ("share", "take_out"): return {**said, "what": note, "to": to}
    if act == "close": return {**said, "what": group, "closed": dice.random() < 0.5}
    if act == "move": return {**said, "what": group, "to": to}
    if act in ("make", "write"): return {**said, "to": to, "other": called}
    return {**said, "what": who if act == "end" and said["by"] == "browser" and dice.random() < 0.2 else dice.choice((group, note))}        # themselves only by their own hand


def makes(case, act):
    """What somebody made is there from now on, for the next one who tries something."""
    if act["act"] in ("make", "write"): case["nodes"].append([act["other"], "Group" if act["act"] == "make" else "Note", None, act["to"], False, False])


def dice_of(seed, name): return random.Random("%s/%s" % (seed, name))               # each Brain has dice of its own, so one alone comes out the same
