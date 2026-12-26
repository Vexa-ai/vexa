// node brain/packages/shell/tests/timeline_test.js · the timeline's model: lanes, bars in % of a window that holds now, the untimed counted
require("./compiled.js");
const { timelineModel: model } = require("../ui/compose.js");
// the fitted window (ahead 0) unless a test names one: the window's own tests below pass ahead and behind
const timelineModel = (i, n, u, st, a, b, px, o) => model(i, n, u, st, a === undefined ? 0 : a, b, px, o);
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const T = (h, m) => Date.UTC(2026, 11, 11, h, m), iso = (h, m) => new Date(T(h, m)).toISOString();
const items = [
  { key: "a", lane: "Planting", label: "bed a", starts: iso(18, 0), ends: iso(19, 0), crit: "Yes" },
  { key: "b", lane: "Review", label: "review a", starts: iso(19, 0), ends: iso(19, 30) },
  { key: "c", lane: "Planting", label: "bed b", starts: iso(19, 0), ends: iso(20, 0), done: "done" },
  { key: "d", lane: "Planting", label: "no time", from: "", ends: iso(20, 0) },
  { key: "e", lane: "Planting", label: "backwards", starts: iso(20, 0), ends: iso(19, 0) }];
const m = timelineModel(items, T(19, 0));
ok("lanes in the order first seen", m.lanes.join() === "Planting,Review", m.lanes);
ok("an item with no time, or ending before it starts, is counted apart", m.untimed === 2 && m.bars.length === 3, m.untimed);
ok("bars in % of the window", m.bars[0].left === 0 && m.bars[0].width === 50 && m.bars[2].left === 50, m.bars);
ok("now sits inside the window", m.now === 50, m.now);
ok("crit and done marked", m.bars[0].crit && !m.bars[1].crit && m.bars[2].done, m.bars);
const late = timelineModel(items, T(21, 0));
ok("a now after every bar widens the window to hold it", late.now === 100 && late.bars[0].width < 50, late);
ok("no items: no bars, now alone", timelineModel([], T(19, 0)).bars.length === 0);
ok("no item's text is read as anything but text", typeof m.bars[0].label === "string");
const al = timelineModel([{ key: "x", lane: "L", label: "x", starts: iso(19, 0), ends: iso(20, 0) }, { key: "y", lane: "L", label: "y", starts: iso(18, 0), ends: iso(19, 0) }], T(19, 0));
ok("now and a bar starting now sit at the same % of one frame", al.now === al.bars[0].left && al.now === 50, al);
ok("ticks: round quarter hours over two hours, first at 0 and last at 100", al.ticks.length === 9 && al.ticks[0].left === 0 && al.ticks[8].left === 100, al.ticks);
ok("a span past a day says the day", timelineModel([{ key: "z", lane: "L", label: "z", starts: iso(0, 0), ends: new Date(T(0, 0) + 2 * 864e5).toISOString() }], T(1, 0), [], "", 0).days === true && !al.days);
ok("a dropped item is left out, not drawn", timelineModel([{ key: "d", lane: "L", label: "d", starts: iso(18, 0), ends: iso(19, 0), off: "dropped" }], T(19, 0)).bars.length === 0);
const css = require("./source.js").css(/shell-timeline/);
ok("never red: the timeline uses no danger colour (late is --chart-bad)", css.length > 500 && !/danger/.test(css) && /\.shell-timeline-late \{[^}]*--chart-bad/.test(css), css);
ok("ticks, bars and now share the tracks' column of one grid (name 120px | track | later)", /\.shell-timeline-grid \{[^}]*grid-template-columns: 120px minmax\(0, 1fr\)/.test(css));
const apart = (days) => { const st = T(18, 0), tk = timelineModel([{ key: "s", lane: "L", label: "s", starts: new Date(st).toISOString(), ends: new Date(st + days * 864e5).toISOString() }], st + 3600e3, [], "", 0).ticks;
  return { tk, ok: tk.length >= 2 && tk.every((k, i) => i === 0 || k.left - tk[i - 1].left >= 60 / 640 * 100) && tk.every((k) => /^[A-Z][a-z]{2} \d{1,2}$/.test(k.label)) } };
const d2 = apart(2), d10 = apart(10);
ok("2 days: ticks at midnights, the day alone, at least 60px apart at 640px", d2.ok, d2.tk);
ok("10 days: every second day at most 7 labels, at least 60px apart at 640px", d10.ok && d10.tk.length <= 7, d10.tk);
ok("under a day: time-only ticks", al.ticks.length >= 5 && al.ticks.every((k) => /^\d\d:\d\d$/.test(k.label)), al.ticks);
// real times from the server's write, late bars run to now, a quiet plan says so
const run = timelineModel([{ key: "r", lane: "L", label: "r", starts: iso(18, 0), ends: iso(19, 0), going: "running", at: iso(18, 30) }], T(20, 0));
ok("a going item starts at its write (its real start) and, past its planned end, is late and runs to now",
   run.bars[0].from === T(18, 30) && run.bars[0].to === T(20, 0) && run.bars[0].late === true, run.bars);
const ontime = timelineModel([{ key: "r", lane: "L", label: "r", starts: iso(18, 0), ends: iso(21, 0), going: "running", at: iso(18, 30) }], T(20, 0));
ok("a going item still inside its plan keeps its planned end and is not late", ontime.bars[0].to === T(21, 0) && !ontime.bars[0].late, ontime.bars);
const fin = timelineModel([{ key: "f", lane: "L", label: "f", starts: iso(18, 0), ends: iso(19, 0), done: "done", going: "done", at: iso(19, 40) }], T(20, 0));
ok("a done item ends at its write (its real finish), not its planned end", fin.bars[0].to === T(19, 40) && !fin.bars[0].late, fin.bars);
const nostart = timelineModel([{ key: "n", lane: "L", label: "n", going: "running", at: iso(19, 0) }], T(20, 0));
ok("a going item with no plan at all is still drawn, from its start to now", nostart.bars.length === 1 && nostart.untimed === 0 && nostart.bars[0].to === T(20, 0), nostart);
const later = timelineModel([{ key: "r", lane: "L", label: "r", starts: iso(18, 0), ends: iso(19, 0), going: "running", at: iso(18, 30) }], T(20, 30));
ok("as the clock moves, a late bar grows with it", later.bars[0].to === T(20, 30) && later.bars[0].width >= run.bars[0].width, [run.bars[0], later.bars[0]]);
const both = timelineModel([{ key: "b", lane: "L", label: "b", starts: iso(20, 15), ends: iso(20, 30), done: "running", going: "running", at: iso(20, 16) }], T(20, 45));
ok("a page passing its stage as both done and going: running is not done; it is late and runs 20:16 to now",
   both.bars[0].done === false && both.bars[0].late === true && both.bars[0].from === T(20, 16) && both.bars[0].to === T(20, 45), both.bars);
const bothDone = timelineModel([{ key: "b", lane: "L", label: "b", starts: iso(20, 15), ends: iso(20, 30), done: "done", going: "done", at: iso(20, 40) }], T(20, 45));
ok("stage done as both: done, ends at its real finish, not late", bothDone.bars[0].done === true && !bothDone.bars[0].late && bothDone.bars[0].to === T(20, 40), bothDone.bars);
const planned = timelineModel([{ key: "p", lane: "L", label: "p", starts: iso(21, 0), ends: iso(22, 0), done: "planned", going: "planned", at: iso(20, 0) }], T(20, 45));
ok("stage planned as both: keeps its planned times", planned.bars[0].from === T(21, 0) && planned.bars[0].to === T(22, 0) && !planned.bars[0].done && !planned.bars[0].late, planned.bars);
const q = timelineModel([{ key: "a", lane: "L", label: "a", starts: iso(18, 0), ends: iso(19, 0), at: iso(19, 20) }], T(20, 10), [{ at: iso(19, 0) }]);
ok("no write for 50 min: stale, and it says how long", q.stale === true && q.quiet === 50, q);
const fresh = timelineModel([{ key: "a", lane: "L", label: "a", starts: iso(18, 0), ends: iso(19, 0), at: iso(19, 20) }], T(20, 10), [{ at: iso(20, 0) }]);
ok("a log entry 10 min ago counts as an update: not stale", fresh.stale === false && fresh.quiet === 10, fresh);
ok("stale minutes can be set", timelineModel([{ key: "a", lane: "L", label: "a", starts: iso(18, 0), ends: iso(19, 0), at: iso(20, 0) }], T(20, 10), [], "5").stale === true);
// states drawn apart: each a state of its own, a class and a mark that reads without colour
const st = timelineModel([
  { key: "d", lane: "A", label: "d", starts: iso(18, 0), ends: iso(19, 0), done: "done", at: iso(19, 0) },
  { key: "r", lane: "B", label: "r", starts: iso(19, 0), ends: iso(21, 0), going: "running", at: iso(19, 30) },
  { key: "l", lane: "C", label: "l", starts: iso(18, 0), ends: iso(19, 0), going: "running", at: iso(18, 10) },
  { key: "p", lane: "D", label: "p", starts: iso(21, 0), ends: iso(22, 0) },
  { key: "w", lane: "Owner", label: "w", starts: iso(19, 30), ends: iso(19, 40) }], T(20, 0), [], "", 0, 15, 560, { top: "Owner" });
ok("each bar has one state: done, running, late, planned, and waiting for a top lane's job past its start", st.bars.map((x) => x.state).join() === "done,running,late,planned,waiting", st.bars);
ok("the model names its states once, the worst first", JSON.stringify(st.states) === JSON.stringify(["waiting", "late", "running", "planned", "done"]) && st.used.length === 5, st.states);
ok("a top lane is drawn first", st.lanes[0] === "Owner", st.lanes);
const rule = (c) => (css.match(new RegExp("\\.shell-timeline-" + c + " \\{([^}]*)\\}")) || [])[1] || "";
const mark = (c) => (css.match(new RegExp("\\.shell-timeline-" + c + "::before[^{]*\\{[^}]*content: \"([^\"]+)\"")) || [])[1];
ok("legible without colour: running, done, late and waiting each lead with a different mark", new Set(["running", "done", "late", "waiting"].map(mark)).size === 4 && mark("done") === "✓", ["running", "done", "late", "waiting"].map(mark));
ok("the ✓ is not struck with its words", /\.shell-timeline-done::before[^{]*\{[^}]*text-decoration: none/.test(css));
ok("and differ by edge: planned dashed and empty, running a blue edge, late a plum edge, waiting amber",
   /dashed/.test(rule("planned")) && /transparent/.test(rule("planned")) && /--chart-going/.test(rule("running")) &&
   /--chart-bad/.test(rule("late")) && /--chart-warn/.test(rule("waiting")), [rule("planned"), rule("waiting")]);
ok("each state has its look in shell.css, once", st.states.every((k) => (css.match(new RegExp("\\.shell-timeline-" + k + " \\{", "g")) || []).length === 1));
const comp = require("fs").readFileSync(require("path").join(__dirname, "..", "ui", "compose.js"), "utf8"), draw = comp.slice(comp.indexOf('n.c === "timeline"'), comp.indexOf('n.c === "steps"'));
const pkgsrc = require("./source.js").source;
ok("each state, the finish mark and the folds have their words in ShellWords", ["planned", "running", "done", "late", "waiting", "crit", "now", "later", "earlier", "jobs"].every((k) => new RegExp("timeline_" + k + ' = "').test(pkgsrc)));
ok("the legend shows the states on the page, from the bars' own classes", /tm\.used\.concat/.test(draw) && /shell-timeline-swatch " \+/.test(draw));
ok("a bar carries its state as a class and in words (title, aria-label)", /shell-timeline-" \+ x\.state/.test(draw) && /aria-label", tlTitle/.test(draw));
// a lane is the part of its name before the fold
const fo = timelineModel([{ key: "a", lane: "Planting · review", label: "a", starts: iso(19, 0), ends: iso(19, 30) }, { key: "b", lane: "Planting", label: "b", starts: iso(19, 0), ends: iso(19, 30) }], T(19, 0), [], "", 0, 15, 560, { fold: " · " });
ok("a fold puts “Planting · review” in Planting's row, its whole name kept for the hover", fo.lanes.join() === "Planting" && fo.bars[0].who === "Planting · review", fo.lanes);
// parallel jobs of one who stack into rows of its lane, never on top of each other
const par = timelineModel([
  { key: "a", lane: "W", label: "a", starts: iso(18, 0), ends: iso(19, 0) },
  { key: "b", lane: "W", label: "b", starts: iso(18, 30), ends: iso(19, 30) },
  { key: "c", lane: "W", label: "c", starts: iso(18, 45), ends: iso(19, 15) },
  { key: "d", lane: "W", label: "d", starts: iso(19, 0), ends: iso(20, 0) },
  { key: "e", lane: "V", label: "e", starts: iso(18, 0), ends: iso(19, 0) }], T(19, 0));
const rowOf = (k) => par.bars.find((x) => x.key === k).row;
ok("overlapping spans of one who take rows 0, 1, 2", rowOf("a") === 0 && rowOf("b") === 1 && rowOf("c") === 2, par.bars);
ok("a job starting as another ends reuses its row", rowOf("d") === 0, par.bars);
ok("the lane is as tall as its rows; another who keeps one row", par.rows.W === 3 && par.rows.V === 1 && rowOf("e") === 0, par.rows);
const clash = (bs) => bs.filter((x) => !x.folded).some((x, i, a) => a.some((y, j) => i < j && x.lane === y.lane && x.row === y.row && x.a < y.b && y.a < x.b));
ok("no two bars of one lane and row overlap where drawn", !clash(par.bars) && !clash(st.bars));
// past three rows: the rest gather, each run of overlapping ones one span on the last row
const many = timelineModel([0, 1, 2, 3, 4, 5].map((i) => ({ key: "k" + i, lane: "P", label: "job " + i, starts: iso(19, i), ends: iso(19, 40 + i) })).concat(
  [{ key: "z", lane: "P", label: "z", starts: iso(19, 30), ends: iso(19, 45), going: "running", at: iso(19, 30) }]), T(19, 30), [], "", 75, 30, 560);
ok("a lane takes three rows at most", many.rows.P === 3, many.rows);
ok("the jobs past them are one span on the last row, its count, time and worst state", many.spans.length === 1 && many.spans[0].row === 2 && many.spans[0].items.length === 5 &&
   many.spans[0].state === "running" && many.bars.filter((x) => x.folded).length === 5, many.spans);
ok("a span opens to its jobs, each with its mark, time and words", /shell-timeline-span/.test(draw) && /L\.timeline_jobs/.test(draw) && /tlLine/.test(draw));
ok("no two drawn things in a row overlap", !clash(many.bars.concat(many.spans)));
const od = timelineModel([0, 1, 2].map((i) => ({ key: "d" + i, lane: "P", label: "done " + i, starts: iso(19, 0), ends: iso(19, 20), done: "done", at: iso(19, 20) })).concat(
  [{ key: "o", lane: "P", label: "open", starts: iso(19, 5), ends: iso(19, 50) }]), T(19, 30), [], "", 75, 30, 560);
ok("open jobs take the rows first; done ones fill what is left", od.bars.find((x) => x.key === "o").row === 0 && !od.bars.find((x) => x.key === "o").folded, od.bars);
const far2 = timelineModel([0, 1, 2, 3, 4, 5, 6, 7].map((i) => ({ key: "f" + i, lane: "P", label: "far job " + i, starts: iso(19, i * 30), ends: iso(19, i * 30 + 2) })), T(19, 0), [], "", 600, 0, 560);
ok("a span gathers only jobs whose bars overlap, never a chain past its own words (150 px)", far2.spans.every((c) => c.items[c.items.length - 1].from - c.from <= 600 * 60e3 * 150 / 560), far2.spans.map((c) => [c.items.length, (c.to - c.from) / 60e3]));
// the window: now -15 min to now +75 min on round quarter hours; jobs outside it listed beside the lane
const far = model([
  { key: "n", lane: "A", label: "Sow seeds", starts: iso(21, 50), ends: iso(22, 40) },
  { key: "x", lane: "A", label: "Check labels", starts: iso(22, 0), ends: iso(23, 50) },
  { key: "e", lane: "A", label: "Fill tray 1", starts: iso(20, 0), ends: iso(21, 0), done: "done", at: iso(21, 0) },
  { key: "f", lane: "F", label: "late job", starts: iso(23, 50), ends: iso(24, 14) },
  { key: "g", lane: "F", label: "another", starts: iso(23, 30), ends: iso(24, 30) }], T(22, 7));
const fb = (k) => far.bars.find((x) => x.key === k);
ok("by default the window runs from now -15 min to now +75 min", far.win && far.from === T(21, 52) && far.to === T(23, 22), [far.from, far.to]);
ok("ticks on round quarter hours, 22:00 to 23:15", far.ticks.map((k) => k.label).join() === "22:00,22:15,22:30,22:45,23:00,23:15", far.ticks);
ok("the jobs after it are one list beside their lane, the nearest first", far.later.F.map((x) => x.key).join() === "g,f" && fb("f").later && far.anyLater, far.later);
ok("the jobs that ended before it are one list under the lane's name", far.earlier.A.map((x) => x.key).join() === "e" && fb("e").earlier, far.earlier);
ok("a job crossing an edge is cut there, its real times kept", fb("x").cut && fb("n").cut && fb("x").left + fb("x").width <= 100.01 && fb("x").to === T(23, 50), [fb("x"), fb("n")]);
ok("the later list says how many and the nearest; the earlier list how many", /L\.timeline_later\.replace\("\{n\}", lat\.length\) \+ " · " \+ hhmm\(lat\[0\]\.from\)/.test(draw) && /L\.timeline_earlier/.test(draw));
ok("ahead 0 fits every job, nothing listed apart", model(far.bars, T(22, 7), [], "", 0).win === false && !model(far.bars, T(22, 7), [], "", 0).anyLater);
const wd = (a) => timelineModel([{ key: "d", lane: "A", label: "d", starts: iso(21, 50), ends: iso(22, 0), done: "done", at: iso(22, 0) }, { key: "o", lane: "A", label: "o", starts: iso(21, 50), ends: iso(22, 30) }], T(22, 7), [], "", a, 60);
ok("past two hours ahead the done jobs join the earlier list; the next hour keeps them in the rows", wd(600).earlier.A.map((x) => x.key).join() === "d" && wd(0).earlier.A.length === 1 && !wd(75).earlier.A.length && !wd(600).bars.find((x) => x.key === "o").earlier, wd(600).earlier);
ok("a span says how many and when, whole: its worst job's words on hover", /L\.timeline_jobs\.replace\("\{n\}", x\.items\.length\) \+ " " \+ tlWhen\(x\), title: x\.text/.test(draw) && /\.shell-timeline-span \{[^}]*min-width: max-content/.test(css));
ok("ahead and behind can be set", model([], T(22, 7), [], "", 30, 0).from === T(22, 7) && model([], T(22, 7), [], "", 30, 0).to === T(22, 37));
ok("ten hours ahead: ticks every hour", model([], T(22, 0), [], "", 600, 60).ticks.every((k) => /:00$/.test(k.label)));
ok("zooms are buttons that set behind and ahead and lay it out again", /shell-timeline-zoom/.test(draw) && /tlBehind = z\.behind; tlAhead = z\.ahead/.test(draw) && /aria-pressed/.test(draw));
ok("a fold kept open stays open as the clock lays it out again", /details\[open\]/.test(draw) && /open\[cls \+ head\.key\]/.test(draw));
// a short job: a dot, its words beside it
const sh = model([{ key: "s", lane: "S", label: "Owner: press the green button now", starts: iso(22, 0), ends: iso(22, 5) },
  { key: "t", lane: "S", label: "t", starts: iso(22, 6), ends: iso(22, 30) }, { key: "l", lane: "S", label: "l", starts: iso(22, 40), ends: iso(23, 10) }], T(22, 7));
const sb = (k) => sh.bars.find((x) => x.key === k);
ok("a bar too narrow for its mark and words is a dot; a wide one keeps its words in it", sb("s").short && !sb("l").short, sh.bars);
ok("a dot's words keep their room: the next job of that who takes another row", sb("s").row !== sb("t").row, sh.bars);
ok("a dot draws no letters in it; its words beside it, who · what on hover", /if \(!x\.short\) bar\.textContent = x\.text/.test(draw) && /shell-timeline-aside/.test(draw) && /x\.who \+ " · "/.test(draw));
ok("a job's few words: its short, else the title after a “Who:” and its first four words", sb("s").text === "press the green button" && model([{ key: "q", lane: "Q", label: "long title here", short: "Review 5", starts: iso(22, 0), ends: iso(22, 30) }], T(22, 7)).bars[0].text === "Review 5");
ok("bars have a min width; lane names wrap, never cut", /\.shell-timeline-bar \{[^}]*min-width: 16px/.test(css) && /\.shell-timeline-name \{[^}]*overflow-wrap: anywhere/.test(css));
ok("a top lane's name says when it is waited on", /shell-timeline-waits/.test(draw) && /L\.timeline_waiting/.test(draw));
ok("the page measures its track and lays out again (first frame, resize, the clock); gone, both stop", /requestAnimationFrame\(tlFirst\)/.test(draw) && /tlRo = new ResizeObserver\([\s\S]*?\); tlRo\.observe\(e\)/.test(draw) && /tlRo\.disconnect\(\)/.test(draw) && /setInterval/.test(draw));

// a lane's track takes the height of its rows, in code: never behind a comment on the same line
{ const cs = require("fs").readFileSync(require("path").join(__dirname, "../ui/compose.js"), "utf8").split("\n").filter(function (l) { return l.indexOf('"shell-timeline-track"') >= 0 });
  ok("a lane's track sets its height in code, not in a comment", cs.length > 0 && cs.every(function (l) { var c = l.indexOf("//"), h = l.indexOf('"height:"'); return h >= 0 && (c < 0 || h < c) }), cs); }

// the plan never contradicts now: done ends at its real finish, running starts at its real begin, a missed start slides
{ const now = T(12, 0), S = { slide: "on" }, pick = (m, k) => m.bars.find((x) => x.key === k);
  const items = [{ key: "d", lane: "A", label: "d", starts: iso(11, 30), ends: iso(13, 0), done: "done", at: iso(11, 23) },
                 { key: "r", lane: "A", label: "r", starts: iso(12, 30), ends: iso(13, 0), going: "running", at: iso(11, 40) },
                 { key: "p", lane: "B", label: "p", starts: iso(11, 40), ends: iso(12, 0) },
                 { key: "f", lane: "B", label: "f", starts: iso(12, 30), ends: iso(12, 50) }];
  const sm = timelineModel(items, now, [], 20, 75, 15, 560, S);
  ok("done ends at its real finish, never right of now", pick(sm, "d").to === T(11, 23) && pick(sm, "d").to <= now, pick(sm, "d"));
  ok("running starts at its real begin and runs to at least now", pick(sm, "r").from === T(11, 40) && pick(sm, "r").to >= now, pick(sm, "r"));
  ok("slide on: a planned job past its start is drawn from now, its length kept, and late", pick(sm, "p").from === now && pick(sm, "p").to === now + 20 * 60e3 && pick(sm, "p").state === "late", pick(sm, "p"));
  ok("slide on: a planned job still ahead keeps its times", pick(sm, "f").from === T(12, 30) && pick(sm, "f").state === "planned", pick(sm, "f"));
  ok("slide off: a planned job keeps its times as before", pick(timelineModel(items, now, [], 20, 75, 15, 560, {}), "p").from === T(11, 40));
  ok("the Shell passes slide through from the page", /slide: val\(p\.slide\) === "on"/.test(draw) && /slide = Text\(\)/.test(pkgsrc)); }

// a linked record's row carries the server's last write on it (at): without it a done job kept its planned end, in the future
{ const host = require("fs").readFileSync(require("path").join(__dirname, "..", "ui", "host.js"), "utf8");
  ok("every link end and filed record a view row is built from carries its at", (host.match(/body: parse\(l\.node\.body\) \|\| \{\}, at: l\.node\.at/g) || []).length === 3
     && /\|\| \{\}, at: x\.at, rev: x\.rev, by: x\.by \} \}\);/.test(host) && /var it = \{ id: String\(x\.id\), body: b, at: x\.at/.test(host)); }

// slide: a who's chained jobs move together: pushed when the one before runs late, pulled to now when it finished early
{ const now = T(12, 0), S = { slide: "on" };
  const c = timelineModel([{ key: "a", lane: "A", label: "a", starts: iso(11, 30), ends: iso(11, 50), going: "running", at: iso(11, 30) },
                           { key: "b", lane: "A", label: "b", starts: iso(11, 50), ends: iso(12, 10) },
                           { key: "c", lane: "A", label: "c", starts: iso(12, 10), ends: iso(12, 20) },
                           { key: "x", lane: "B", label: "x", starts: iso(11, 0), ends: iso(11, 40), done: "done", at: iso(11, 20) },
                           { key: "y", lane: "B", label: "y", starts: iso(12, 40), ends: iso(13, 0) },
                           { key: "z", lane: "B", label: "z", starts: iso(11, 40), ends: iso(12, 30) },
                           { key: "q", lane: "C", label: "q", starts: iso(11, 0), ends: iso(11, 30), done: "done", at: iso(11, 15) },
                           { key: "r", lane: "C", label: "r", starts: iso(13, 0), ends: iso(13, 20) }], now, [], 20, 75, 15, 560, S);
  const g = (k) => c.bars.find((x) => x.key === k);
  ok("a late running job pushes the next of its who to after it, its length kept, late", g("b").from === now && g("b").to === now + 20 * 60e3 && g("b").state === "late", g("b"));
  ok("and the one after that follows", g("c").from === g("b").to && g("c").to === g("c").from + 10 * 60e3, g("c"));
  ok("an early finish pulls the next planned job forward to now", g("z").from === now && g("z").to === now + 50 * 60e3, g("z"));
  ok("a job not chained to the one before keeps its time", g("r").from === T(13, 0) && g("y").from === T(12, 40), [g("r"), g("y")]);
  const e = timelineModel([{ key: "d", lane: "D", label: "d", starts: iso(11, 40), ends: iso(12, 20), done: "done", at: iso(11, 55) },
                           { key: "e", lane: "D", label: "e", starts: iso(12, 20), ends: iso(12, 40) }], now, [], 20, 75, 15, 560, S).bars.find((x) => x.key === "e");
  ok("finished early: the next job, still ahead, starts now instead, not late", e.from === now && e.to === now + 20 * 60e3 && e.state === "planned", e); }

console.log(fails ? fails + " failed" : "all passed"); process.exit(fails ? 1 : 0);
