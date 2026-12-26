"use strict";
// node brain/packages/shell/tests/checked_test.js · a Wiki statement's one test over its live places and cited sources
// (lt le gt ge eq, same, exists, not_ended, as_written), and the keyed `checked` write every reader can make, once.
const S = require("../ui/statements.js");
let bad = 0;
const ok = (name, got, want) => { const y = JSON.stringify(got) === JSON.stringify(want); if (!y) bad++; console.log((y ? "ok   " : "FAIL ") + name + (y ? "" : " " + JSON.stringify(got))) };
const st = (test, as_written) => ({ id: "s1", rev: 4, text: "Ruth has had {calls} calls; the project is at {stage}.", test, as_written: as_written || { calls: 7, stage: "pilot" } });
const V = { calls: { value: 9, n: 9 }, stage: { value: "pilot", ids: ["d1"] }, all: { value: 20, n: 20 } };

ok("ge as_written: a count that grew is still true", S.test(st({ op: "ge", left: "calls", right: "as_written" }), V).state, "true");
ok("ge as_written: one that fell is stale, was and now", S.test(st({ op: "ge", left: "calls", right: "as_written" }), { calls: { value: 4, n: 4 } }),
  { state: "stale", was: { calls: 7 }, now: { calls: 4 } });
ok("le a place × times", S.test(st({ op: "le", left: "calls", right: "all", times: 0.5 }), V).state, "true");
ok("lt a number, failed: was and now of both places read", S.test(st({ op: "lt", left: "calls", right: "all", times: 0.4 }), V),
  { state: "stale", was: { calls: 7, all: null }, now: { calls: 9, all: 20 } });
ok("same: the field still as written", S.test(st({ op: "same", left: "stage" }), V).state, "true");
ok("same: moved, stale, its record the source", S.test(st({ op: "same", left: "stage" }), { stage: { value: "shipped", ids: ["d1"] } }),
  { state: "stale", was: { stage: "pilot" }, now: { stage: "shipped" }, source: "d1" });
ok("a place that can't be read: Can't check, its why", S.test(st({ op: "same", left: "stage" }), { stage: { why: "cap" } }), { state: "cant", why: "cap" });
ok("an unknown op: Can't check (bad)", S.test(st({ op: "near", left: "calls", right: 1 }), V), { state: "cant", why: "bad" });
ok("a number against text: Can't check, never false", S.test(st({ op: "ge", left: "stage", right: 1 }), V), { state: "cant", why: "bad" });
ok("exists: readable, not ended", S.test(st({ op: "exists", left: { source: 2 } }), { "@2": { value: { kind: "Meeting" } } }).state, "true");
ok("exists: ended is stale", S.test(st({ op: "exists", left: { source: 2 } }), { "@2": { value: {}, ended: true } }),
  { state: "stale", was: { "@": "open" }, now: { "@": "ended" }, source: 2 });
ok("exists: unreadable is Can't check (gone), never stale", S.test(st({ op: "exists", left: { source: 2 } }), { "@2": { why: "gone" } }), { state: "cant", why: "gone" });
ok("not_ended: a final stage is stale", S.test(st({ op: "not_ended", left: { source: 1 }, right: ["shipped", "dropped"] }), { "@1": { value: { stage: "dropped" } } }),
  { state: "stale", was: { stage: null }, now: { stage: "dropped" }, source: 1 });
ok("not_ended: an open stage holds", S.test(st({ op: "not_ended", left: { source: 1 }, right: ["shipped", "dropped"] }), { "@1": { value: { stage: "pilot" } } }).state, "true");

// ── the keyed write ──
const s = st({ op: "ge", left: "calls", right: "as_written" }), stale = S.test(s, { calls: { value: 4 } });
const ops = S.checkedOps(s, stale, "2026-12-13T14:00:00Z");
ok("a first stale: one edit at the rev read, one fact", [ops[0].op, ops[0].rev, ops[0].set.checked === ops[1].body.key, ops[1].body.state, ops[1].body.was, ops[1].body.now],
  ["edit", 4, true, "stale", { calls: 7 }, { calls: 4 }]);
ok("the key: id, its words as written, the state", ops[1].body.key.split(":")[0] + ":" + ops[1].body.key.split(":")[2], "s1:stale");
const seen = Object.assign({}, s, { rev: 5, checked: ops[1].body.key });
ok("a second reader, same state: nothing to write", S.checkedOps(seen, S.test(seen, { calls: { value: 3 } }), "t"), null);
ok("a count moving inside one state: the same key", S.checkedKey(s, S.test(s, { calls: { value: 8 } })), S.checkedKey(s, S.test(s, { calls: { value: 9 } })));
ok("back to true: a new key, one write", S.checkedOps(seen, S.test(seen, { calls: { value: 8 } }), "t")[1].body.state, "true");
const rewritten = Object.assign({}, seen, { text: "Ruth has had {calls} calls.", as_written: { calls: 3 } });
ok("rewritten words: a new key even at the same state", S.checkedKey(rewritten, { state: "stale" }) !== seen.checked, true);
const onPage = S.checkedOps(Object.assign({ page: "a1" }, s), stale, "t", "a1");
ok("with its page: the same fact there, with item, in the one batch", [onPage.length, onPage[2].node, onPage[2].body.item, onPage[2].body.key === onPage[1].body.key], [3, "a1", "s1", true]);
ok("a page it is not PartOf: nothing written", S.checkedOps(Object.assign({ page: "a1" }, s), stale, "t", "a2"), null);
ok("a page with no PartOf read: nothing written", S.checkedOps(s, stale, "t", "a1"), null);
ok("no id or rev: nothing written", S.checkedOps({ text: "x" }, { state: "true" }, "t"), null);

console.log(bad ? bad + " failed" : "all passed"); process.exit(bad ? 1 : 0);
