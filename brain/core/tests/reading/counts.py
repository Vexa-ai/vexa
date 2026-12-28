"""A count says only what the caller could read one by one.
  1 tally of a kind counts exactly the records find answers, for the writer, a reader and a stranger
  2 sum over a Holder counts only what the ledger group wrote and the caller sees; an outsider's look-alike linked to it is never summed"""
from lib import *

w = World("reading_counts"); C = Checks()
WRITER, READER, STRANGER = (w.person(600 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("writer", "reader", "stranger")))
notes = [new(w, WRITER, {"kind": "Note", "n": i}) for i in range(40)]
for n in notes[::4]: w.link(WRITER, READER, n, SEE)
for n in notes[::10]: w.run(WRITER, "SELECT core_end(%s, 'done')", (n,))

TALLY = "SELECT core_tally('Note', NULL, NULL, NULL, NULL, NULL, NULL, 200, 100000, 100)"
total = lambda who: sum(b["n"] for b in w.run(who, TALLY)[0][0]["buckets"])
for who, name in ((WRITER, "writer"), (READER, "reader"), (STRANGER, "stranger")):
    C.add("1 %s: tally counts what find answers" % name, total(who) == len(find(w, who, "Note")), w.run(who, TALLY)[0][0])

LEDGER_ADMIN, BOT, OUTSIDER = (w.person(650 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("ledger admin", "ledger bot", "outsider")))
ledger = new(w, LEDGER_ADMIN, {"kind": "Group", "name": "ledger"}); w.join(LEDGER_ADMIN, BOT, ledger)
holder = new(w, LEDGER_ADMIN, {"kind": "Holder", "name": "an invented holder"}); w.link(LEDGER_ADMIN, OUTSIDER, holder, SEE)
w.link(LEDGER_ADMIN, ledger, holder, CHANGE)                                      # the ledger files into its holder
w.link(LEDGER_ADMIN, OUTSIDER, ledger, SEE)                                       # the outsider is shown the ledger: from here its sums answer
for amount in (5, 7):
    g = new(w, BOT, {"kind": "Grant", "amount": amount}); w.link(BOT, g, holder, IN); w.link(BOT, OUTSIDER, g, SEE)
fake = new(w, OUTSIDER, {"kind": "Grant", "amount": 1000})
w.act(OUTSIDER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (fake, holder))   # may be refused; either way it must not count
SUM = "SELECT total, counted FROM core_sum(%s, 5::smallint, false, 'amount', %s, 'Grant')"
C.add("2 the holder's sum is what the ledger wrote: 12 over 2", [tuple(map(float, r[:2])) for r in w.run(OUTSIDER, SUM, (holder, ledger))] == [(12.0, 2.0)], w.run(OUTSIDER, SUM, (holder, ledger)))
C.add("2 a stranger who may not see the holder gets no row", w.run(STRANGER, SUM, (holder, ledger)) == [])

finish("reading_counts", C, "counts say only what the caller could read one by one")
