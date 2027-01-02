#!/usr/bin/env python3
"""The same thing is not said to the outside, or to a neighbour, from two places.

A place is a program or a library of its own: a folder with a pyproject.toml, a package.json, a package.py or a Dockerfile. A library that only the program
around it uses is a part of that program. Five things are looked for:

  channel    a stream, a channel or a key of Redis that two places write
  contract   a contract has two sides: where a third place names it in its code, one side is spoken twice
  address    a service outside (https://api.…) that two places ask for themselves, and not through one adapter
  table      a table that two places write
  copy       twelve lines of code that stand in two places

Where that is as it should be, the README of one of the two says so and why, in a line of its own:

    Says the same as `meetings/bot`: <why one place cannot do it for both>

Of three places two say so. There is no list of exceptions: a line that is true no more is a fault too. What may be said by everybody, such as the form of
settings, says it in the README of the contract: `Said by many: <why>`.

How it is run, and what --since does: sources.py.
What it cannot see: a name that is put together while running, the same work done in other words, and whether the reason is one. For that somebody reads."""
import collections
import json
import os
import re

from sources import files, line_of, parted, tell

MARKS = ("pyproject.toml", "package.json", "package.py", "Dockerfile", "go.mod")
STRING = re.compile(r"(?:\b[fFrRbB]{1,2})?(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)")
WRITES = re.compile(r"\.(xadd|publish|set|setex|hset|sadd|rpush|lpush|zadd)\(\s*", re.I)
GIVEN = re.compile(r"\b(\w+)[ \t]*(?::[ \t]*[\w.\[\], |]{1,40})?=(?![=>])[ \t]*(?:\([^()\n]{0,80}\)(?:[ \t]*:[ \t]*\w+)?[ \t]*=>[ \t]*)?([^\n;]{2,160})")
MADE = re.compile(r"(?:def|function)[ \t]+(\w+)[ \t]*\(")
ANSWERS = re.compile(r"\breturn[ \t]+([^\n;]{2,160})")
CONTRACT = re.compile(r"(?<![\w.])([a-z][a-z-]*(?:\.[a-z]+)?\.v\d+)(?![\w.]*\()")
OUTSIDE = re.compile(r"(?:https?|wss?)://([\w-]+(?:\.[\w-]+)*\.[a-z]{2,})(?![\w.-])")
OURS = re.compile(r"(?:^|\.)(?:example\.\w+|local|test|internal|svc|invalid|vexa\.ai|w3\.org|json-schema\.org)$")
TO_TABLE = re.compile(r"\b(?:INSERT INTO|DELETE FROM|UPDATE)\s+(?:ONLY )?(?:public\.)?([a-z_]{3,})\s*(?:\(|SET\b|WHERE\b|USING\b|AS\b|[a-z]\b)")
REASON = re.compile(r"^[-* ]*Says the same as `([^`]+?)/?`: *(\S.{15,})", re.M)
MANY = re.compile(r"^[-* ]*Said by many: *\S.{15,}", re.M)
LINES = 12        # shorter ones are alike by chance: the head of a route, a table of settings


def is_there(root, *names): return os.path.exists(os.path.join(root, *names))


def read(root, *names):
    if not is_there(root, *names): return ""
    with open(os.path.join(root, *names), encoding="utf-8", errors="replace") as f: return f.read()


class Places:
    """which place a file belongs to"""
    def __init__(self, root):
        self.root, self.known = root, {}

    def of(self, name):
        folder = os.path.dirname(name)
        if folder not in self.known: self.known[folder] = self.find(folder) or "/".join(name.split("/")[:2] if "/" in folder or folder else [""])
        return self.known[folder]

    def find(self, folder):
        while folder:
            if any(is_there(self.root, folder, mark) for mark in MARKS): return self.around(folder)
            folder = os.path.dirname(folder)

    def around(self, folder):
        """a library inside a program that names it among what it needs is that program"""
        try: its = json.loads(read(self.root, folder, "package.json") or "{}").get("name")
        except ValueError: its = None
        above = os.path.dirname(folder)
        while its and above:
            if '"%s":' % its in read(self.root, above, "package.json"): return self.around(above)
            above = os.path.dirname(above)
        return folder


def first(code, begin):
    """the first thing a call is given"""
    deep = 0
    for n in range(begin, min(len(code), begin + 400)):
        if code[n] in "([{": deep += 1
        elif code[n] in ")]}":
            if not deep: return code[begin:n]
            deep -= 1
        elif code[n] == "," and not deep: return code[begin:n]
    return ""


class Names:
    """what a name stands for in one place: followed through a constant, a field and a function that only answers"""
    def __init__(self, its):
        self.here, self.all, self.brought = {}, collections.defaultdict(list), {}
        for name, code in its.items():
            self.brought[name] = set(re.findall(r"\w+", " ".join(re.findall(r"^[ \t]*(?:import\b[^;]*?\bfrom\b|from\b[^\n]*\bimport[ \t]*\([^)]*\)|(?:from|import)\b[^\n]*)", code, re.M))))
            mine = self.here[name] = collections.defaultdict(list)
            for line in code.split("\n"):
                if len(line) < 400:
                    for m in GIVEN.finditer(line): mine[m[1].lstrip("_")].append(m[2])
            for m in MADE.finditer(code):
                answer = ANSWERS.search(code, m.end(), m.end() + 500)
                if answer: mine[m[1].lstrip("_")].append(answer[1])
            for word, said in mine.items(): self.all[word] += said

    def texts(self, file, said, seen=()):
        said = said.strip()
        text = STRING.match(said)
        if text: return {re.sub(r"\$\{[^}]*\}|\{[^{}]*\}|%[sd]", "*", text[1][1:-1])}
        name = re.match(r"(?:await\s+)?(?:\w+\.)*(\w+)", said)
        if not name or name[1] in seen or len(seen) > 3: return set()
        word = name[1].lstrip("_")
        return {t for more in (self.here[file].get(word) or (self.all.get(word, ()) if name[1] in self.brought[file] else ()))[:12] for t in self.texts(file, more, (*seen, name[1]))}


def said_by(root):
    """-> {(the sort, the thing): {place: where it is said first}}, and the places"""
    places, by, out = Places(root), collections.defaultdict(dict), collections.defaultdict(dict)
    for name, text in files(root).items(): by[places.of(name)][name] = parted(name, text)[0]
    blocks = {}
    for place, its in by.items():
        names = Names(its)
        for name, code in its.items():
            def say(sort, thing, where): out[sort, thing].setdefault(place, "%s:%d" % (name, line_of(code, where)))
            for m in WRITES.finditer(code):
                for thing in names.texts(name, first(code, m.end())):
                    if re.fullmatch(r"[\w*:.-]{4,}", thing) and re.search(r"[a-z]{2}", thing) and (":" in thing or m[1].lower() in ("xadd", "publish")): say("channel", thing, m.start())
            for m in STRING.finditer(code):
                for of in OUTSIDE.finditer(m[1]):
                    if not OURS.search(of[1]): say("address", of[1], m.start())
                if "/contracts/" not in name and not name.startswith("shared/checks/"):
                    for of in CONTRACT.finditer(m[1]): say("contract", of[1], m.start())
            for m in TO_TABLE.finditer(code): say("table", m[1], m.start())
            kept = [(n, re.sub(r"\s+", " ", line.strip())) for n, line in enumerate(code.split("\n"), 1) if len(line.strip()) > 3]
            for n in range(len(kept) - LINES + 1):
                block = "\n".join(line for _, line in kept[n:n + LINES])
                if sum(len(line) for _, line in kept[n:n + LINES]) < 240 or sum(line.startswith(("import ", "from ", "export {", '"', "'")) for _, line in kept[n:n + LINES]) > 3: continue
                blocks.setdefault(block, {}).setdefault(place, (name, kept[n][0]))
    for its in blocks.values():
        if len(its) > 1:
            key = " and ".join(sorted({os.path.basename(f) for f, _ in its.values()}))
            for place, (name, line) in its.items(): out["copy", key].setdefault(place, "%s:%d" % (name, line))
    contracts = {c for (sort, c) in out if sort == "contract"}
    made = {os.path.basename(d): d for d, _, _ in os.walk(root) if os.path.basename(d) in contracts and "node_modules" not in d}
    for c in contracts:
        if c not in made or MANY.search(read(made[c], "README.md")): del out["contract", c]
    return out, sorted(by)


WRONG = {"channel": "«%s» is written by %s", "contract": "a side of %s is spoken twice: by %s", "address": "the address of %s stands in %s", "table": "the table %s is written by %s", "copy": "the same lines stand in %s: %s"}
MOST = {"contract": 2}


def faults(root):
    said, places = said_by(root)
    reasons = {(place, os.path.normpath(m[1])) for place in places for m in REASON.finditer(read(root, place, "README.md"))}
    used = set()
    for (sort, thing), its in sorted(said.items()):
        if len(its) <= MOST.get(sort, 1): continue
        groups = [{place} for place in its]
        for a, b in reasons:
            if a in its and b in its:
                used.add((a, b))
                one, two = (next(g for g in groups if x in g) for x in (a, b))
                if one is not two: groups = [g for g in groups if g is not one and g is not two] + [one | two]
        if len(groups) > MOST.get(sort, 1):
            where = next(iter(its.values()))
            for _ in range(len(groups) - MOST.get(sort, 1)): yield where, WRONG[sort] % (thing, ", ".join("%s (%s)" % (p, w.removeprefix(p + "/")) for p, w in sorted(its.items()))), (sort, thing)
    for a, b in sorted(reasons - used): yield "%s/README.md:1" % a, "says the same as %s, it reads, and it does not: take the line out" % b, (a, b)


if __name__ == "__main__": tell(faults, "nothing is said from two places without a reason")
