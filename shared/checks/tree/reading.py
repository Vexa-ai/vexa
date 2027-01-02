#!/usr/bin/env python3
"""What a reader would stumble over, as far as its form gives it away: one file, one table at a time.

  head        the first lines of a file say what it is for
  long        a file over 300 lines says there, with the word «lines», «split» or «one file», why it is not split
  order       in Python, what others call stands above what only this file uses: the first function is no _private one
  swallowed   an error that is caught and answered with nothing has a comment beside it that says why nobody need hear of it
  code        no name of a file, a function or a constant holds the number of a phase, a step, a ticket or a plan
  history     no comment holds the number of a change or a ticket, a day, or who asked for it
  later       no «to do», and no file that is called old, a copy or a backup
  people      no address of a person, name of a model or price stands in the code
  number      a number that has a NAME says beside it, or above it, why it is this one and no record
  key         a column that is called after another table points at it (REFERENCES, ForeignKey), and that says what becomes of the row (ON DELETE, ondelete). Else a comment says why

How it is run, and what --since does: sources.py.
What it cannot see: whether the head is true, whether the reason is one, and everything that is wrong in good form. For that somebody reads."""
import ast
import os
import re

from sources import files, line_of, parted, tell

WHY_LONG = re.compile(r"\b(lines|split|one file)\b", re.I)
NUMBERED = re.compile(r"(?:^|[_\W])(?:phase|wave|sprint|ticket|issue|milestone|lane|adr|pr)[_-]?\d+(?![a-z])|(?:^|_)[dp]\d{2,}(?:_|$)", re.I)
MADE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|const|let|var|func|type)\s+(\w+)|^([A-Z][A-Z0-9_]+)\s*=", re.M)
HISTORY = re.compile(r"(?<![\w&/])#\d{2,}\b|\bPRs? ?#?\d+|\b(?:on|since|measured|seen|as of|by|until|before|after) 20[2-9]\d-[01]\d-[0-3]\d\b|\bfounder\b|\b(?:formerly|previously|used to be|was (?:renamed|moved here|moved from))\b|\breview(?:er)?s? (?:asked|said|found|wanted)\b", re.I)
LATER = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")
KEPT = re.compile(r"[_. -](?:old|bak|orig|deprecated|unused|copy ?\d|v\d+[_-]?(?:old|new|final))$| copy$", re.I)
PEOPLE = (("the address of a person", re.compile(r"[\w.+-]+@(?!(?:[\w-]+\.)*(?:example|test|invalid|localhost|local)\b)[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.I)),
          ("the name of a model", re.compile(r"\b(?:claude-[a-z]+-\d|claude-\d|gpt-\d|gemini-\d|o\d-mini)[\w.-]*")),
          ("a price", re.compile(r"(?<![\w$])\$\d+(?:\.\d\d)?(?![\d\w]*[})'\"]?\s*(?:,|\)|=))\s*(?:/|a |per )")))
# how long an hour is nobody could want otherwise
NUMBER = re.compile(r"^[ \t]*(?:export[ \t]+)?(?:const[ \t]+)?_?(?!(?:MINUTE|HOUR|DAY|WEEK)S?\b)([A-Z][A-Z0-9_]{2,})[ \t]*(?::[^=\n]+)?=[ \t]*[-\d][\d_.]*(?:[ \t]*[*/+-][ \t]*[\d_.]+)*[ \t]*[;,]?[ \t]*$", re.M)
STRING = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`")
NOTHING = (ast.Pass, ast.Continue, ast.Break)
ANY = {"Exception", "BaseException"}
IN_JS = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}|\.catch\(\s*(?:\(\w*\)|\w+)\s*=>\s*(?:\{\s*\}|undefined|null)\s*\)")
IN_SQL = re.compile(r"\bWHEN OTHERS THEN\s+(?:NULL\s*;)?\s*END\b", re.I)
TABLE = re.compile(r"\bCREATE TABLE (?:IF NOT EXISTS )?(?:public\.)?(\w+) \((.*?)\n\)", re.S)
COLUMN = re.compile(r"^\s*(\w+)\s*(?::[^=\n]+)?=\s*(?:mapped_column|(?:\w+\.)?Column)\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)", re.M)


def head(name, text):
    """the comment with which a file begins, below the line that says what runs it"""
    text = re.sub(r"\A#!.*\n", "", text).lstrip()
    if name.endswith(".py"):
        try: return ast.get_docstring(ast.parse(text)) or ""
        except SyntaxError: return ""
    text = re.sub(r"\A(?:['\"]use (?:client|strict|server)['\"];?|set -\S+.*|package \w+)\s*", "", text)
    begun = re.match(r"/\*.*?\*/|(?:[ \t]*(?://|--|#)[^\n]*\n?)+", text, re.S)
    return re.sub(r"[/*#\s-]+", " ", begun[0]).strip() if begun else ""


def swallowed(name, text, code, comments):
    lines = comments.split("\n")
    def told(a, b): return any(line.strip() for line in lines[max(a - 2, 0):b])
    if name.endswith(".py"):
        try: tree = ast.parse(text)
        except SyntaxError: return
        for n in ast.walk(tree):
            if not isinstance(n, ast.ExceptHandler): continue
            broad = n.type is None or getattr(n.type, "id", None) in ANY                  # a narrow one that answers None says «it is no number»: that is an answer
            if all(isinstance(s, NOTHING) or broad and isinstance(s, ast.Return) and (s.value is None or isinstance(s.value, ast.Constant) and not s.value.value) for s in n.body) \
                    and not told(n.lineno, n.end_lineno): yield n.lineno
    else:
        for m in (IN_SQL if name.endswith(".sql") else IN_JS).finditer(code):
            a, b = line_of(code, m.start()), line_of(code, m.end())
            if not told(a, b): yield a


def keys(name, text, code):
    """-> (line, what is wrong, the column)"""
    if name.endswith(".sql"):
        tables = {m[1] for m in TABLE.finditer(code)}
        says = "ON DELETE" in text.split("CREATE TABLE")[0]                     # the head of the file tells what a bare REFERENCES means
        for m in TABLE.finditer(text):
            for n, line in enumerate(m[2].split("\n")):
                column = re.match(r"\s+(\w+)\s+(uuid|bigint|int|integer|text)\b(?!\[)([^\n]*)", line)
                if not column: continue
                named = column[2] == "uuid" and column[1] != "id" or column[1].endswith("_id") or column[1] in tables
                where = line_of(text, m.start(2)) + n
                held = "REFERENCES" in column[3] or re.search(r"FOREIGN KEY \([^)]*\b%s\b" % column[1], m[2])
                if named and not held and "--" not in line: yield where, "points at another row and the database does not hold it: REFERENCES, or a comment why not", m[1] + "." + column[1]
                if "REFERENCES" in column[3] and "ON DELETE" not in column[3] and "--" not in line and not says: yield where, "does not say what becomes of the row: ON DELETE", m[1] + "." + column[1]
    if name.endswith(".py"):
        rows = text.split("\n")
        for m in COLUMN.finditer(code):
            a, b = line_of(code, m.start(1)), line_of(code, m.end())
            if any("#" in row for row in rows[max(a - 2, 0):b]): continue
            if m[1].endswith("_id") and "ForeignKey(" not in m[2]: yield a, "points at another row and the database does not hold it: ForeignKey, or a comment why not", m[1]
            if "ForeignKey(" in m[2] and "ondelete" not in m[2]: yield a, "does not say what becomes of the row: ondelete", m[1]


def of_file(name, text):
    """-> (line, what is wrong, what it is about)"""
    last = name.rsplit("/", 1)[-1]
    if not text.strip(): return
    code, comments = parted(name, text)
    begins = head(name, text)
    if not begins: yield 1, "does not say in its first lines what it is for", "head"
    long = text.count("\n")
    if long > 300 and not WHY_LONG.search(begins): yield 1, "has %d lines, and its first lines do not say why it is not split" % long, "long"
    for line in swallowed(name, text, code, comments): yield line, "catches an error and says nothing: tell it, write it down, or say in a comment why nobody need hear it", "swallowed"
    if NUMBERED.search(last): yield 1, "has the number of a plan in its name", "name"
    for m in MADE.finditer(code):
        if NUMBERED.search(m[1] or m[2]): yield line_of(code, m.start(1 if m[1] else 2)), "%s has the number of a plan in its name" % (m[1] or m[2]), m[1] or m[2]
    for m in HISTORY.finditer(comments): yield line_of(comments, m.start()), "«%s»: a comment tells no history, and not who asked" % m[0].strip(), m[0].strip().lower()
    for m in LATER.finditer(comments): yield line_of(comments, m.start()), "«%s»: nothing is kept for later" % m[0], m[0]
    if KEPT.search(os.path.splitext(last)[0]): yield 1, "is kept beside what is real, by its name", "kept"
    for m in STRING.finditer(code):
        for what, form in PEOPLE:
            for found in form.finditer(m[0]): yield line_of(code, m.start()), "«%s»: %s is a record, and no part of the code" % (found[0], what), found[0]
    rows = comments.split("\n")
    for m in NUMBER.finditer(code):
        line = line_of(code, m.start(1))
        if not any(row.strip() for row in rows[max(line - 2, 0):line]): yield line, "%s is a number, and no line beside it says why it is this one" % m[1], m[1]
    order = re.findall(r"^(?:async )?def (\w+)", code, re.M) if name.endswith(".py") else []
    if order and order[0].startswith("_") and not all(o.startswith("_") for o in order): yield 1, "begins with %s, which only this file uses: what others call comes first" % order[0], "order"
    for line, wrong, column in keys(name, text, code): yield line, "%s %s" % (column, wrong), column


def faults(root):
    for name, text in files(root).items():
        for line, wrong, about in of_file(name, text): yield "%s:%d" % (name, line), wrong, (name.rsplit("/", 1)[-1], about)


if __name__ == "__main__": tell(faults, "every file says what it is for, no error is swallowed, and no plan, person or leftover stands in the code")
