// node brain/packages/shell/tests/refbutton_test.js · the one ref press (compose.refPress): files the agent's job through the tool the words name,
// copies a line with the job's id (no job: which tool to call with <ref_at>/<id>/<intent>, never a bare ref), the copied pill says so and goes
const fs = require("fs"), path = require("path");
const C = require("../ui/compose.js"), W = require("../ui/words.js"), CW = require("./compiled.js");   // compiled.js sets the Shell's words: the test's own go in after it
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
W.setWords({ labels: { copied: "Copied" }, sentences: { ref_done: "Copied ✓", ref_at: "@vexa", ref_copied: "Copied. Paste it to your agent to update this page", ref_tool: "use_ref", ref_tool_list: "use_list_ref",
  ref_job: "Vexa job {job}: claim it with claim_agent_job (again_agent_job first if it is done), read it with get_node and do what its practice says. (ref {ref})", ref_call: "Vexa: call {tool} with ref {ref}, then follow the job it returns." }, missing:"—" });
function El(tag) { return { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _text: "",
  get childNodes() { return this.children },
  get textContent() { return this._text + this.children.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.children = [] },
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c) } },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return this.attrs[k] },
  appendChild(c) { c.parentNode = this; this.children.push(c); return c }, removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null },
  addEventListener(t, f) { this.ls[t] = f } } }
const body = El("body"), doc = { body, createElement: El, querySelector: (q) => body.children.filter((x) => x.cls.has(q.slice(1)))[0] || null };
let copied = null; Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: (t) => { copied = t; return Promise.resolve() } } }, configurable: true });
const timers = []; global.setTimeout = (f, ms) => { timers.push([f, ms]); return timers.length };
const b = C.refPress(doc, "Update", "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000", "update");
ok("a button with its word", b.tagName === "button" && b.type === "button" && b.textContent === "Update", b.textContent);
ok("its ref on it", b.getAttribute("data-ref") === "@vexa/0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000/update", b.attrs);
const tick = () => new Promise((r) => setImmediate(r));   // the copy waits on the job's filing
const ID = "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000", JOB = "0190bbbb-cccc-7ddd-8eee-ffff00001111";
b.ls.click({ preventDefault() {}, stopPropagation() {} });
tick().then(() => {
  ok("no brain: never the bare ref, the line says which tool to call with it", copied === "Vexa: call use_ref with ref @vexa/" + ID + "/update, then follow the job it returns.", copied);
  const p = doc.querySelector(".shell-cpt");
  ok("the copied pill (its own class) says so: no sentence with {agent}, the plain sentence",
     p && p.children[0].textContent === "Copied. Paste it to your agent to update this page" && p.getAttribute("role") === "status" && p.getAttribute("aria-live") === "polite", p && p.attrs);
  ok("its title is the copied line, with the ref", p && p.getAttribute("title") === copied, p && p.attrs);
  ok("never the list chip's class", !doc.querySelector(".shell-ref-pill"), null);
  ok("it is taken away after 4.8 s (it leaves at 4.2 s, in the CSS)", timers.some((t) => t[1] === 4800), timers.map((t) => t[1]));
  ok("the press reads “Copied ✓” (SENTENCES.ref_done) once it copied", b.textContent === "Copied ✓" && b.cls.has("shell-ref-done"), b.textContent);
  const fire = (ms) => { const i = timers.findIndex((t) => t[1] === ms); const t = timers.splice(i, 1)[0]; t[0]() };
  ok("the reader's sentence is not there on the first frame (an addition, announced once)", p.children[1].cls.has("shell-cpt-sr") && p.children[1].textContent === "", p.children.map((c) => c.className));
  fire(50);
  ok("a tick later the plain sentence goes in the live region", p.children[1].textContent === "Copied. Paste it to your agent to update this page", p.children[1].textContent);
  ok("the drawn words are aria-hidden (no double reading)", p.children[0].getAttribute("aria-hidden") === "true", p.children[0].attrs);
  ok("the pill is aria-atomic", p.getAttribute("aria-atomic") === "true", p.attrs);
  fire(4000);
  ok("after 4 s the press reads its word again", b.textContent === "Update" && !b.cls.has("shell-ref-done"), b.textContent);
  fire(4200);
  ok("as it leaves (4.2 s) the pill turns aria-hidden", p.getAttribute("aria-hidden") === "true", p.attrs);
  fire(4800);
  ok("then it is gone", !doc.querySelector(".shell-cpt"), body.children.length);
  ok("each intent's ref", ["view", "write", "space"].every((i) => C.refText("x1", i) === "@vexa/x1/" + i), null);
  { const hs = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8");
  ok("a list's crumb ref is the list's name (e.list), else its Type (e.kind: Companies, People), never a node id",
     (hs.match(/ref: e\.list \|\| e\.kind \|\| null/g) || []).length === 4 && !/ref: e\.list \|\| null/.test(hs) && !/ref: e\.id \|\| e\.list/.test(hs), null);
  ok("built from that name: list:<name>, never doubled", C.listRef("people") === "list:people" && C.listRef(C.listRef("people")) === "list:people", C.listRef("people")); }
ok("a list's ref is list:<name>, never doubled", C.refText(C.listRef("deals"), "view") === "@vexa/list:deals/view" && C.listRef("list:deals") === "list:deals", C.listRef("list:deals"));
  return C.refCopy(doc, "x1", "delete").then((r) => ok("an unknown intent copies nothing", r === false, r));
}).then(async () => {
  // each intent's own pill, in the Shell's compiled words; a plain copy (say ref_copied_to) has no purpose
  W.setWords(CW.WORDS, CW.ICONS); const S = CW.WORDS.sentences, names = S.ref_agents.split(", ");
  const want = { update: "to update this page", view: "to make a new view", write: "to write this up", space: "to make a space", listen: "to listen to this call", watch: "to watch this feed" };
  for (const i of Object.keys(want)) {
    body.children = []; timers.length = 0;
    const r = await C.refCopy(doc, "x1", i);
    const p = doc.querySelector(".shell-cpt"); timers.filter((t) => t[1] === 50).forEach((t) => t[0]());
    const said = p && p.children.find((c) => c.cls.has("shell-cpt-sr")).textContent;
    ok("intent " + i + ": “Copied. Paste it to {agent} " + want[i] + "”", r === true && S["ref_copied_" + i] === "Copied. Paste it to {agent} " + want[i]
       && said === "Copied. Paste it to " + names[names.length - 1] + " " + want[i] && p.children[0].textContent === "Copied. Paste it to " + names.join("") + " " + want[i], said);
  }
  body.children = []; timers.length = 0;
  await C.refCopy(doc, "x1", "view", "ref_copied_to"); timers.filter((t) => t[1] === 50).forEach((t) => t[0]());
  const pc = doc.querySelector(".shell-cpt");
  ok("Copy ref (say ref_copied_to): the plain “Copied. Paste it to {agent}”, no purpose", pc.children.find((c) => c.cls.has("shell-cpt-sr")).textContent === "Copied. Paste it to your agent", pc.textContent);
  ok("the press word is a word, not a sentence", CW.WORDS.sentences.ref_done === "Copied \u2713" && CW.LABELS.ref_view === "New view", CW.WORDS.sentences.ref_done);
  { const src = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8");
    ok("the list card's New view copies intent view with no plain override", /refPress\(doc, LABELS_\(\)\.ref_view, String\(p\.add_view\), "view", "shell-pri shell-sm shell-newview"\)/.test(src), null);
    ok("Copy ref presses pass the plain sentence", (src.match(/"view", "shell-row-copy", "ref_copied_to"/g) || []).length === 1 && /refCopy\(doc, id\.toLowerCase\(\), "view", "ref_copied_to", b\)/.test(src)
       && /"shell-bar-icon", "ref_copied_to"/.test(fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8")), null);
    ok("no word of the pill or the press in the code", !/"(Copied|Claude|ChatGPT|your agent|make a new view)/.test(src.slice(src.indexOf("var REF_MS"), src.indexOf("var LIVE_STALE_MS"))), null); }
}).then(() => {
  // a brain: the press files the job itself, through the tool the words name (never a name in the Shell's code), then copies its id
  W.setWords({ labels: { copied: "Copied" }, sentences: { ref_at: "@vexa", ref_copied: "Copied", ref_tool: "use_ref", ref_tool_list: "use_list_ref",
    ref_job: "Vexa job {job}: claim it with claim_agent_job (again_agent_job first if it is done), read it with get_node and do what its practice says. (ref {ref})", ref_call: "Vexa: call {tool} with ref {ref}, then follow the job it returns." }, missing: "—" });
  const calls = [], jobs = {}, events = [];
  const brain = { tool: (name, args) => { calls.push([name, args]); const k = name + "|" + args.ref, made = !jobs[k]; jobs[k] = jobs[k] || JOB.slice(0, -1) + Object.keys(jobs).length;
    return Promise.resolve({ content: [{ type: "text", text: "{}" }], structuredContent: { tool: "t1", results: [made ? { id: jobs[k], rev: 1 } : { id: jobs[k], rev: 1, existing: true }] } }) } };
  global.window = { CustomEvent: function (t, o) { this.type = t; this.detail = o.detail; this.bubbles = o.bubbles } };
  ok("useBrain keeps a brain that runs tools", C.useBrain(brain) === brain && C.useBrain({}) === brain, null);
  const rb = C.refPress(doc, "Update", ID, "update"); rb.dispatchEvent = (e) => events.push(e);
  rb.ls.click({ preventDefault() {}, stopPropagation() {} });
  return tick().then(() => {
    ok("a record's ref: the record tool, with ref, about and intent", calls.length === 1 && calls[0][0] === "use_ref"
       && JSON.stringify(calls[0][1]) === JSON.stringify({ ref: "@vexa/" + ID + "/update", about: ID, intent: "update" }), calls);
    const j1 = jobs["use_ref|@vexa/" + ID + "/update"];
    ok("the copied line carries the job's id and what to do with it: claim it first", copied === "Vexa job " + j1 + ": claim it with claim_agent_job (again_agent_job first if it is done), read it with get_node and do what its practice says. (ref @vexa/" + ID + "/update)", copied);
    ok("the page is asked to draw again (Live shows the filed job)", events.length === 1 && events[0].type === "shell-recheck" && events[0].bubbles && events[0].detail.id === ID, events);
    const first = copied; rb.ls.click({ preventDefault() {}, stopPropagation() {} });
    return tick().then(() => {
      ok("a repeat press: the same tool and ref, so the same job (the tool keys it), the same line", calls.length === 2 && JSON.stringify(calls[1]) === JSON.stringify(calls[0]) && copied === first
         && Object.keys(jobs).length === 1, [calls.length, copied]);
      const lb = C.refPress(doc, "New view", C.listRef("Meeting"), "view"); lb.dispatchEvent = (e) => events.push(e);
      lb.ls.click({ preventDefault() {}, stopPropagation() {} });
      return tick();
    }).then(() => {
      ok("a list's ref: the list tool, about list:<name>", calls[2][0] === "use_list_ref" && JSON.stringify(calls[2][1]) === JSON.stringify({ ref: "@vexa/list:Meeting/view", about: "list:Meeting", intent: "view" }), calls[2]);
      ok("its line carries its job's id and the ref", /^Vexa job [0-9a-f-]{36}: claim it with claim_agent_job/.test(copied) && copied.endsWith("(ref @vexa/list:Meeting/view)"), copied);
      ok("a list's redraw names no record", events.length === 3 && events[2].detail.id === null, events[2] && events[2].detail);
    });
  }).then(() => {
    // the tool refused (no Jobs installed, not allowed, offline): the line still says exactly what to call
    C.useBrain({ tool: () => Promise.reject(new Error("unknown tool")) });
    const fb = C.refPress(doc, "New view", "list:Meeting", "view"); fb.dispatchEvent = (e) => events.push(e);
    fb.ls.click({ preventDefault() {}, stopPropagation() {} });
    return tick().then(() => {
      ok("refused: the instructive sentence, never a bare ref", copied === "Vexa: call use_list_ref with ref @vexa/list:Meeting/view, then follow the job it returns.", copied);
      ok("refused: no redraw asked", events.length === 3, events.length);
      C.useBrain({ tool: () => Promise.resolve({ content: [{ type: "text", text: "not json" }] }) });
      return C.refCopy(doc, ID, "view").then((r) => ok("no job id in the answer: the fallback line", r === true && copied === "Vexa: call use_ref with ref @vexa/" + ID + "/view, then follow the job it returns.", copied));
    }).then(() => {
      C.useBrain({ tool: () => Promise.resolve({ content: [{ type: "text", text: JSON.stringify({ results: [{ id: JOB, rev: 2 }] }) }] }) });
      return C.refCopy(doc, ID, "view").then(() => ok("the job's id read from the answer's text when no structuredContent", copied.indexOf("Vexa job " + JOB + ":") === 0, copied));
    }).then(() => {
      // a tool that never answers: let go after 3 s (REF_JOB_MS), the ref_call line copied
      timers.length = 0; C.useBrain({ tool: () => new Promise(() => {}) });
      const r = C.refCopy(doc, ID, "update");
      return tick().then(() => {
        const t = timers.find((x) => x[1] === 3000);
        ok("a tool that never answers: a 3 s timer is set", !!t, timers.map((x) => x[1]));
        if (t) t[0]();
        return r;
      }).then((res) => ok("after 3 s: the ref_call line, never a bare ref", res === true && copied === "Vexa: call use_ref with ref @vexa/" + ID + "/update, then follow the job it returns.", copied));
    }).then(() => {
      // a value with $& or $1 in it is written as it is (refLine fills with a function)
      C.useBrain({ tool: () => Promise.resolve({ structuredContent: { results: [{ id: JOB }] } }) });
      return C.refCopy(doc, "list:a$&b$1", "view").then(() => ok("$& and $1 in a ref are written as they are", copied.endsWith("(ref @vexa/list:a$&b$1/view)"), copied));
    }).then(() => {
      // ClipboardItem: written inside the press with the line to come; resolved: copied that way, never through writeText
      const items = [], wrote = [];
      let refuse = false;
      function FakeItem(o) { this.o = o; items.push(this) }
      global.window.ClipboardItem = FakeItem; global.Blob = function (parts) { this.text = parts.join("") };
      Object.defineProperty(globalThis, "navigator", { value: { clipboard: {
        write: (xs) => Promise.resolve(xs[0].o["text/plain"]).then((blob) => { if (refuse) throw new Error("NotAllowed"); wrote.push(blob.text) }),
        writeText: (t) => { copied = t; return Promise.resolve() } } }, configurable: true });
      copied = null; C.useBrain({ tool: () => Promise.resolve({ structuredContent: { results: [{ id: JOB }] } }) });
      return C.refCopy(doc, ID, "update").then((r) => {
        ok("ClipboardItem resolved: the line went in one item written at the press, writeText not used", r === true && items.length === 1 && wrote.length === 1
           && wrote[0].indexOf("Vexa job " + JOB + ":") === 0 && copied === null, [r, items.length, wrote, copied]);
        refuse = true;
        return C.refCopy(doc, ID, "update");
      }).then((r) => {
        ok("ClipboardItem refused: the one copy helper (writeText) takes the same line", r === true && items.length === 2 && wrote.length === 1 && copied === wrote[0], [r, copied]);
        delete global.window.ClipboardItem;
      });
    });
  });
}).then(() => {
  const src = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8");
  ok("the Shell's code names no tool: use_ref and use_list_ref come from the words", !/["']use_(list_)?ref["']/.test(src), null);
  const pkg = require("./source.js").source;
  ok("the words name them", /"ref_tool": "use_ref"/.test(pkg) && /"ref_tool_list": "use_list_ref"/.test(pkg) && /"ref_job": "Vexa job \{job\}: claim it with claim_agent_job \(again_agent_job first if it is done\), read it with get_node and do what its practice says\. \(ref \{ref\}\)"/.test(pkg) && /"ref_call": "Vexa: call \{tool\} with ref \{ref\}/.test(pkg), null);
}).then(() => { console.log(fails ? fails + " failed" : "refbutton all passed"); process.exit(fails ? 1 : 0) });
