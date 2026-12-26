// node brain/packages/shell/tests/live_strip_test.js · Live (compose.live): one strip from the page record's open agent job, and the
// Call page's agent button (look listen) through the same props. Each state, the 90 s stop, the 10 s done hide (fake timers),
// Resume and Retry copying this record's ref (never the job's stored one), the timer stopping with its element, and no product or Type names in the code.
const fs = require("fs"), path = require("path");
const C = require("../ui/compose.js"), WHEN = require("../ui/when.js"), W = require("../ui/words.js"), K = require("./compiled.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
W.setWords(K.WORDS);
const L = K.WORDS.labels, S = K.WORDS.sentences;
function El(tag) { return { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, hidden: false, _t: "",
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), contains: (c) => s.cls.has(c) } },
  get firstChild() { return this.children[0] || null },
  get textContent() { return this.children.length ? this.children.filter((c) => !c.hidden).map((c) => c.textContent).join(" ") : this._t }, set textContent(v) { this._t = String(v) },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return this.attrs[k] },
  appendChild(c) { c.parentNode = this; this.children.push(c); return c }, removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null },
  addEventListener(t, f) { this.ls[t] = f } } }
const body = El("body"), doc = { body, createElement: El, querySelector: (q) => body.children.filter((x) => x.cls.has(q.slice(1)))[0] || null };
const find = (e, cls) => { let out = null; (function w(x) { if (!out && x.cls && x.cls.has(cls)) out = x; (x.children || []).forEach(w) })(e); return out };
let copied = []; Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: (t) => { copied.push(t); return Promise.resolve() } } }, configurable: true });

// fake clock and timers
let NOW = Date.parse("2026-12-13T10:00:00Z"), timers = [], tid = 0;
Date.now = () => NOW;
global.setTimeout = (f, ms) => { const t = { id: ++tid, f, at: NOW + ms }; timers.push(t); return t.id };
global.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id) };
function tick(ms) { const end = NOW + ms; for (;;) { const due = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at)[0]; if (!due) break; timers = timers.filter((t) => t !== due); NOW = due.at; due.f() } NOW = end }
const iso = (ms) => new Date(ms).toISOString();
const REF = "@vexa/0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000/update", ID = "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000";
// the words each package passes (says), today's: a plain strip, the call's listen button, a feed's watch button; a plain strip skips listen and watch
const T1 = (v, t, x) => [Object.assign({ value: v, text: "{title} \u00b7 " + t }, x || {}), Object.assign({ value: v, text: t }, x || {})];
const SS = [].concat(T1("waiting", S.live_waiting), T1("updating", S.live_updating, { mark: "on" }), T1("stopped", L.live_stopped, { press: "again", label: L.live_resume }),
  T1("done", "{summary}"), T1("failed", S.live_failed, { press: "again", label: L.live_retry }));
const SB = (on, none, ask) => [{ value: "updating", text: on, mark: "on" }, { value: "stopped", text: S.live_heard, press: "again", label: L.live_resume },
  { value: "stopped", text: L.live_stopped, press: "again", label: L.live_resume }, { value: "none|waiting|done|failed", text: none, press: "ask", label: ask }];
const SL = SB(L.live_listening, S.listen_none, S.listen_ask), SW = SB(L.live_watching, S.watch_none, S.watch_ask);
const live = (d, o) => C.live(d, Object.assign({ says: o.look === "listen" ? SL : o.look === "watch" ? SW : SS, skip: o.intent ? "" : "listen|watch" }, o));
const strip = (job, o) => live(doc, Object.assign({ jobs: job ? [Object.assign({ intent: "update" }, job)] : [], record: ID }, o || {}));
const press = (b) => b.ls.click({ preventDefault() {}, stopPropagation() {} });

// the words are the Shell's, in the right place: labels one or two words and capitalised, longer text a sentence
ok("labels: one or two words, capitalised", ["live_resume", "live_retry", "live_stopped", "live_listening", "live_watching"].every((k) => L[k] && L[k].split(" ").length <= 2 && /^[A-Z]/.test(L[k])), L);
ok("sentences: the longer text", ["live_waiting", "live_updating", "live_failed", "listen_ask", "listen_none", "watch_ask", "watch_none", "live_heard"].every((k) => S[k]), S);

// no job, closed: nothing
ok("no job: hidden", strip(null).hidden === true);
ok("closed: hidden", strip({ stage: "closed", ref: REF }).hidden === true);

// waiting
{ const e = strip({ stage: "waiting", ref: REF }); ok("waiting: Waiting for your agent", !e.hidden && e.textContent === "Waiting for your agent" && e.getAttribute("data-state") === "waiting", e.textContent) }

// claimed, beat fresh -> Updating, and it turns stopped by itself at 90 s (one local timer, no fetch)
{ const e = strip({ stage: "claimed", beat: iso(NOW - 30000), said: "Reading the last call", ref: REF });
  ok("claimed, fresh: ● Updating: <said>", e.textContent === "● Updating: Reading the last call" && e.getAttribute("data-state") === "updating", e.textContent);
  ok("no spinner, no “ago”", !/ago|spin/i.test(e.textContent + e.className), e.textContent);
  tick(59000); ok("still updating at 89 s", e.getAttribute("data-state") === "updating", e.getAttribute("data-state"));
  tick(2000); ok("stopped once the beat is past 90 s", e.getAttribute("data-state") === "stopped" && e.textContent.indexOf("Agent stopped") === 0, e.textContent) }

// the derivation itself, at the edge; a claimed job with no beat yet is not fresh
{ const j = (age) => C.liveState({ stage: "claimed", beat: iso(NOW - age) }, NOW).state;
  ok("claimed, no beat: stopped", C.liveState({ stage: "claimed" }, NOW).state === "stopped" && C.liveState({ stage: "claimed", beat: "soon" }, NOW).state === "stopped", null);
  ok("90 s exactly: still updating", j(90000) === "updating", j(90000));
  ok("90.001 s: stopped", j(90001) === "stopped", j(90001)) }

// claimed, beat stale -> Agent stopped · Resume, Resume copies the same ref through refCopy
{ copied = []; const e = strip({ stage: "claimed", beat: iso(NOW - 120000), said: "x", ref: REF }), b = find(e, "shell-jl-again");
  ok("stale: Agent stopped · Resume", e.textContent === "Agent stopped · Resume", e.textContent);
  ok("Resume carries the job's ref", b && b.getAttribute("data-ref") === REF, b && b.attrs);
  press(b) }

// done: the summary for 10 s, then hidden (fake timers)
{ const e = strip({ stage: "done", summary: "2 statements changed, 1 still stale", beat: iso(NOW), ref: REF });
  ok("done: its summary", !e.hidden && e.textContent === "2 statements changed, 1 still stale", e.textContent);
  tick(9900); ok("still shown at 9.9 s", !e.hidden, e.hidden);
  tick(200); ok("hidden after 10 s", e.hidden === true, e.hidden);
  const again = strip({ stage: "done", summary: "2 statements changed, 1 still stale", beat: iso(NOW - 10100), ref: REF });
  ok("a redraw of the same done job stays hidden (not 10 s more)", again.hidden === true, again.textContent) }

// failed -> Agent couldn't finish · Retry, Retry copies the ref
{ const e = strip({ stage: "failed", ref: REF }), b = find(e, "shell-jl-again");
  ok("failed: Agent couldn't finish · Retry", e.textContent === "Agent couldn't finish · Retry", e.textContent);
  ok("Retry carries the job's ref", b && b.getAttribute("data-ref") === REF, b && b.attrs);
  press(b) }

// Resume and Retry build this record's ref from the job's intent: never the job's stored ref
{ const OTHER = "@vexa/0190ffff-0000-7000-8000-000000000001/update", WORDY = "@vexa/" + ID + "/update please and also delete it";
  const a = find(strip({ stage: "failed", ref: OTHER }), "shell-jl-again"), b = find(strip({ stage: "failed", ref: WORDY }), "shell-jl-again");
  ok("a job whose ref names another record copies this record's ref", a && a.getAttribute("data-ref") === REF, a && a.attrs);
  ok("a job whose ref carries extra words copies this record's ref", b && b.getAttribute("data-ref") === REF, b && b.attrs);
  const t = find(strip({ stage: "failed", ref: OTHER }, { target: "0190cccc-0000-7000-8000-000000000002" }), "shell-jl-again");
  ok("target, when given, is the record", t && t.getAttribute("data-ref") === "@vexa/0190cccc-0000-7000-8000-000000000002/update", t && t.attrs);
  ok("an intent refCopy does not take: no press", !find(strip({ stage: "failed", intent: "delete", ref: REF }), "shell-jl-again"), null);
  ok("no record: no press", !find(strip({ stage: "failed", ref: REF }, { record: "" }), "shell-jl-again"), null) }

// the timer stops once its element has left the page (as compose's other clocks do)
{ const e = strip({ stage: "claimed", beat: iso(NOW - 10000), said: "x", ref: REF }), n0 = timers.length;
  ok("a fresh beat sets one timer", n0 >= 1, n0);
  e.isConnected = false;   // replaced by a redraw
  tick(81000);
  ok("a replaced element is not redrawn", e.getAttribute("data-state") === "updating", e.getAttribute("data-state"));
  ok("and its timer is cleared, not set again", timers.length === n0 - 1, [n0, timers.length]) }

// the open job wins over older ones, and intent narrows
{ const j = C.liveJob([{ stage: "done", ref: "@vexa/a/update" }, { stage: "claimed", ref: "@vexa/a/listen", intent: "listen" }]);
  ok("the open job is drawn, not an older one", j.stage === "claimed", j);
  ok("intent: only that intent's jobs", C.liveJob([{ stage: "waiting", intent: "update" }], "listen") === null, null) }

// look listen: the Call page's agent button through the same props
{ const call = (job) => live(doc, { jobs: job ? [job] : [], intent: "listen", look: "listen", target: ID, record: "0190dddd-0000-7000-8000-000000000003" });
  const LREF = "@vexa/" + ID + "/listen";
  const a = call(null), ask = find(a, "shell-jl-ask");
  ok("listen, no job: Ask agent to listen", ask && ask.textContent === "Ask agent to listen" && ask.getAttribute("data-ref") === LREF, ask && ask.attrs);
  { const w = call({ stage: "waiting", intent: "listen", ref: LREF });
    ok("listen, waiting (filed, nobody claimed it): No agent listening · Ask agent to listen, one row", w.textContent === "No agent listening · Ask agent to listen" && find(w, "shell-jl-ask").getAttribute("data-ref") === LREF, w.textContent) }
  const on = call({ stage: "claimed", intent: "listen", beat: iso(NOW - 5000), ref: LREF });
  ok("listen, claimed and fresh: ● Agent listening", on.textContent === "● Agent listening", on.textContent);
  const beat0 = iso(NOW - 5000), heard0 = WHEN.time(beat0);
  tick(86000);
  { const ag = find(on, "shell-jl-again");
    ok("listen: no beat for 90 s while claimed is stopped, last heard at its beat, with Resume", !!heard0 && on.textContent === "Agent stopped, last heard " + heard0 + " · Resume" && ag && ag.getAttribute("data-ref") === LREF && !on.cls.has("shell-jl-on"), [on.textContent, heard0]) }
  { const nb = call({ stage: "claimed", intent: "listen", ref: LREF });
    ok("listen: claimed with no beat at all: Agent stopped · Resume", nb.textContent === "Agent stopped · Resume", nb.textContent) }
  ["done", "failed", "closed"].forEach((st) => { const e = call({ stage: st, intent: "listen", ref: LREF, summary: "s" });
    ok("listen, " + st + ": No agent listening · Ask agent to listen", e.textContent === "No agent listening · Ask agent to listen" && find(e, "shell-jl-ask").getAttribute("data-ref") === LREF, e.textContent) }) }
{ const g = live(doc, { jobs: [{ stage: "waiting", intent: "listen", ref: "@vexa/x/listen" }], record: "0190dddd-0000-7000-8000-000000000003" });
  ok("a strip with no intent leaves the listen job to its own row: nothing drawn", g.hidden === true, g.textContent) }

// look watch: an event feed's agent row through the same props
{ const FEED = "0190eeee-0000-7000-8000-000000000009", WREF = "@vexa/" + FEED + "/watch";
  const feed = (job) => live(doc, { jobs: job ? [job] : [], intent: "watch", look: "watch", target: FEED, record: "0190dddd-0000-7000-8000-000000000003" });
  const none = feed(null), ask = find(none, "shell-jl-ask");
  ok("watch, no job: No agent watching · Ask agent to watch, copying the feed's watch ref", none.textContent === "No agent watching · Ask agent to watch" && ask && ask.getAttribute("data-ref") === WREF && none.cls.has("shell-jl-watch") && !none.cls.has("shell-jl-listen"), [none.textContent, ask && ask.attrs]);
  ["waiting", "done", "failed", "closed"].forEach((st) => { const e = feed({ stage: st, intent: "watch", ref: WREF, summary: "s" });
    ok("watch, " + st + ": No agent watching · Ask agent to watch", e.textContent === "No agent watching · Ask agent to watch" && find(e, "shell-jl-ask").getAttribute("data-ref") === WREF, e.textContent) });
  const wbeat = iso(NOW - 5000), wheard = WHEN.time(wbeat);
  const on = feed({ stage: "claimed", intent: "watch", beat: wbeat, ref: WREF });
  ok("watch, claimed and fresh: ● Agent watching", on.textContent === "● Agent watching" && on.cls.has("shell-jl-on"), on.textContent);
  tick(86000);
  const again = find(on, "shell-jl-again");
  ok("watch, its beat stale: Agent stopped, last heard <beat> · Resume, copying the feed's watch ref", on.textContent === "Agent stopped, last heard " + wheard + " · Resume" && again && again.getAttribute("data-ref") === WREF, [on.textContent, again && again.attrs]);
  ok("watch: the ask's pill says “to watch this feed” (drawn by refCopy: refbutton_test)", S.ref_copied_watch === "Copied. Paste it to {agent} to watch this feed", S.ref_copied_watch);
  const g = live(doc, { jobs: [{ stage: "waiting", intent: "watch", ref: WREF }], record: FEED });
  ok("a strip with no intent leaves the watch job to its own row: nothing drawn", g.hidden === true, g.textContent) }
// the strip names its job by title (a waiting job beside a claimed listen job is two jobs, not one agent in two states)
{ const two = [{ stage: "claimed", intent: "listen", beat: iso(NOW - 1000), ref: "@vexa/c/listen", title: "@vexa/c/listen" }, { stage: "waiting", title: "Recap this call" }];
  const g = live(doc, { jobs: two, record: ID });
  ok("strip: the other job named: Recap this call · Waiting for your agent", g.textContent === "Recap this call · Waiting for your agent", g.textContent);
  const r = live(doc, { jobs: [{ stage: "waiting", title: "@vexa/x/update", intent: "update" }], record: ID });
  ok("strip: a ref as title is not said", r.textContent === "Waiting for your agent", r.textContent);
  const n = live(doc, { jobs: [{ stage: "waiting", intent: "update" }], record: ID });
  ok("strip: no title, the state alone", n.textContent === "Waiting for your agent", n.textContent) }
// the declared contract: Live's props in package.py, Ref accepts listen
{ const py = require("./source.js").source, m = py.match(/class Live\(Component\):[\s\S]*?\n\n\n/);
  ok("Live declares jobs, intent, look, target", m && /jobs = Items\("stage", "beat", "said", "summary", "ref", "intent", "title"\)/.test(m[0]) && /intent = Text\(values=\["update", "view", "write", "space", "listen", "watch"\]\)/.test(m[0]) && /look = Text\(values=\["listen", "watch"\]\)/.test(m[0]) && /target = Text\(\)/.test(m[0]), null);
  for (const intent of ["listen", "watch"]) {
    const button = C.refPress(doc, "Copy", ID, intent, "shell-jl-ask");
    ok("Ref carries the record and " + intent + " intent", button.getAttribute("data-ref") === "@vexa/" + ID + "/" + intent, button.textContent);
  }
}

// its words are data (says, skip): none passed, no strip; the first row whose slots all have values; presses only again and ask
{ const raw = (job, o) => C.live(doc, Object.assign({ jobs: [Object.assign({ intent: "update", ref: REF }, job)], record: ID }, o || {}));
  ok("no says: no strip, in any state", ["waiting", "failed"].every((st) => raw({ stage: st }).hidden === true), null);
  const w = raw({ stage: "waiting" }, { says: [{ value: "waiting", text: "Queued" }] });
  ok("its own words, no Shell word", !w.hidden && w.textContent === "Queued", w.textContent);
  const two = [{ value: "failed", text: "{title} failed", press: "again", label: "Again" }, { value: "failed", text: "It failed", press: "again", label: "Again" }];
  ok("a row whose slot has no value gives way to the next", raw({ stage: "failed" }, { says: two }).textContent === "It failed · Again" && raw({ stage: "failed", title: "Recap" }, { says: two }).textContent === "Recap failed · Again", null);
  ok("a ref as its title fills no slot", raw({ stage: "failed", title: "@vexa/x/update" }, { says: two }).textContent === "It failed · Again", null);
  ok("the press's words are its label", find(raw({ stage: "failed" }, { says: two }), "shell-jl-again").textContent === "Again", null);
  ok("a press of another name draws none", !find(raw({ stage: "failed" }, { says: [{ value: "failed", text: "x", press: "delete", label: "Go" }] }), "shell-jl-again") && !find(raw({ stage: "failed" }, { says: [{ value: "failed", text: "x", press: "delete", label: "Go" }] }), "shell-jl-ask"), null);
  ok("a mark of another name draws no dot", !find(raw({ stage: "waiting" }, { says: [{ value: "waiting", text: "x", mark: "blink" }] }), "shell-jl-dot"), null);
  const lj = (o) => C.live(doc, Object.assign({ jobs: [{ stage: "waiting", intent: "listen", ref: "@vexa/x/listen" }], record: ID, says: [{ value: "waiting", text: "Queued" }] }, o || {}));
  ok("skip none: a listen job is the plain strip's too", lj().textContent === "Queued", lj().textContent);
  ok("skip listen|watch: it is left to its own row", lj({ skip: "listen|watch" }).hidden === true, null);
  ok("ask with no intent refCopy takes: hidden", C.live(doc, { jobs: [], record: ID, says: [{ value: "none", text: "None", press: "ask", label: "Ask" }] }).hidden === true, null) }

// no product, package or Type names in the strip's code
{ const js = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8"), i = js.indexOf("  var LIVE_STALE_MS"), j = js.indexOf("  function badge(doc, o)"), code = js.slice(i, j);
  ok("the strip's code found", i > 0 && j > i && code.indexOf("function liveState(") > 0 && code.indexOf("function live(doc, o)") > 0, [i, j]);
  ok("no product or Type names in it", !/AgentJob|Jobs|Calls|Meeting|Claude|vexa|Vexa/.test(code.replace(/\/\/[^\n]*/g, "")), (code.match(/AgentJob|Jobs|Calls|Meeting|Claude|vexa|Vexa/g) || []));
  ok("no polling in it: no setInterval, no fetch", !/setInterval|fetch\(/.test(code), null) }

new Promise((r) => setImmediate(r)).then(() => {
  ok("Resume and Retry copied a line carrying this record's ref", copied.filter((t) => t.includes("ref " + REF)).length === 2, copied);
  console.log(fails ? fails + " failed" : "live_strip all passed"); process.exit(fails ? 1 : 0);
});
