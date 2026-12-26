/* compose.js · checks and draws a page (contract composition.v1) against the components the Shell declares.
 *
 *   check(composition, contract)                           -> [refusal, ...]          (empty: it may be drawn)
 *   draw(doc, composition, contract, brain, subject)       -> Promise<{ el, refusals }>
 *   watch(doc, target, composition, contract, brain, subject) -> Promise<stop()>       draws into target, again on every change
 *
 * brain.ask(call, args) -> Promise<answer>; brain.href(key) -> a page address for a record, optional; brain.watch(call, args, onChange) -> stop(), optional. A read's arg {subject: true}
 * is the subject's key. A value is {read: <name>, of: <pointer into that read's answer>} or a literal from the page.
 *
 * In a browser, words.js, when.js, board.js and tally.js load before this file; the words are loaded before the first draw.
 * Every value reaches the DOM as text (textContent), never as markup. Every word on screen comes from the page or the brain,
 * but for a few this file writes itself: time units, a day's name, "Speaker", and a fallback where a word is missing. A value that is missing, or is no text, shows as a neutral mark. A refused composition draws nothing. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.shellCompose = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  // the missing mark and every word come from the compiled words (words.js); board and tally from their own files
  var dep = typeof module === "object" && module.exports
    ? function (f) { return require("./" + f) }
    : function (f) { return f === "words.js" ? { shellWords: shellWords, shellIcons: typeof shellIcons === "function" ? shellIcons : null } : f === "board.js" ? { readFlow: readFlow, boardModel: boardModel, drawBoard: drawBoard, drawableItems: drawableItems } : f === "when.js" ? shellWhen : { tallyModel: tallyModel, drawTally: drawTally } };
  // the words are read when drawn, not when loaded: the panel loads words.json after the scripts
  var WORDS = dep("words.js").shellWords, WHEN = dep("when.js"), BOARD = dep("board.js"), TALLY = dep("tally.js");
  function MARK() { return WORDS().MISSING }
  // a page's boxes (boxes.js, pages.js): loaded before this file, and only a page that names one needs them
  function BOXES() { return typeof module === "object" && module.exports ? { box: require("./boxes.js").box, concerns: require("./pages.js").concerns, nextsteps: require("./pages.js").nextsteps }
    : { box: shellBoxes.box, concerns: shellPages.concerns, nextsteps: shellPages.nextsteps } }
  function INTAKE() { return typeof module === "object" && module.exports ? require("./intake.js") : shellIntake }   // files picked become records (intake.js)
  function HEAD() { return typeof module === "object" && module.exports ? require("./head.js") : shellHead }   // the record head (head.js)
  // a state bar's presses: the one verb each state's press runs, and a plan's presses ([verb, shown when, not when]), fixed here, never data
  var PLAN_ACTS = { off: [["on", "open"], ["send", "linked", "open"]], account_off: [["on", "planned"], ["send", "linked", "planned"]], will: [["send", "linked"], ["off"]], will_day: [["send", "linked"], ["off"]], no_link: [["paste", null, "pasting"]], late: [["send", "soon"]], by_hand: [["send", "soon"]], unknown: [["send", "soon"]] };
  // a bar handed its state (statebar key): each state kid names its press, a verb of this closed set and one of that verb's own words (the
  // Shell's, by key), never its text; a stop asks first but while it waits to come in (its state and its record both say so), and “removing” is
  // the engine's
  var VERB_WORDS = { ask: { remove: "call_remove" }, stop: { remove: "call_remove_yes", cancel: "cancel", try_again: "try_again" }, start: { send_back: "send_back", ask_again: "ask_again" } };
  var VERB_BUSY = { start: "call_asking", stop: "call_removing" };
  var PLANS = {}, PLAN_AT = {}, PLAN_EVERY = 10000;   // by a planned call's id: what brain.planOf last said of it, and how often it is asked near the call
  var SENT = {}, SENT_AT = {}, SENDING = {}, PASTED = {}, TYPED = {}, ASKING = {}, FAILS = {};   // by a planned call's id: the record of the bot its page sent, a send under way (one, whatever is drawn again), what is typed in its link box. TYPED: a command box's text, by page and press, kept while its page redraws; FAILS: its bar's last refusal, kept until the next press
  var ASKED = {};   // and by its id: the bot being sent back into it
  var LEAVING = {}, MAY = {};   // by a call's id: when its bot was told to leave, and whether that was refused; by a record's: whether its viewer may change it
  function LABELS_() { return WORDS().LABELS }
  function TIMES_() { return WORDS().TIMES }
  function ARROWS_() { return WORDS().ARROWS }
  // connection: one declared call of a Connection, through the core's door, bound to one record (host.js); a read with
  // pick: <a Drawer's id> is read for that drawer's picked row, only while it is open
  // ROSTER: the People cells' answers, kept for the page's life; at most ROSTER.most asked at once, the rest wait their turn
  var ROSTER = { got: {}, most: 4, busy: 0, wait: [] };
  function peopleTurn(f) {
    return new Promise(function (ok, no) {
      function go() { ROSTER.busy++; Promise.resolve().then(f).then(ok, no).then(done, done) }
      function done() { ROSTER.busy--; var n = ROSTER.wait.shift(); if (n) n() }
      if (ROSTER.busy < ROSTER.most) go(); else ROSTER.wait.push(go);
    });
  }
  var CALLS = { read: true, projection: true, connection: true, mine: true, own: true, sum: true }, PICKED = { mine: true, own: true };
  // what each component draws; a component the contract declares but this file cannot draw is refused by name
  // a Section's anchor (shell-s-<anchor>): a short name, or a record's id (a uuid may start with a digit)
  var ANCHOR = /^(?:[a-z][a-z0-9-]{0,40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;
  // an Infobox picture: only from hosts the panel's CSP lets images load from (this site, Google's image host)
  var IMG_OK = /^(?:\/[^\/\s][^\s]*|https:\/\/[a-z0-9.-]+\.googleusercontent\.com\/[^\s]+)$/;
  // the tools a Switches block may run, each with the args it may send: the engine's own list, never the page's data (a press runs
  // as the viewer)
  var SWITCH_TOOLS = { set_workspace_packages: ["group", "only", "turn_on", "turn_off"] };
  var DRAWN = { intake: true, modelaccess: true, statebar: true, switches: true, state: true, frame: true, figures: true, figure: true, sourced: true, section: true, columns: true, column: true, kv: true, thread: true, refs: true, table: true, text: true, board: true, tally: true, drawer: true, transcript: true, press: true, command: true, steps: true, progress: true, filing: true, moves: true, adopt: true, edit: true, create: true, job: true, addfact: true, suggest: true, waits: true, checks: true, opens: true, tree: true, layer: true, list: true, tabs: true, tab: true, concerns: true, nextsteps: true, rulepress: true, live: true, timeline: true, checklist: true, strip: true, contents: true, infobox: true, citations: true };
  "page sources prose actions lastcall people links note".split(" ").forEach(function (k) { DRAWN[k] = true });   // the generic parts

  // one 60 s clock for every drawn age (Sourced): a part adds itself while it is on the page and is dropped once it leaves,
  // so hundreds of parts cost one timer, not hundreds; the clock stops when none is left
  var AGES = { on: [], timer: null };
  function ageTick(e, fn) {
    if (typeof setInterval !== "function" || typeof e.isConnected !== "boolean") return;
    AGES.on.push({ e: e, fn: fn });
    if (AGES.timer) return;
    AGES.timer = setInterval(function () {
      AGES.on = AGES.on.filter(function (x) { if (!x.e.isConnected) return false; try { x.fn() } catch (er) {} return true });
      if (!AGES.on.length) { clearInterval(AGES.timer); AGES.timer = null }
    }, 60000);
  }
  function isObj(v) { return !!v && typeof v === "object" && !Array.isArray(v) }
  function isRef(v) { return isObj(v) && "read" in v }
  function isRow(v) { return isObj(v) && "row" in v && !("read" in v) }   // {row: <pointer>}: a field of the row a Drawer was opened with
  var NAME = /^[a-z][a-z0-9_.-]{0,63}$/;
  // the Drawers a page holds, by id: an id is written on the page, never read
  function drawersOf(page) {
    var out = {}, dup = [];
    (function walk(n) {
      if (!isObj(n)) return;
      if (n.c === "drawer" && isObj(n.p) && typeof n.p.id === "string") { if (out[n.p.id]) dup.push(n.p.id); out[n.p.id] = n }
      (Array.isArray(n.kids) ? n.kids : []).forEach(walk);
    })(page);
    return { by: out, dup: dup };
  }
  function at(o, p) {
    if (p === "" || p == null) return o;
    return String(p).split("/").slice(1).reduce(function (v, k) {
      k = k.replace(/~1/g, "/").replace(/~0/g, "~");
      return v == null || typeof v !== "object" ? undefined : v[k];
    }, o);
  }

  // ── check ───────────────────────────────────────────────────────────────────────────────────────────────────────────
  var FIRST_OF = { "frame.title": 1, "frame.state": 1 };   // props that may be a list: the first entry that resolves is drawn
  function check(comp, contract) {
    var out = [], comps = (contract && contract.components) || {};
    if (!contract || contract.v !== "composition.v1") out.push("contract: not composition.v1");
    if (!isObj(comp) || comp.v !== "composition.v1") { out.push("composition: not composition.v1"); return out }
    var reads = comp.reads || {}, dw = drawersOf(comp.page), inDrawer = false;
    dw.dup.forEach(function (id) { out.push("page: two drawers with the id " + JSON.stringify(id)) });
    function pointer(v) { return typeof v === "string" && (v === "" || v.charAt(0) === "/") }
    if (!isObj(reads)) out.push("reads: not an object");
    Object.keys(reads).forEach(function (n) {
      var r = reads[n], w = "reads." + n;
      if (!isObj(r) || !CALLS[r.call]) return out.push(w + ": call " + JSON.stringify(r && r.call) + " is not read or projection, connection, mine, own or sum");
      if (r.args != null && !isObj(r.args)) out.push(w + ": args not an object");
      if ("pick" in r && !(typeof r.pick === "string" && dw.by[r.pick])) out.push(w + ": unknown_drawer: " + JSON.stringify(r.pick));
      if (r.call === "connection") {
        var a = r.args || {};
        if (!(typeof a.connection === "string" && NAME.test(a.connection))) out.push(w + ": a connection read names its connection");
        if (!(typeof a.call === "string" && NAME.test(a.call))) out.push(w + ": a connection read names its call");
        if (a.args != null && !isObj(a.args)) out.push(w + ": its args are an object");
        if ("live" in a && !(typeof a.live === "string" && NAME.test(a.live) && "pick" in r)) out.push(w + ": live names the call fed while the picked call is active");
        Object.keys(a).forEach(function (k) { if (["connection", "call", "node", "args", "live"].indexOf(k) < 0) out.push(w + ": unknown arg " + k) });
      }
      if (r.call === "sum") {   // the core's sum (pkg/view.py total()): a number field over the records linked to this one, of one kind
        var sm = r.args || {};
        if (!(isObj(sm.node) && sm.node.subject === true)) out.push(w + ": a sum read is over the page's own record");
        if (!(typeof sm.kind === "number" || (typeof sm.kind === "string" && NAME.test(sm.kind)))) out.push(w + ": a sum read names its link");
        if (sm.dir !== "in" && sm.dir !== "out") out.push(w + ": a sum read's dir is in or out");
        if (!(typeof sm.field === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(sm.field))) out.push(w + ": a sum read names its field");
        if ("of" in sm && !(typeof sm.of === "string" && /^[A-Z][A-Za-z0-9]{0,63}$/.test(sm.of))) out.push(w + ": a sum read's of is a kind name");
        if (!(isObj(sm.group) && typeof sm.group.key === "string" && /^[a-z][a-z0-9_-]{0,39}:[a-z0-9][a-z0-9_\/-]{0,79}$/.test(sm.group.key)))
          out.push(w + ": a sum read names the group whose writes count, by its key");   // the core sums nothing without one
        if ("readers" in sm && !(isObj(sm.readers) && typeof sm.readers.key === "string" && /^[a-z][a-z0-9_-]{0,39}:[a-z0-9][a-z0-9_\/-]{0,79}$/.test(sm.readers.key)))
          out.push(w + ": a sum read's readers is a group named by its key");
        Object.keys(sm).forEach(function (k) { if (["node", "kind", "dir", "field", "of", "group", "readers"].indexOf(k) < 0) out.push(w + ": unknown arg " + k) });
        if ("pick" in r) out.push(w + ": a sum read is the page's, never a drawer's");
      }
      if (r.call === "mine") {   // the viewer's own account collection (pkg/view.py mine()): its name, its Type, the fields each row picks
        var m = r.args || {};
        if (!(typeof m.account === "string" && /^[a-z][a-z0-9_-]{0,63}$/.test(m.account))) out.push(w + ": a mine read names an account collection");
        if (!(typeof m.kind === "string" && /^[A-Z][A-Za-z0-9]{0,63}$/.test(m.kind))) out.push(w + ": a mine read names its Type");
        if (!(isObj(m.each) && isObj(m.each.pick))) out.push(w + ": a mine read picks its row fields");
        Object.keys(m).forEach(function (k) { if (["account", "kind", "each"].indexOf(k) < 0) out.push(w + ": unknown arg " + k) });
        if ("pick" in r) out.push(w + ": a mine read is the page's, never a drawer's");
      }
      if (r.call === "own") {   // the viewer's own record as the read's anchor (pkg/view.py own()): the fields it picks, the hops it walks
        var ow = r.args || {};
        if (!(isObj(ow.each) && isObj(ow.each.pick))) out.push(w + ": an own read picks its row fields");
        if (isObj(ow.each) && "hops" in ow.each && !(Array.isArray(ow.each.hops) && ow.each.hops.length <= 8 && ow.each.hops.every(function (h) { return typeof h === "string" && /^[A-Z][A-Za-z0-9]{0,63}$/.test(h) })))
          out.push(w + ": an own read's hops are up to 8 kind names");
        Object.keys(ow).forEach(function (k) { if (k !== "each") out.push(w + ": unknown arg " + k) });
        if ("pick" in r) out.push(w + ": an own read is the page's, never a drawer's");
      }
      (function rowsIn(v, at0) {   // a row value is read only by a read that picks a drawer
        if (isRow(v)) { if (!("pick" in r)) out.push(at0 + ": a row value is read only for a drawer's pick"); if (!pointer(v.row)) out.push(at0 + ": row is no pointer"); return }
        if (isObj(v)) Object.keys(v).forEach(function (k) { rowsIn(v[k], at0 + "." + k) });
      })(r.args, w + ".args");
      if ("each" in r) {
        var e = r.each;
        if (!isObj(e) || !pointer(e.of) || !isObj(e.shape) || !Object.keys(e.shape).length
            || Object.keys(e.shape).some(function (k) { return !pointer(e.shape[k]) }))
          out.push(w + ": each is {of: <pointer to a list>, shape: {field: <pointer into an item>}}");
      }
      Object.keys(r).forEach(function (k) { if (["call", "args", "watch", "pick", "each"].indexOf(k) < 0) out.push(w + ": unknown key " + k) });
    });
    function ref(v, where) {
      if (!Object.prototype.hasOwnProperty.call(reads, v.read)) out.push(where + ": reads " + JSON.stringify(v.read) + ", which the page does not declare");
      if (typeof v.of !== "string" || (v.of !== "" && v.of.charAt(0) !== "/")) out.push(where + ": of is no pointer");
      Object.keys(v).forEach(function (k) { if (k !== "read" && k !== "of") out.push(where + ": unknown key " + k) });
    }
    function rowRef(v, where) {
      if (!inDrawer) out.push(where + ": a row value is drawn only inside a drawer");
      if (!pointer(v.row)) out.push(where + ": row is no pointer");
      Object.keys(v).forEach(function (k) { if (k !== "row") out.push(where + ": unknown key " + k) });
    }
    function text(v, spec, where) {
      if (isRef(v)) return ref(v, where);
      if (isRow(v)) return rowRef(v, where);
      if (typeof v !== "string" && typeof v !== "number") return out.push(where + ": text is a string or a read");
      if (spec.enum && spec.enum.indexOf(v) < 0) out.push(where + ": " + JSON.stringify(v) + " is not one of " + spec.enum.join(", "));
    }
    function names(v, where) {   // [{key, name, kind?}], each a record's id and its name: drawn as links, never markup
      if (v.length > 50) return out.push(where + ": at most 50 linked records");
      v.forEach(function (o, i) {
        if (!isObj(o) || typeof o.key !== "string" || typeof o.name !== "string" || ("kind" in o && typeof o.kind !== "string")
            || Object.keys(o).some(function (k) { return ["key", "name", "kind"].indexOf(k) < 0 })) out.push(where + "[" + i + "]: a linked record is {key, name, kind?}");
      });
    }
    function items(v, spec, where) {
      if (isRef(v)) return ref(v, where);
      if (isRow(v)) return rowRef(v, where);
      if (spec.text && (typeof v === "string" || typeof v === "number")) return;   // one line of text instead of rows
      if (!Array.isArray(v)) return out.push(where + ": items are a list or a read");
      v.forEach(function (row, i) {
        var w = where + "[" + i + "]";
        if (!isObj(row)) return out.push(w + ": a row is an object");
        Object.keys(row).forEach(function (f) {
          if (!spec.open && (spec.fields || []).indexOf(f) < 0) out.push(w + ": unknown field " + f);
          else if (Array.isArray(row[f])) names(row[f], w + "." + f);   // a cell of linked records (view.linked names: Who asks)
          else if (f === "query" && isObj(row[f]) && !isRef(row[f]) && !isRow(row[f]))   // a link's query: each value a text or a read (queryOf draws it)
            Object.keys(row[f]).forEach(function (k) { text(row[f][k], {}, w + ".query." + k) });
          else text(row[f], {}, w + "." + f);
        });
      });
    }
    function node(n, where) {
      if (isObj(n) && n.c === "shell_cant" && Object.keys(n).length === 1) return;   // the Shell's own stand-in for a block it cut (draw)
      if (!isObj(n)) return out.push(where + ": a component is an object");
      var c = comps[n.c];
      if (!c) return out.push(where + ": unknown component " + JSON.stringify(n.c));
      if (!DRAWN[n.c]) out.push(where + ": component " + n.c + " has no drawer");
      Object.keys(n).forEach(function (k) { if (k !== "c" && k !== "p" && k !== "kids" && k !== "phone") out.push(where + ": unknown key " + k) });
      if ("phone" in n && ["out", "fold", "only"].indexOf(n.phone) < 0) out.push(where + ": phone is out, fold or only");   // under 640 px (shell.css)
      if (n.phone === "fold" && !(n.c === "section" && !(isObj(n.p) && n.p.look === "bare"))) out.push(where + ": only a titled section folds on a phone");
      var p = n.p || {}, specs = c.props || {}, was = inDrawer;
      if (!isObj(p)) return out.push(where + ": p is an object");
      if (n.c === "drawer") { if (inDrawer) out.push(where + ": a drawer is not held in a drawer"); inDrawer = true }   // its own title reads its row too
      Object.keys(p).forEach(function (k) {
        var s = specs[k], w = where + "." + n.c + "." + k;
        if (!s) return out.push(where + ": " + n.c + " has no prop " + k);
        if (s.type === "items") items(p[k], s, w);
        else if (s.type === "text" && Array.isArray(p[k]) && FIRST_OF[n.c + "." + k]) { if (!p[k].length || p[k].length > 4) out.push(w + ": a list of 1 to 4 values"); p[k].forEach(function (x, i) { text(x, s, w + "[" + i + "]") }) }   // the first that resolves (firstOf)
        else if (s.type === "text") text(p[k], s, w);
        else if (s.type === "type") { if (typeof p[k] !== "string" || !/^[A-Z][A-Za-z0-9]*$/.test(p[k])) out.push(w + ": a Type is named by its name") }
        else out.push(w + ": prop type " + s.type + " is not drawn");
      });
      Object.keys(specs).forEach(function (k) { if (specs[k].required && !(k in p)) out.push(where + ": " + n.c + " needs " + k) });
      if (n.c === "drawer") {
        if (typeof p.id !== "string" || !p.id) out.push(where + ": a drawer id is written, never bound");
      }
      if (n.c === "table" && "opens" in p && !(typeof p.opens === "string" && dw.by[p.opens])) out.push(where + ": unknown_drawer: " + JSON.stringify(p.opens));
      if (n.c === "transcript" && "media" in p && !["connection", "call", "node"].every(function (k) { return k in p }))
        out.push(where + ": a transcript's media names its connection, call and node");
      if (n.kids != null) {
        if (!c.kids) out.push(where + ": " + n.c + " holds no kids");
        else if (!Array.isArray(n.kids)) out.push(where + ": kids are a list");
        else n.kids.forEach(function (k, i) { node(k, where + "." + n.c + "[" + i + "]") });
      }
      inDrawer = was;
    }
    node(comp.page, "page");
    beside(comp.page, out);
    return out;
  }
  // the view catalog's check (catalog.js, generated from view.catalog.json) runs beside the hand check above and refuses nothing:
  // where the two disagree it is counted and said once in the console
  var BESIDE = { pages: 0, disagree: 0, last: null };
  function CATALOG() { return typeof module === "object" && module.exports ? require("./catalog.js") : (typeof shellCatalog === "object" ? shellCatalog : null) }
  function beside(page, hand) {
    var cat = CATALOG();
    if (!cat) return;
    try {
      var says = cat.page(page, "/page", function (n) { return isObj(n) && n.c === "shell_cant" }), nodeHand = hand.filter(function (x) { return /^page/.test(x) });
      BESIDE.pages += 1;
      if (!says.length !== !nodeHand.length) {
        BESIDE.disagree += 1; BESIDE.last = { catalog: says.slice(0, 3), hand: nodeHand.slice(0, 3) };
        if (BESIDE.disagree === 1 && typeof console !== "undefined" && console.warn) console.warn("shell: the view catalog and the hand check disagree", BESIDE.last);
      }
    } catch (err) { BESIDE.disagree += 1; BESIDE.last = { error: String(err) } }
  }

  // ── draw ────────────────────────────────────────────────────────────────────────────────────────────────────────────
  function argsOf(a, subject, row) {
    var o = {};
    Object.keys(a || {}).forEach(function (k) {
      var v = a[k];
      if (isObj(v) && v.subject === true) o[k] = subject;
      else if (isRow(v)) o[k] = at(row, v.row);   // a field of the row the drawer was opened with
      else if (isObj(v)) o[k] = argsOf(v, subject, row);
      else o[k] = v;
    });
    return o;
  }
  // each: the answer's list at `of`, each item shaped to the fields the page names ({who: "/speaker"}); no list, no rows
  function shaped(r, v) {
    if (!isObj(r.each) || PICKED[r.call]) return v;   // a mine or own read answers its rows already picked
    var list = at(v, r.each.of);
    if (!Array.isArray(list)) return undefined;
    // one row per id when the shape names one (a transcript's segment_id): the service's answer can hold a line twice while a
    // call moves from its live store to the database; the later answer for an id is the one kept
    var ids = "id" in r.each.shape ? {} : null, out = [];
    list.filter(isObj).forEach(function (item) {
      var o = {};
      Object.keys(r.each.shape).forEach(function (f) { o[f] = at(item, r.each.shape[f]) });
      if (ids && has(o.id)) { var k = String(o.id); if (k in ids) { out[ids[k]] = o; return } ids[k] = out.length }
      out.push(o);
    });
    out.forEach(function (o, i) { o.key = String(i) });
    return out;
  }
  function readOne(r, brain, subject, row) {
    var a = argsOf(r.args, subject, row); if (r.call === "connection") delete a.live;
    return Promise.resolve().then(function () { return brain.ask(r.call, a) })
      .then(function (v) { return shaped(r, v) }, function () { return undefined });   // a read that fails draws as missing
  }

  // LIVE: while the picked row's status is active, a read whose args name `live` is fed through brain.stream: each fed line that
  // holds the list at each.of updates the items, one per start time (a later version of a line replaces it), kept in time order
  // a fed line as the service sent it (JSON text) -> {kept: items, drafts: {who: items} | null}, each item in the read's own shape.
  // A live service sends one item ({segment}) or a speaker's newest window ({speaker, confirmed, pending}): confirmed items are
  // kept; a window's pending items are that speaker's draft, replaced whole by the next window (an item counts as a draft
  // when its shape's `done` is false). A line holding the read's whole list (each.of) is kept as it is.
  function wrapAt(r, list) {
    var path = r.each.of.split("/").filter(Boolean), out = {}, o = out;
    path.forEach(function (p, i) { o[p] = i === path.length - 1 ? list : {}; o = o[p] });
    return out;
  }
  function fedItems(r, line) {
    var v = line;
    if (typeof v === "string") { try { v = JSON.parse(v) } catch (e) { return null } }
    if (!isObj(v) || !isObj(r.each) || typeof r.each.of !== "string") return null;
    var sh = function (list) { return shaped(r, wrapAt(r, list.filter(isObj))) || [] };
    if (Array.isArray(at(v, r.each.of))) return { kept: shaped(r, v) || [], drafts: null };
    if (Array.isArray(v.segment_ids) && /retract/.test(String(v.type))) return { kept: [], drafts: null, gone: v.segment_ids.map(String) };
    if (Array.isArray(v.confirmed) || Array.isArray(v.pending)) {
      var d = {}; d[has(v.speaker) ? String(v.speaker) : ""] = sh(Array.isArray(v.pending) ? v.pending : []);
      return { kept: sh(Array.isArray(v.confirmed) ? v.confirmed : []), drafts: d };
    }
    if (isObj(v.segment)) {
      var it = sh([v.segment]);
      if (!it.length) return null;
      if (it[0].done === false) { var one = {}; one[has(it[0].who) ? String(it[0].who) : ""] = it; return { kept: [], drafts: one } }
      return { kept: it, drafts: null };
    }
    return null;
  }
  // a press the brain refused, said in plain words: a sign-in the core will not let add to a space or group that is not its own
  // says so and what does work instead; any other refusal: Not moved
  function notMoved(err) {
    var S = WORDS().SENTENCES || {};
    if (err && (err.refused || /not_allowed|403/.test(String(err.message || ""))) && has(S.not_allowed)) return String(S.not_allowed);
    return LABELS_().not_moved || MISSING;
  }
  function liveFeed(r, brain, subject, row, prev, onItems, on) {   // on: its drawer says this row streams (its streams)
    var a = argsOf(r.args, subject, row);
    if (r.call !== "connection" || !a.live || !brain || typeof brain.stream !== "function" || !row || !on) return null;
    var kept = {}, drafts = {};
    var idOf = function (x) { return has(x.id) ? "id:" + x.id : "at:" + x.start };   // a line's own id when its shape names one
    var keep = function (x) { if (x.done === false) return; kept[idOf(x)] = x };
    (Array.isArray(prev) ? prev : []).forEach(function (x) {
      if (x.done === false) { var w = has(x.who) ? String(x.who) : ""; (drafts[w] || (drafts[w] = [])).push(x) } else keep(x) });
    return brain.stream({ connection: a.connection, call: a.live, node: a.node, args: a.args }, function (line) {
      var got = fedItems(r, line); if (!got) return;
      (got.gone || []).forEach(function (g) {   // the service took these lines back: gone from the kept and every draft
        delete kept["id:" + g];
        Object.keys(drafts).forEach(function (w) { drafts[w] = drafts[w].filter(function (x) { return String(x.id) !== g }) });
      });
      got.kept.forEach(keep);
      got.kept.forEach(function (x) {   // a line kept now is no draft any more
        Object.keys(drafts).forEach(function (w) { drafts[w] = drafts[w].filter(function (d) { return idOf(d) !== idOf(x) }) });
      });
      if (got.drafts) Object.keys(got.drafts).forEach(function (w) { drafts[w] = got.drafts[w] });
      var byStart = function (p, q) { return (+p.start || 0) - (+q.start || 0) };
      var ks = Object.keys(kept).map(function (k) { return kept[k] }).sort(byStart);
      var ds = [].concat.apply([], Object.keys(drafts).map(function (w) { return drafts[w] })).sort(byStart);
      onItems(ks.concat(ds).map(function (x, i) { var o = {}; Object.keys(x).forEach(function (f) { o[f] = x[f] }); o.key = String(i); return o }));
    });
  }

  function fetchAll(comp, brain, subject) {
    var names = Object.keys(comp.reads || {}).filter(function (n) { return !("pick" in comp.reads[n]) }), data = {};   // a pick read waits for its drawer
    return Promise.all(names.map(function (n) {
      return readOne(comp.reads[n], brain, subject).then(function (v) { data[n] = v });
    })).then(function () { return data });
  }

  // an open drawer, per page: {id, row, data, panel, render}. It outlives a redraw: the watch draws the page again, the drawer stays.
  var OPEN = typeof WeakMap === "function" ? new WeakMap() : null, WAIT = {};
  // the drawer open in each document: one at a time, whichever page drew it
  var LEAVE_WAIT = 180000;   // how long a stop may take before the bar says it did not
  var RECHECK = 15000;   // how often a call page not yet ended reads its call again (liveBar)
  var RECHECK_MOST = 120;   // and at most this often a bar: 30 min
  var DOC_OPEN = typeof WeakMap === "function" ? new WeakMap() : null;
  // a record's drawer (a call's transcript) belongs to its page: drawn to the body, it is closed once its page's anchor is out of the
  // document, whatever took the page away (another page, back or forward, a search jump, a draw the host threw away as stale).
  // A page still being put up has ORPHAN_GRACE to land.
  var ORPHAN_GRACE = 2500, ORPHAN_TICK = 1000, orphanTimers = typeof WeakMap === "function" ? new WeakMap() : null;
  // anchors: one from each drawing of its page. A redraw puts a new one up and takes the old one down, and a drawing may be thrown
  // away: the drawer is orphaned only when none of them is in the document
  function orphaned(st, now) {
    if (!st || !st.anchors || !st.anchors.length || now - (st.born || 0) <= ORPHAN_GRACE) return false;
    var here = st.anchors.filter(function (a) { return a.isConnected !== false });
    if (here.length) st.anchors = here;
    return !here.length;
  }
  function anchorTo(st, a) { if (a && st.anchors.indexOf(a) < 0) { st.anchors.push(a); st.born = Date.now() } }
  function orphanSweep(doc) {
    var st = DOC_OPEN && DOC_OPEN.get(doc);
    if (st && orphaned(st, Date.now()) && st.close) st.close();
    return !!(DOC_OPEN && DOC_OPEN.get(doc));
  }
  function orphanWatch(doc) {
    if (!orphanTimers || orphanTimers.get(doc) || typeof setInterval !== "function") return;
    var t = setInterval(function () { if (!orphanSweep(doc)) { clearInterval(t); orphanTimers.delete(doc) } }, ORPHAN_TICK);
    orphanTimers.set(doc, t);
  }
  var TFILTER = {}, ATTN_CAP = 5;
  // a list's filters live in the page's address, as its tab and sort do:
  // when=today|week|month, attn=1, by.<field>=<value>. The address is the truth: each drawing reads it, each pick writes it
  // (replaceState: no new history entry, no reload); the words typed in a search stay the page's own
  var PERIODS = { today: true, week: true, month: true };
  function addrOf(doc) { var w = doc && doc.defaultView; try { return w && w.location ? new URLSearchParams(w.location.search) : null } catch (e) { return null } }
  function filtersIn(doc, st) {
    var q = addrOf(doc); if (!q) return st;
    var pd = q.get("when"); st.period = pd && PERIODS[pd] ? pd : "";
    st.attn = q.get("attn") === "1"; st.by = {};
    q.forEach(function (v, k) { if (k.indexOf("by.") === 0 && k.length > 3 && k.length < 64 && v && v.length < 200) st.by[k.slice(3)] = v });
    return st;
  }
  function filtersOut(doc, st) {
    var w = doc && doc.defaultView, q = addrOf(doc); if (!q || !w.history || typeof w.history.replaceState !== "function") return;
    ["when", "attn"].forEach(function (k) { q.delete(k) });
    Array.from(q.keys()).forEach(function (k) { if (k.indexOf("by.") === 0) q.delete(k) });
    if (st.period) q.set("when", st.period);
    if (st.attn) q.set("attn", "1");
    Object.keys(st.by).forEach(function (k) { if (st.by[k]) q.set("by." + k, st.by[k]) });
    var s0 = q.toString();
    try { w.history.replaceState(w.history.state, "", w.location.pathname + (s0 ? "?" + s0 : "") + (w.location.hash || "")) } catch (e) {}
  }
  var WORDS0 = null;   // the page's words for its fields' values (a Frame's words: the Type's list view labels, host.js)
  var SOUNDS = typeof WeakMap === "function" ? new WeakMap() : null;   // per document: the recordings' audio elements by their door address, one per recording
  var SHUT = typeof WeakMap === "function" ? new WeakMap() : null;
  // a page's open tab, by the page's address and by its tabs' id: a redraw, or a page read again after a Save, keeps it
  var TABS_AT = {};
  function tabsAt(doc) { var w = doc && doc.defaultView; try { return w && w.location ? String(w.location.pathname) + String(w.location.search) : "" } catch (e) { return "" } }
  var TABS = typeof WeakMap === "function" ? new WeakMap() : null;
  // THE DOCK:
  // the drawer sits beside the page once the page has room (900 px of its own), else at its foot; the viewer's width, height and
  // collapse are remembered in this browser; collapsed, it is its one head line at the foot
  var DOCK = { minView: 900, nav: 260, width: 360, wmin: 280, wmax: 0.6, share: 0.3, hmin: 180, head: 52, step: 32, liveShare: 0.62, liveSide: 0.42 };   // hmin: open, never a clipped slice; dragged under it, it folds to its one row
  // said() cuts a plain text at the names it says (names: {name, lower case: {id, name}}) and its figures: [{s}, {s, t: "name", id}, {s, t: "fig"}]
  var FIGURE = "(?:[$\u20ac\u00a3]\\s?\\d+(?:,\\d{3})*(?:\\.\\d+)?(?:\\s?(?:million|billion|thousand|bn|[kmb]))?|\\d+(?:,\\d{3})*(?:\\.\\d+)?\\s?(?:%|percent|million|billion|thousand|bn|[kmx]|dollars|euros|seconds|minutes?|hours?|days?|weeks?|months?|years?)|\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?|\\d+\\.\\d+|\\d{2,})";
  var MONTH = "(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\\.?", BEFORE_MONTH = new RegExp("^\\s(?:of\\s)?" + MONTH + "(?![a-z])", "i"), AFTER_MONTH = new RegExp("(?:^|[^a-z])" + MONTH + "\\s$", "i");
  // a number that counts nothing: a year, a day of a month, a phone's part, a room or a page
  function plainNumber(w, before, after) {
    if (/[^\d.,]/.test(w)) return false;   // it has a unit
    if (/\($/.test(before) && /^\)/.test(after) && /^\d{3}$/.test(w)) return true;   // a phone's area code
    var verb = /^\s(?:of\s)?(?:may|march)(?![a-z])/.test(after) || /(?:^|[^a-z])(?:may|march)\s$/.test(before);   // “50 may join”: no month
    return /^(?:19|20)\d\d$/.test(w) || !verb && (BEFORE_MONTH.test(after) || AFTER_MONTH.test(before)) || /[+#]$|\d[\s)-]+$/.test(before) || /^[\s-]\d/.test(after) ||
      /(?:^|[^a-z])(?:room|page|section|chapter|version|number|no\.|line|day|phase|step|floor|gate|flight|task|issue)\s$/i.test(before);
  }
  // figs: cut at figures too; once: the ids already said, each a chip once
  function said(text, names, figs, once) {
    var all = names || {}, saw = once || {}, ns = Object.keys(all).filter(function (n) { return all[n] }).sort(function (a, b) { return b.length - a.length })
      .map(function (n) { return n.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&") });
    var re = new RegExp("(^|[^\\p{L}\\p{N}.,:/-])(?:" + (ns.length ? "(" + ns.join("|") + ")" : "(\\b\\B)") + "|(" + FIGURE + "))(?![\\p{L}\\p{N}]|[.,:/]\\d)", "giu"), out = [], at = 0, m;
    while ((m = re.exec(text))) {
      var from = m.index + m[1].length, w = m[2] || m[3]; if (!w) { re.lastIndex++; continue }
      var to = from + w.length, rec = m[2] ? all[w.toLowerCase()] : null; re.lastIndex = to;
      // a one-word name written with a capital is said with one: Hazel, never “no hazel in it”
      if (rec ? saw[rec.id] || !/\s/.test(rec.name) && rec.name.charAt(0) !== rec.name.charAt(0).toLowerCase() && w.charAt(0) !== rec.name.charAt(0)
              : !figs || plainNumber(w, text.slice(0, from), text.slice(to))) continue;
      if (from > at) out.push({ s: text.slice(at, from) });
      if (rec) saw[rec.id] = true;
      out.push(rec ? { s: w, t: "name", id: rec.id } : { s: w, t: "fig" }); at = to;
    }
    if (at < text.length) out.push({ s: text.slice(at) });
    return out;
  }
  function playAt(card, t) {
    var d = card && card.ownerDocument; if (!d || !d.querySelector) return;
    if (dockStore("collapsed") === "1") { var fb = d.querySelector(".shell-dock-fold"); if (fb && fb.click) fb.click() }
    var tr = d.querySelector(".shell-transcript");
    if (tr && tr.shellSeek) tr.shellSeek(t, true);
    if (tr && tr.querySelectorAll) { var hit = null; Array.prototype.forEach.call(tr.querySelectorAll(".shell-line[data-start]"), function (l) { if (+l.getAttribute("data-start") <= t) hit = l });
      if (hit && hit.scrollIntoView) try { hit.scrollIntoView({ block: "center" }) } catch (e) {} }
    Array.prototype.forEach.call(d.querySelectorAll(".shell-xturn-on"), function (c) { c.className = c.className.replace(/ shell-xturn-on\b/, "") });
    card.className += " shell-xturn-on";
  }
  function dockStore(k, v) {   // the fold holds on the page it was made on: another page opens it again
    var pg = k === "collapsed" && typeof location !== "undefined" ? "@" + location.search : "";
    try { var ls = typeof localStorage !== "undefined" ? localStorage : null; if (!ls) return null;
      if (arguments.length > 1) { ls.setItem("shell.dock." + k, String(v) + pg); return v } var x = ls.getItem("shell.dock." + k); return x == null || x.slice(x.length - pg.length) !== pg ? null : x.slice(0, x.length - pg.length) } catch (e) { return null } }

  var UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  // WHAT CHANGED FLASHES, in yellow, for a few seconds:
  // texts(root) counts the text of each element that holds text of its own; after a redraw, flash(root, before) marks each such
  // element whose text the last draw did not have with shell-flash (shell.css fades it out). Nothing is stored past the page.
  function texts(root) {
    var c = {}; if (!root || !root.querySelectorAll) return c;
    Array.prototype.forEach.call(root.querySelectorAll("*"), function (e) {
      var own = false; for (var i = 0; i < e.childNodes.length; i++) if (e.childNodes[i].nodeType === 3 && /\S/.test(e.childNodes[i].nodeValue)) { own = true; break }
      if (own) { var t = e.textContent.trim(); c[t] = (c[t] || 0) + 1 }
    });
    return c;
  }
  // WHAT THE PERSON CHOSE STAYS through a redraw: a folding section opened or folded by a press keeps that state on the next
  // drawing of the page, found again by its stable key, with the title and its occurrence as the fallback for unnamed sections.
  var FOLD_MEMORY = {};   // page and section -> last choice in this window
  function foldKeys(root) {
    var out = [], seen = {}; if (!root || !root.querySelectorAll) return out;
    Array.prototype.forEach.call(root.querySelectorAll(".shell-section"), function (sec) {
      var h = sec.firstChild; if (!h || h.getAttribute == null || h.getAttribute("role") !== "button") return;
      var t0 = h.firstChild, t = sec.id || (t0 && t0.nodeType === 3 ? String(t0.nodeValue) : String(h.textContent || "")), k = t + "#" + (seen[t] = (seen[t] || 0) + 1);
      out.push({ key: k, sec: sec, h: h });
    });
    return out;
  }
  // what an agent left in a text for itself, taken out before a person reads it: HTML comments, heading and quote marks at a line's
  // start, bold, italic and code marks (their words stay); [[Title|id]] and [words](url) are left for the link drawing
  var PROSE_MARKS = /\[\[[^\]]+\]\]|<!--|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\*\*\S|^[ \t]{0,3}#{1,6}[ \t]|`[^`]+`/im;
  // THE SAME THING SAID TWICE, drawn once: two open items whose words, past the small ones and the verbs of doing, are mostly the
  // same are one line; the later said stays, the other in its title. Nothing is written: both stay in the brain.
  var SMALL = /^(?:a|an|the|to|of|on|in|at|by|for|and|or|with|from|as|is|be|it|its|this|that|our|their|his|her|we|they|he|she|book|set|setup|up|arrange|schedule|send|share|have|hold|do|make|get|after|before|about|call\s|via)$/i;
  function thingWords(s) { return String(s || "").toLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, " ").split(/\s+/).filter(function (w) { return w && !SMALL.test(w) }) }
  function clockSecs(v) {
    if (typeof v === "number" && isFinite(v)) return v;
    var m = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/.exec(String(v == null ? "" : v).trim()); return m ? (+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3]) : null;
  }
  // get(row, field): the row's value as the page reads it
  function sameThing(xs, get) {
    get = get || function (r, k) { return r[k] };
    var out = [];
    (xs || []).forEach(function (r) {
      var w = thingWords(get(r, "name")), hit = -1;
      if (w.length >= 2) out.forEach(function (o, i) {
        if (hit >= 0 || String(get(o.r, "stage") || "") !== String(get(r, "stage") || "")) return;
        var both = w.filter(function (x) { return o.w.indexOf(x) >= 0 }).length;
        if (both >= 3 && both >= 0.6 * Math.min(w.length, o.w.length)) hit = i;
      });
      if (hit < 0) { out.push({ r: r, w: w, also: [] }); return }
      var o = out[hit], a = clockSecs(get(r, "at")), b = clockSecs(get(o.r, "at")), later = a != null && b != null && a > b;
      o.also.push(String(get(later ? o.r : r, "name"))); if (later) o.r = r; o.w = o.w.concat(w);
    });
    return out.map(function (o) { return o.also.length ? Object.assign({}, o.r, { shell_also: o.also.join(" \u00b7 ") }) : o.r });
  }
// a turn's first sentence and the rest: the end of a sentence is . ! or ? then a space, outside [[...]]
function headGist(s) {
  s = String(s == null ? "" : s).trim(); var depth = 0;
  for (var i = 0; i < s.length - 1; i++) {
    if (s[i] === "[" && s[i + 1] === "[") { depth++; i++; continue }
    if (s[i] === "]" && s[i + 1] === "]") { depth = Math.max(0, depth - 1); i++; continue }
    if (!depth && /[.!?]/.test(s[i]) && /\s/.test(s[i + 1]) && i > 12) return [s.slice(0, i + 1).trim(), s.slice(i + 1).trim()];
  }
  return [s, ""];
}

  function proseClean(s) {
    return String(s == null ? "" : s).replace(/<!--[\s\S]*?(?:-->|$)/g, "").replace(/^[ \t]{0,3}#{1,6}[ \t]+/gm, "").replace(/^[ \t]{0,3}>[ \t]?/gm, "")
      .replace(/\*\*(?=\S)([^*]+?)\*\*/g, "$1").replace(/__(?=\S)([^_]+?)__/g, "$1").replace(/(^|[\s(])\*(?=[^\s*])([^*\n]+?)\*(?=[\s).,;:!?]|$)/g, "$1$2")
      .replace(/`([^`\n]+)`/g, "$1").replace(/[ \t]{2,}/g, " ").replace(/\s*\n\s*/g, " ").trim();
  }
  // a [[...]] that is no [[Name|<id>]] is its words, never its brackets: [[Name|]] is Name, [[<id>|Name]] is [[Name|<id>]],
  // [[Page|its words]] is its words, [[Page]] is Page; a lone [[ or ]] goes
  var WL_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  function wikiPlain(s) {
    return String(s == null ? "" : s).replace(/\[\[([^\[\]\n]{0,300})\]\]/g, function (all, inner) {
      var xs = inner.split("|").map(function (x) { return x.trim() }), id = null, words = [];
      xs.forEach(function (x) { if (!id && WL_ID.test(x)) id = x; else if (x) words.push(x) });
      if (id && words.length) return "[[" + words[0].replace(/\|/g, " ") + "|" + id + "]]";
      return words.length ? words[words.length - 1] : "";
    }).split(/(\[\[[^\[\]|]{1,300}\|[0-9a-fA-F-]{36}\]\])/).map(function (x, i) { return i % 2 ? x : x.replace(/\[\[|\]\]/g, "") }).join("");   // a lone [[ or ]] goes; the links stay
  }
  function choices(root) {
    var c = {}; foldKeys(root).forEach(function (o) { var v = o.sec.getAttribute("data-chose"); if (v === "open" || v === "folded") c[o.key] = v }); return c;
  }
  function keepChoices(root, c) {
    foldKeys(root).forEach(function (o) {
      var v = c[o.key]; if (!v) return;
      var on = /shell-folded/.test(o.sec.className);
      if (v === "open" && on) o.sec.className = o.sec.className.replace(/ shell-folded\b/, "");
      if (v === "folded" && !on) o.sec.className += " shell-folded";
      o.h.setAttribute("aria-expanded", v === "open" ? "true" : "false"); o.sec.setAttribute("data-chose", v);
    });
  }
  function flash(root, before) {
    if (!before || !root || !root.querySelectorAll) return;
    var left = {}; Object.keys(before).forEach(function (k) { left[k] = before[k] });
    Array.prototype.forEach.call(root.querySelectorAll("*"), function (e) {
      var own = false; for (var i = 0; i < e.childNodes.length; i++) if (e.childNodes[i].nodeType === 3 && /\S/.test(e.childNodes[i].nodeValue)) { own = true; break }
      if (!own) return;
      var t = e.textContent.trim();
      if (left[t] > 0) { left[t]--; return }
      if (e.classList) { e.classList.remove("shell-flash"); void e.offsetWidth; e.classList.add("shell-flash") }
    });
  }
  function has(v) { return typeof v === "string" ? v.trim() !== "" : typeof v === "number" || typeof v === "boolean" }   // blank text is missing
  // a link's address comes only from the Shell's own brain.href(key); anything not a page address is drawn as plain text
  function hrefOf(brain, key) {
    if (!has(key) || !brain || typeof brain.href !== "function") return null;
    var h = brain.href(String(key));
    return typeof h === "string" && /^(\/(?!\/)|\?|#|https?:\/\/)/.test(h) ? h : null;   // "//host" is another site: no
  }
  // a header's sort link: an address on this page only (?query or /path), never another site or a script
  // (“/\host” and “/<TAB>/host” are other sites to a browser too: no backslash or space anywhere, no “//” or “/\” at the start)
  function hereOf(h) { return typeof h === "string" && /^(\?|\/(?![\/\\]))[^\s\\]*$/.test(h) ? h : null }
  // a record page's link (Page.facts to, Sources href): a record's id (rec draws its address) or an https page with no space or
  // backslash, nothing else (no ?query, /path, #anchor or another scheme): anything else draws as plain text
  function linkOf(h, rec) { h = typeof h === "string" ? h.trim() : ""; return UUID.test(h) ? (typeof rec === "function" ? rec(h) : null) : /^https:\/\/[^\s\\]+$/.test(h) ? h : null }

  // a source line as chips: one per kind (the part before the first ":", else its first word), counted; ids and addresses
  // stay in the chip's title, never drawn
  function chips(src) {
    if (!has(src)) return [];
    var by = {}, order = [];
    var parts = [], cur = "", depth = 0;   // split on ";" outside brackets: "(pasted; fragmentary)" stays one source
    String(src).split("").forEach(function (ch) {
      if (ch === "(" || ch === "[") depth++; else if ((ch === ")" || ch === "]") && depth) depth--;
      if (ch === ";" && !depth) { parts.push(cur); cur = "" } else cur += ch;
    });
    parts.push(cur);
    parts.map(function (x) { return x.trim() }).filter(Boolean).forEach(function (x) {
      var u = /^https?:\/\/(?:www\.)?([^\/\s?#:]+)/i.exec(x);   // an address is named by its host: example.com
      var m = /^([A-Za-z][A-Za-z ._-]{0,30}?):/.exec(x), k = (u ? u[1] : m ? m[1] : x.split(/[\s,(]/)[0]).toLowerCase();
      if (!/^[a-z][a-z ._-]{0,30}$/.test(k)) k = null;
      var key = k || "";
      if (!by[key]) { by[key] = { kind: k, items: [] }; order.push(key) }
      by[key].items.push(x);
    });
    return order.map(function (k) { var c = by[k]; if (c.kind == null) c.kind = MARK(); return c });
  }

  function hasValue(v) { return Array.isArray(v) ? v.some(has) : has(v) }
  // where a frame puts what it holds: fields (kv) and links (refs), or a section holding only those, go in the rail
  var RAIL = { kv: true, refs: true, people: true, links: true, note: true };   // people, links, note: a record's aside
  function railed(n) {
    if (!isObj(n)) return false;
    if (RAIL[n.c]) return true;
    if (n.c === "section" && isObj(n.p) && n.p.side === "on") return true;   // a section that asks for the side column
    return n.c === "section" && Array.isArray(n.kids) && n.kids.length > 0 && n.kids.every(function (k) { return isObj(k) && RAIL[k.c] });
  }

  // after a page is in the document: show More only where a clamped text overflows
  function fit(root) {
    if (!root || typeof root.querySelectorAll !== "function") return;
    root.querySelectorAll(".shell-clamp").forEach(function (t) {
      var b = t.parentNode && t.parentNode.querySelector(".shell-more");   // in the row's foot, beside its sources
      if (b) b.hidden = !t.hasAttribute("data-cut") && !(t.scrollHeight > t.clientHeight + 1);   // cut to its first sentence, More stays: the rest is behind it
    });
  }

  // long text: a small markdown reader that builds nodes only (it never parses markup). Headings, paragraphs, lists, tables, links
  // (http(s) only), inline code and code blocks; anything else stays as the text it was. A picture on a line of its own,
  // ![alt](<uuid>) or ![alt](/v1/bytes/<uuid>), is the picture kept here; any other address stays text
  var MD_PIC = /^\s*!\[([^\]\n]{0,200})\]\(\s*(?:\/v1\/bytes\/)?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\s*\)\s*$/i;
  function mdBlocks(src) {
    var L = String(src).replace(/\r\n?/g, "\n").split("\n"), out = [], i = 0, m;
    // Keep pipes inside record links and inline code in their cell.
    function cells(s) {
      var row = s.trim().replace(/^\|/, "").replace(/\|$/, ""), values = [], from = 0;
      row.replace(/\[\[[^\]\n]*\]\]|`[^`\n]*`|\\\||\|/g, function (match, pos) {
        if (match === "|") { values.push(row.slice(from, pos)); from = pos + 1 }
        return match;
      });
      values.push(row.slice(from));
      return values.map(function (x) { return x.trim().replace(/\\\|/g, "|") });
    }
    function tableAt(j) {
      return /^\s*\|/.test(L[j]) && j + 1 < L.length && /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/.test(L[j + 1]);
    }
    while (i < L.length) {
      var s = L[i];
      if (!s.trim()) { i++; continue }
      if (/^\s*```/.test(s)) {
        var code = [], lang = s.trim().slice(3).trim().split(/\s+/)[0];
        i++; while (i < L.length && !/^\s*```/.test(L[i])) code.push(L[i++]);
        i++; out.push({ t: "code", v: code.join("\n"), lang: /^[\w.+#-]{1,30}$/.test(lang) ? lang : "" }); continue;
      }
      if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(s)) { out.push({t:"rule"}); i++; continue }
      if (/^\s*>/.test(s)) {
        var quote = [];
        while (i < L.length && /^\s*>/.test(L[i])) quote.push(L[i++].replace(/^\s*> ?/, ""));
        out.push({t:"quote",v:quote.join("\n")}); continue;
      }
      if ((m = /^(#{1,6})\s+(.*)$/.exec(s))) { out.push({ t: "h", n: m[1].length, v: m[2].replace(/\s+#+\s*$/, "") }); i++; continue }
      if ((m = MD_PIC.exec(s))) { out.push({ t: "img", alt: m[1].trim(), src: "/v1/bytes/" + m[2].toLowerCase() }); i++; continue }
      if (tableAt(i)) {
        var head = cells(s), body = []; i += 2;
        while (i < L.length && /^\s*\|/.test(L[i])) body.push(cells(L[i++]));
        out.push({ t: "table", head: head, body: body }); continue;
      }
      if ((m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(s))) {
        var ordered = /\d/.test(m[1]), items = [], first = ordered ? parseInt(m[1], 10) : 1;
        while (i < L.length && (m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(L[i])) && /\d/.test(m[1]) === ordered) { items.push(m[2]); i++ }
        out.push({ t: ordered ? "ol" : "ul", items: items, start: first }); continue;
      }
      var para = [];
      while (i < L.length && L[i].trim() && !/^(#{1,6})\s|^\s*(?:```|>|(?:-{3,}|\*{3,}|_{3,})\s*$|(?:[-*+]|\d+[.)])\s+)/.test(L[i]) && !MD_PIC.test(L[i]) && !tableAt(i)) para.push(L[i++].trim());
      if (!para.length) para.push(L[i++].trim());
      out.push({ t: "p", v: para.join(" ") });
    }
    return out;
  }
  // a record named in the text: [[Title|<id>]] (or [[<id>|Title]]: whichever side is an id) is a link to its page; [[Title]], no
  // id, names a page not written yet (wl, red); [[A|B]] with no id on either side stays the text it was
  function mdInline(src) {   // runs: {t:"s"|"code"|"a"|"b"|"i"|"wl", v, href, id}; bold and italic hold plain text, never more markup
    var re = /\[\[([^\[\]|\n]{1,200})(?:\|([^\[\]|\n]{0,200}))?\]\]|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*(?=\S)([^*]+?)\*\*|\*(?=[^\s*])([^*]+?)\*/g, out = [], last = 0, m;
    src = String(src);
    while ((m = re.exec(src))) {
      if (m[1] !== undefined) {
        var w1 = m[1].trim(), w2 = m[2] === undefined || !m[2].trim() ? null : m[2].trim(), wid = w2 !== null && UUID.test(w2) ? w2 : w2 !== null && UUID.test(w1) ? w1 : null;
        if (w2 !== null && !wid) { if (m.index > last) out.push({ t: "s", v: src.slice(last, m.index) }); out.push({ t: "s", v: w2 }); last = re.lastIndex; continue }   // [[Page|its words]]: its words, never the brackets
        if (!(wid ? (wid === w1 ? w2 : w1) : w1)) { if (m.index > last) out.push({ t: "s", v: src.slice(last, m.index) }); last = re.lastIndex; continue }
        if (m.index > last) out.push({ t: "s", v: src.slice(last, m.index) });
        out.push({ t: "wl", v: wid ? (wid === w1 ? w2 : w1) : w1, id: wid ? wid.toLowerCase() : null });
        last = re.lastIndex; continue;
      }
      if (m.index > last) out.push({ t: "s", v: src.slice(last, m.index) });
      out.push(m[3] !== undefined ? { t: "code", v: m[3] } : m[4] !== undefined ? { t: "a", v: m[4], href: m[5] } : m[6] !== undefined ? { t: "b", v: m[6] } : { t: "i", v: m[7] });
      last = re.lastIndex;
    }
    if (last < src.length) out.push({ t: "s", v: src.slice(last) });
    out.forEach(function (r) { if (r.t === "s") r.v = r.v.replace(/\[\[|\]\]/g, "") });   // a lone [[ or ]] never shows
    return out;
  }

  var SVG = "http://www.w3.org/2000/svg";
  // a tint for a chip, picked from its own text so the same kind always wears the same tint (shell.css .shell-tint0..5)
  function tint(s) { var h = 0; String(s).split("").forEach(function (ch) { h = (h * 31 + ch.charCodeAt(0)) >>> 0 }); return " shell-tint" + (h % 6) }
  function typeClass(t) { return /^[A-Z][A-Za-z0-9]*$/.test(String(t)) ? " shell-t-" + t : "" }

  // live values (a Text's {{read:<id>/<field>}}): liveValue(doc, brain, id, field, batch) answers
  // a span holding the missing mark and adds it to batch; the batch reads every record its spans name in one go, once this turn
  // (brain.byIds: one GET /v1/nodes?ids= a 50), then fills each span with its field, its hover when and from which record
  function liveBatch(brain) {
    var b = { open: true, want: {}, slots: [] };
    b.add = function (id, field, sp) {
      b.want[id] = true; b.slots.push({ id: id, field: field, sp: sp });
      if (b.slots.length === 1) Promise.resolve().then(function () { b.open = false; fillLive(brain, Object.keys(b.want), b.slots) });
    };
    return b;
  }
  function fillLive(brain, ids, slots) {
    var read = typeof brain.byIds === "function" ? Promise.resolve(brain.byIds(ids))
      : typeof brain.byId === "function" ? Promise.all(ids.map(function (id) { return Promise.resolve(brain.byId(id)).then(null, function () { return null }) })).then(function (rs) {
          var o = {}; ids.forEach(function (id, i) { o[id] = rs[i] }); return o })
      : Promise.resolve({});
    return read.then(function (by) {
      var S = WORDS().SENTENCES || {}, t = WHEN.time(new Date(typeof brain.now === "function" ? brain.now() : Date.now()).toISOString()) || "";
      slots.forEach(function (sl) {
        var rec = by && by[sl.id], b = rec && rec.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (x) { b = null }
        if (!b || typeof b !== "object") return;
        var v = sl.field.split("/").reduce(function (x, k) { return x && typeof x === "object" ? x[k] : undefined }, b);
        if (Array.isArray(v)) v = v.filter(has).map(String).join(", ");
        if (!has(v)) return;
        sl.sp.textContent = String(v);
        if (has(S.live_read)) sl.sp.setAttribute("title", String(S.live_read).replace("{t}", t).replace("{kind}", has(b.kind) ? String(b.kind) : ""));
      });
    }, function () {});
  }
  function liveValue(doc, brain, id, field, batch) {
    var sp = doc.createElement("span"), m = doc.createElement("span"); sp.className = "shell-lv"; m.className = "shell-missing"; m.textContent = MARK(); sp.appendChild(m);
    id = String(id || "").toLowerCase();
    if (UUID.test(id) && brain && batch && /^[a-z_][a-z0-9_]{0,60}(?:\/[a-z0-9_]{1,60}){0,3}$/.test(String(field))) batch.add(id, String(field), sp);
    return sp;
  }

  // Resolve only within the references supplied by this record. A duplicate
  // name has no destination, even if one of the records ranks higher in search.
  // Only the rendered page knows the full, scoped reference set. The graph
  // can show a subset of those records without resolving names a second time.
  const lineRefs = new WeakMap();
  function pageRoles(root) {
    const roles = new Map();
    for (const line of root.querySelectorAll(".shell-kv-name-line")) {
      const entry = lineRefs.get(line);
      if (!entry || !entry.role) continue;
      roles.set(entry.id, roles.has(entry.id) && roles.get(entry.id) !== entry.role ? null : entry.role);
    }
    return roles;
  }
  function namedLines(values, refs) {
    const normalize = s => String(s || "").normalize("NFC").trim().replace(/\s+/g, " ").toLowerCase();
    const index = new Map();
    for (const ref of Array.isArray(refs) ? refs : []) {
      if (!ref || !ref.name || !UUID.test(String(ref.key))) continue;
      const key = normalize(ref.name);
      index.set(key, index.has(key) && index.get(key) !== ref.key ? null : ref.key);
    }
    return (Array.isArray(values) ? values : []).filter(has).map(value => {
      const text = String(value).trim(), source = /\s*\(([^()]{1,200})\)\s*$/.exec(text);
      const body = source ? text.slice(0, source.index) : text, cut = /\s+[—–-]\s+/.exec(body);
      const name = cut ? body.slice(0, cut.index).trim() : body;
      return { name, id: index.get(normalize(name)) || null, role: cut ? body.slice(cut.index + cut[0].length).trim() : "", source: source && source[1] };
    });
  }
  function paint(doc, comp, data, brain, flows, kept, subject) {
    var MISSING = MARK();   // the missing mark, as the words say it (read once a draw: the words are loaded before the first)
    var cur = { row: null, data: {} }, drawers = {}, anchors = {};   // while a drawer draws: its row and its pick reads
    function el(tag, cls) { var e = doc.createElement(tag); if (cls) e.className = cls; return e }
    // a door's “connect first” (host.js door: err.connect): a Connect press beside the refusal, which opens the viewer's own Grant's sign-in
    // (brain.connectGrant) and comes back here; any other refusal: nothing
    function connectOffer(box, err) {
      var old = box.querySelector(".shell-connect-first"); if (old) old.remove();
      if (!err || !err.connect || !brain || typeof brain.connectGrant !== "function") return false;
      var L = LABELS_(), b = box.appendChild(el("button", "shell-connect-first")); b.type = "button"; b.textContent = L.connect;
      b.addEventListener("click", function () {
        b.disabled = true;
        Promise.resolve().then(function () { return brain.connectGrant(err.connect) }).then(function (u) { var w = doc.defaultView || (typeof window !== "undefined" ? window : null); if (w) w.location.assign(u) },
          function (e2) { b.disabled = false; b.textContent = L.connect + (e2 && e2.message ? " \u00b7 " + String(e2.message).slice(0, 80) : "") });
      });
      return true;
    }
    function worded(field, v) {
      if (typeof v !== "string") return v;
      var w = (WORDS0 || []).filter(function (x) { return x.field === field && x.value === v })[0];
      return w && has(w.word) ? w.word : v;
    }
    function markOf(field, v) {   // the page's mark for a field's value (its Type's view marks): on, going, or none
      var w = (WORDS0 || []).filter(function (x) { return x.field === field && x.value === v && (x.mark === "on" || x.mark === "going") })[0];
      return w ? w.mark : null;
    }
    // a frame's value given as a list: its first entry that resolves (and that ok takes), each read as the viewer's page read it
    function firstOf(v, ok) { if (!Array.isArray(v)) return val(v); for (var i = 0; i < v.length; i++) { var y = val(v[i]); if (has(y) && (!ok || ok(v[i], y))) return y } return null }
    function fieldOf(v) { return isRef(v) ? String(v.of || "").split("/").pop() : "status" }
    function val(v) {
      if (isRow(v)) return at(cur.row, v.row);
      return isRef(v) ? at(Object.prototype.hasOwnProperty.call(cur.data, v.read) ? cur.data[v.read] : data[v.read], v.of) : v;
    }
    function fill(e, v) {
      if (Array.isArray(v)) { v = v.filter(has).map(String); v = v.length ? v.join(", ") : null }   // a list of texts reads as one line
      if (typeof v === "string" && WHEN.parse(v)) { e.textContent = WHEN.full(v); e.setAttribute("title", v.trim()); return e }   // a time reads one way everywhere
      if (has(v)) e.textContent = String(v);
      else { var m = el("span", "shell-missing"); m.textContent = MARK(); e.appendChild(m) }
      return e;
    }
    function put(parent, tag, cls, v) { return parent.appendChild(fill(el(tag, cls), v)) }
    // a red badge's press under it (view.retry): the row's call through the connection door, as the viewer
    function retryPress(brain, box, r) {
      var on = String(r.shell_retry_on || "").split(" "), args;
      if (!has(r.shell_retry) || on.length !== 2 || !brain || typeof brain.ask !== "function") return;
      try { args = JSON.parse(String(r.shell_retry_args || "{}")) } catch (e) { return }
      var b = box.appendChild(el("button", "shell-retry")); b.type = "button"; b.textContent = String(r.shell_retry);
      b.addEventListener("click", function (e) {
        if (e && e.stopPropagation) e.stopPropagation();
        b.disabled = true;
        Promise.resolve().then(function () { return brain.ask("connection", { connection: on[0], call: on[1], args: args }) }).then(function () {}, function () { b.disabled = false });
      });
    }
    function peopleOf(brain, onS, argS) {   // the names, the same name once, each answer kept for the page's life; null when it can't ask
      var on = String(onS || "").split(" ");
      if (on.length !== 2 || !brain || typeof brain.ask !== "function") return null;
      var k = onS + " " + String(argS || "");
      if (!ROSTER.got[k]) {
        var args; try { args = JSON.parse(String(argS || "{}")) } catch (e) { args = {} }
        ROSTER.got[k] = peopleTurn(function () { return brain.ask("connection", { connection: on[0], call: on[1], args: args }) })
          .then(function (a) {
            var seen = {}, out = [];
            (a && Array.isArray(a.participants) ? a.participants : []).forEach(function (p) {
              var n = p && typeof p.name === "string" ? p.name.trim() : "";
              if (n && !seen[n.toLowerCase()]) { seen[n.toLowerCase()] = 1; out.push(n) }
            });
            return out;
          }, function (e) { return e && e.refused ? false : null });   // false: the door refused (no longer theirs to see); null: it could not ask
      }
      return ROSTER.got[k];
    }
    // an address or a page outside, as a link said by itself (ruth@example.com, example.com/in/ruth); anything else stays text
    function webLink(v) {
      var s = String(v).trim(), h = /^https:\/\/[^\s\/]+\.[^\s]+$/.test(s) ? s : /^[^\s@:\/?&]+@[^\s@:\/?&]+\.[^\s@:\/?&]+$/.test(s) ? "mailto:" + s : null;
      var x = el(h ? "a" : "span", "shell-web-link");
      if (h) { x.setAttribute("href", h); if (h === s) { x.setAttribute("target", "_blank"); x.setAttribute("rel", "noopener noreferrer") } }
      x.textContent = h === s ? s.replace(/^https:\/\/(www\.)?/, "").replace(/\/$/, "") : s;
      return x;
    }
    // a picture the app may draw: one kept here (/v1/bytes/<id>, keep_picture), or an https one (the core's own rule lets few in);
    // a bare Picture id is the one kept here
    function picUrl(v) { var u = String(v || "").trim(); if (/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(u)) u = "/v1/bytes/" + u; return /^https:\/\/\S{3,500}$/.test(u) || /^\/v1\/bytes\/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(u) ? u : null }
    function avatarEl(name, url, square, size) {
        var a = el("span", "shell-avatar-x" + (square ? " shell-avatar-sq " : " ") + hue(name)), sz = Number(size) || 32;   // a person wears their colour
        a.setAttribute("aria-hidden", "true");   // the name beside it says who; its initials are not read into the name
        a.setAttribute("style", "width:" + sz + "px;height:" + sz + "px;font-size:" + Math.round(sz * 0.38) + "px" + (square ? ";border-radius:" + Math.round(sz / 4) + "px" : ""));
        var ini = function () { a.textContent = initials(String(name || "")) };
        var u = picUrl(url);
        ini();   // initials show at once; a photo, when it loads, covers them (a lazy photo inside a scrolling table may never load)
        if (u) { var im = a.appendChild(el("img", "shell-av-photo")); im.alt = String(name || ""); im.referrerPolicy = "no-referrer"; im.decoding = "async";
          im.addEventListener("error", function () { im.remove() }); im.src = u }
        return a;
    }
    // ONE resolver for a person's name on a page: the Persons linked to the page's record (people_of), read
    // once per record, a name matched to one by its name or an alias however the call spelled it (“Ames, Ruth”, “(Presentation)”,
    // accents); a hit opens that Person and reads as the record says. The head's chips, the transcript's speakers, the exchange's and the
    // cards' people all ask it; a name with no record stays words
  function personKey(s) {
    var t = String(s || "").replace(/\(.*?\)/g, " ").trim(), m = /^([^,]+),\s*([^,]+)$/.exec(t); if (m) t = m[2] + " " + m[1];
    return t.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").split(/[^a-z0-9]+/).filter(Boolean).sort().join(" ");
  }
  var PEOPLE_BY = {};   // record id -> {at, p: Promise of {nameKey: {id, name}}}
  function peopleByName(brain, rec) {
    if (!rec || !brain || typeof brain.v1 !== "function") return Promise.resolve({});
    var c = PEOPLE_BY[rec], now = Date.now(); if (c && now - c.at < 60000) return c.p;
    var p = Promise.resolve(brain.v1("/nodes?ids=" + encodeURIComponent(rec) + "&facts_limit=1&links_limit=200&ends=1&ends_kinds=Person")).then(function (a) {
      var n = a && a.nodes && a.nodes[0], by = {};
      ((n && n.links) || []).forEach(function (l) {
        var b = l && l.node && (typeof l.node.body === "string" ? (function () { try { return JSON.parse(l.node.body) } catch (x1) { return null } })() : l.node.body);
        if (!b || b.kind !== "Person" || l.node.ended) return;
        [b.name].concat(Array.isArray(b.aliases) ? b.aliases : []).forEach(function (nm) { var k = personKey(nm); if (k && !by[k]) by[k] = { id: String(l.node.id), name: String(b.name || nm) } });
      });
      return by;
    }, function () { return {} });
    PEOPLE_BY[rec] = { at: now, p: p };
    return p;
  }
  // a drawn name (a .shell-person span) once it is on the page: the page's people resolve it; inside a link it is only renamed
  function personLink(brain, w, name) {
    if (w && w.classList && !w.querySelector(".shell-av")) w.classList.add("shell-pc", hue(name));   // a name chip wears its person's colour
    setTimeout(function () {
      if (!w || !w.closest || !w.isConnected) return;
      var f = w.closest("[data-people-of]") || (w.ownerDocument && w.ownerDocument.querySelector("[data-people-of]"));
      var rec = f && f.getAttribute("data-people-of"); if (!rec) return;
      peopleByName(brain, rec).then(function (by) {
        var hit = by[personKey(name)]; if (!hit || !w.isConnected) return;
        var last = w.lastChild; if (last && last.nodeType === 1 && !last.classList.contains("shell-av")) last.textContent = hit.name;
        var av = w.querySelector(".shell-av"); if (av) av.textContent = initials(hit.name);
        if (w.tagName === "A" || (w.parentNode && w.parentNode.closest && w.parentNode.closest("a"))) return;
        var a = w.ownerDocument.createElement("a"); a.className = w.className + " shell-person-link"; a.setAttribute("href", hrefOf(brain, hit.id) || "/?o=" + hit.id);
        while (w.firstChild) a.appendChild(w.firstChild);
        w.parentNode.replaceChild(a, w);
      });
    }, 0);
  }
  function hue(n) { var h = 0, w = String(n || "").trim().toLowerCase().replace(/\(.*?\)/g, " ").split(/[\s@._-]+/).filter(Boolean), t = w.length ? w[0].charAt(0) + (w.length > 1 ? w[w.length - 1].charAt(0) : "") : "";   // by initials: one person spelt two ways keeps one colour
    for (var i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) >>> 0; return "shell-av-h" + (h % 8) }   // a person keeps one colour everywhere
  function initials(n) { var w = n.replace(/\([^)]*\)|\[[^\]]*\]/g, " ").split(/\s+/).map(function (x) { return x.replace(/^[^\p{L}\p{N}]+/u, "") }).filter(has); return ((w[0] ? w[0].charAt(0) : "") + (w.length > 1 ? w[w.length - 1].charAt(0) : "")).toUpperCase() }
    // the names last seen are drawn at once (kept across visits, this sign-in's own: brain.keptGet), the live answer asked as
    // before; the cell is drawn again only when the live names differ
    function peopleCell(brain, td, r) {
      var box = td.appendChild(el("span", "shell-people")), got = peopleOf(brain, r.shell_people_on, r.shell_people_args);
      if (!got && has(r.shell_people_names)) got = Promise.resolve(String(r.shell_people_names).split("\n").filter(has));   // the record's own list
      if (!got) { box.textContent = MARK(); return }
      var k = "people " + String(r.shell_people_on) + " " + String(r.shell_people_args || ""), drawn = null, live = false;
      var draw = function (names) {
        var was = JSON.stringify(names || []); if (was === drawn) return; drawn = was;
        box.textContent = ""; box.removeAttribute("title"); box.removeAttribute("aria-label");
        if (!names || !names.length) { box.textContent = MARK(); return }
        box.setAttribute("title", names.join(", ")); box.setAttribute("aria-label", names.join(", "));
        names.slice(0, 3).forEach(function (n) { put(box, "span", "shell-av shell-av-named " + hue(n), initials(n)) });   // a person keeps one colour everywhere
        if (names.length > 3) put(box, "span", "shell-av shell-av-more", "+" + (names.length - 3));
      };
      if (typeof brain.keptGet === "function") Promise.resolve(brain.keptGet(k)).then(function (t) {
        if (live || typeof t !== "string") return; var n; try { n = JSON.parse(t) } catch (e) { return }
        if (Array.isArray(n) && n.every(function (x) { return typeof x === "string" })) draw(n);
      }, function () {});
      got.then(function (names) {
        live = true; if (names === null && drawn !== null) return;   // a failed ask leaves the kept names standing
        if (names === false) { if (typeof brain.keptDrop === "function") brain.keptDrop(k); names = null }   // refused: the kept names go too
        draw(names);
        if (names && typeof brain.keptPut === "function") brain.keptPut(k, JSON.stringify(names));   // a failed ask keeps the last names
      });
    }
    // a Sources part's rows, as drawn: its title's link through linkOf, the rest as given (srcState works out stale)
    function srcItems(p) { return (rows(p.items) || []).map(function (r) { return { id: UUID.test(String(val(r.href) || "").trim()) ? String(val(r.href)).trim().toLowerCase() : null, name: val(r.name), tier: val(r.tier), stale: has(val(r.stale)) ? val(r.stale) === true || val(r.stale) === "true" || val(r.stale) === "on" : null, space: val(r.space),
      href: linkOf(val(r.href), recordHref), kind: val(r.kind), overdue: val(r.overdue), seen_at: val(r.seen_at), interval: val(r.interval) } }) }
    // the source ids the page's Sources parts anchor (#src-<id>, the first row of each id): where a Prose's [n] jumps; read once a draw.
    // A Prose never numbers by these rows: its [n] are its own cites (ids), read back as the reader
    var PAGE_SRC = null, SRC_ANCH = {};
    function pageSources() {
      if (PAGE_SRC) return PAGE_SRC;
      PAGE_SRC = {}; (function walk(n) { if (!n || typeof n !== "object") return; if (n.c === "sources") srcItems(n.p || {}).forEach(function (s) { if (s.id) PAGE_SRC[s.id] = true }); (n.kids || []).forEach(walk) })(comp && comp.page);
      return PAGE_SRC;
    }
    // a Prose's cites (a read of the Statement body's cites: source ids in order; or ids written as one line) -> [id]
    function citesOf(v) { v = val(v); var xs = Array.isArray(v) ? v : typeof v === "string" ? v.split(/[\s,]+/) : []; return xs.map(function (x) { return typeof x === "string" ? x.trim().toLowerCase() : "" }) }
    // each cited id read back as the reader (brain.byIds, the records' own read): {id: {name, tier, kind, seen_at, interval}}; hidden,
    // missing or a failed read: left out (so Private). A thrown or failed read as a whole: {}
    function citeReads(ids) {
      var ok = ids.filter(function (id) { return UUID.test(id) });
      if (!ok.length || !brain) return Promise.resolve({});
      return Promise.resolve().then(function () {
        return typeof brain.byIds === "function" ? brain.byIds(ok) : typeof brain.byId === "function" ? Promise.all(ok.map(function (id) { return Promise.resolve(brain.byId(id)).then(null, function () { return null }) }))
          .then(function (rs) { var o = {}; ok.forEach(function (id, i) { o[id] = rs[i] }); return o }) : {};
      }).then(function (rs) {
        var out = {};
        ok.forEach(function (id) {
          var r = rs && rs[id], b = r && r.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (x) { b = null }
          if (!r || !isObj(b) || String(r.id || "").toLowerCase() !== id) return;
          out[id] = { name: has(b.name) ? String(b.name) : has(b.title) ? String(b.title) : "", tier: b.tier, kind: has(b.sort) ? String(b.sort) : null, seen_at: b.seen_at, interval: b.interval };
        });
        return out;
      }, function () { return {} });
    }
    // a new record of Type kind, About this one, as the viewer (Addfact's node, Note): never a change to an old one
    // at most NOTE_MAX characters, in code as well as the box's maxLength: past that it is refused, the Shell's own refusal look
    var NOTE_MAX = 2000;   // the note Type's own text max
    function writeAbout(kind, text) { if (String(text).length > NOTE_MAX) return Promise.reject(new Error("too_long"));
      return brain.write([{ op: "node", as: "n", body: { kind: kind, text: text, at: new Date().toISOString() } }, { op: "link", src: "n", dst: String(subject), kind: 103 }]) }
    // a word or value as plain text (never read as a time, never markup)
    function plainText(parent, tag, cls, v) { var x = parent.appendChild(el(tag, cls)); x.textContent = String(v == null ? "" : v); return x }
    // a link's query (an item's query: {name: a value, or a read's field}): each pair URL-encoded and added after the address,
    // which stays as it is (an https page or this site's own, from linkOf), so a query never moves its host or path; an address
    // with a #, a name not plain, more than 8 pairs, or a value not there: no link at all, never a link without its query
    function queryOf(h, q) {
      if (q === undefined || q === null) return h;
      if (!h || !isObj(q) || h.indexOf("#") >= 0) return null;
      var ks = Object.keys(q), out = [];
      if (!ks.length || ks.length > 8) return null;
      for (var i = 0; i < ks.length; i++) {
        var v = val(q[ks[i]]); if (typeof v === "number" && isFinite(v)) v = String(v);
        if (!/^[A-Za-z][A-Za-z0-9_.-]{0,39}$/.test(ks[i]) || !(typeof v === "string" && v.trim() && v.length <= 500)) return null;
        out.push(encodeURIComponent(ks[i]) + "=" + encodeURIComponent(v));
      }
      return h + (h.indexOf("?") < 0 ? "?" : "&") + out.join("&");
    }
    function asideList(c, p) {
      var its = (rows(p.items) || []).filter(function (r) { return has(val(r.name)) });
      if (!its.length) { var none = el("div", "shell-empty"); none.hidden = true; return none }
      var e = el("section", "shell-aside shell-aside-" + c);
      plainText(e, "h2", "shell-aside-label", String(val(p.title)) + (c === "people" ? " \u00b7 " + its.length : ""));
      if (c === "people") {
        var bx = e.appendChild(el("div", "shell-aside-box"));
        its.forEach(function (r) { var h = linkOf(val(r.to), recordHref), row = bx.appendChild(el(h ? "a" : "div", "shell-person-row"));
          if (h) { row.setAttribute("href", h); if (/^https:/.test(h)) row.setAttribute("rel", "noopener noreferrer") }
          row.appendChild(avatarEl(String(val(r.name)), val(r.image), false, 32));
          var tx = row.appendChild(el("span", "shell-person-text")); plainText(tx, "b", "shell-person-name", String(val(r.name)));
          if (has(val(r.sub))) plainText(tx, "span", "shell-person-sub", String(val(r.sub))) });
        return e }
      var para = e.appendChild(el("p", "shell-aside-links-row"));
      its.forEach(function (r) { var miss = val(r.missing) === "on" || val(r.missing) === true || val(r.missing) === "true", h = miss ? null : queryOf(linkOf(val(r.to), recordHref), r.query);
        var a = para.appendChild(el(h ? "a" : "span", "shell-link-item" + (h ? "" : " shell-link-miss"))); a.textContent = String(val(r.name));
        if (h) { a.setAttribute("href", h); if (/^https:/.test(h)) a.setAttribute("rel", "noopener noreferrer") }
        if (has(val(r.sub))) a.setAttribute("title", String(val(r.sub))) });
      return e;
    }
    // a record's private note: Only you · nobody else sees this, the note, else Add a note…; a press opens
    // a box, Save writes a new record of Type write About this one (writeAbout), never a change to the old one
    function noteOf(p) {
      var L = LABELS_(), S = WORDS().SENTENCES || {}, note = has(val(p.note)) ? String(val(p.note)) : "", kind = String(val(p.write) || "");
      var e = el("section", "shell-note"), hd = e.appendChild(el("div", "shell-note-head"));
      plainText(hd, "span", "shell-note-label", L.note_only || MISSING); plainText(hd, "span", "shell-note-sub", S.note_sub || "");
      var can = !!(subject && brain && typeof brain.write === "function" && /^[A-Z][A-Za-z]{0,40}$/.test(kind));
      var open = e.appendChild(el(note ? "p" : "button", note ? "shell-note-text" : "shell-note-add")); open.textContent = note || S.note_add || MISSING;
      if (note) { var tip = (L.note_edit || "") + (has(val(p.at)) ? (L.note_edit ? " \u00b7 " : "") + (dateLabel(val(p.at)) || String(val(p.at))) : "");
        if (tip) open.setAttribute("title", tip); if (can) { open.setAttribute("role", "button"); open.tabIndex = 0 } }   // its name stays the note; Edit note its description (the tooltip)
      else { open.type = "button"; if (!can) open.disabled = true }
      var f = e.appendChild(el("div", "shell-note-form")); f.hidden = true;
      var ta = f.appendChild(el("textarea", "shell-note-input")); ta.maxLength = NOTE_MAX; ta.rows = 3; ta.setAttribute("aria-label", L.note_name || MISSING);
      var bs = f.appendChild(el("div", "shell-edit-row"));
      var cc = bs.appendChild(el("button", "shell-ref-move")); cc.type = "button"; cc.textContent = L.cancel || MISSING;
      var sv = bs.appendChild(el("button", "shell-ref-move shell-ref-move-main")); sv.type = "button"; sv.textContent = L.save || MISSING;
      var show = function () { if (!can) return; ta.value = note; f.hidden = false; open.hidden = true; if (ta.focus) ta.focus() };
      open.addEventListener("click", show);
      open.addEventListener("keydown", function (ev) { if (note && (ev.key === "Enter" || ev.key === " ")) { if (ev.preventDefault) ev.preventDefault(); show() } });
      cc.addEventListener("click", function () { ta.value = ""; f.hidden = true; open.hidden = false });
      sv.addEventListener("click", function () { var t = String(ta.value || "").trim(); if (!t || t === note) { if (ta.focus) ta.focus(); return }
        if (t.length > NOTE_MAX) { put(e, "span", "shell-ref-said", notMoved(null)); if (ta.focus) ta.focus(); return } sv.disabled = true;
        return writeAbout(kind, t).then(function () { note = t; open.textContent = t; f.hidden = true; open.hidden = false; sv.disabled = false;
            if (typeof brain.fresh === "function") brain.fresh(); var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location) wv.location.reload() },
          function (err) { sv.disabled = false; put(e, "span", "shell-ref-said", notMoved(err)) }) });
      return e;
    }
    // a record's page: the Shell's own address for it, else /?o=<id> (the id checked, never anything else put in an address)
    function recordHref(id) { return UUID.test(String(id || "")) ? hrefOf(brain, String(id)) || "/?o=" + String(id).toLowerCase() : null }
    // an address a page gives a row: a record's id, this site's own path or #anchor, or an https page; anything else none
    function pageHref(h) { h = has(h) ? String(h).trim() : ""; return UUID.test(h) ? recordHref(h) : /^https:\/\/[^\s\\]+$/.test(h) ? h : /^#[A-Za-z][\w-]{0,60}$/.test(h) ? h : hereOf(h) }
    // a page not written yet, named in a text ([[Title]]): red; with wl.create (a Type), a press makes it as the viewer, named
    // the title (linked to this record by wl.link, a link code, when given), and opens it
    function redLink(title, wl) {
      var S = WORDS().SENTENCES || {}, kind = wl && /^[A-Z][A-Za-z]{0,40}$/.test(String(wl.create || "")) ? String(wl.create) : null;
      if (!kind || !brain || typeof brain.write !== "function") { var r0 = el("span", "shell-wl-red"); r0.textContent = title; if (has(S.link_unwritten)) r0.setAttribute("title", S.link_unwritten); return r0 }
      var b = el("button", "shell-wl-red shell-wl-make"); b.type = "button"; b.textContent = title;
      if (has(S.link_make)) b.setAttribute("title", String(S.link_make).replace("{title}", title));
      b.addEventListener("click", function () {
        if (b.disabled) return; b.disabled = true;
        var ops = [{ op: "node", as: "w", body: { kind: kind, name: title.slice(0, 80) } }];
        // create_dir out: from the page's own record to the made one (LinksTo: an article to the one it names); else the made one to the page
        if (subject && /^[0-9]{3,4}$/.test(String(wl.link || "")) && Number(wl.link) >= 100) ops.push(wl.dir === "out" ? { op: "link", src: String(subject), dst: "w", kind: Number(wl.link) } : { op: "link", src: "w", dst: String(subject), kind: Number(wl.link) });
        Promise.resolve().then(function () { return brain.write(ops) }).then(function (j) {
          var id = j && j.results && j.results[0] && j.results[0].id, h = id ? recordHref(String(id)) : null, wv = b.ownerDocument && b.ownerDocument.defaultView;
          if (h && wv && wv.location) wv.location.href = h; else b.disabled = false;
        }, function () { b.disabled = false });
      });
      return b;
    }
    // a live value in a sentence, {{read:<id>/<field>}}: drawn as the value read now, its hover when and from which record. The
    // values of one draw are read together (liveBatch): one read of their records, never one a value
    var LV = /\{\{read:([0-9a-fA-F-]{36})\/([a-z_][a-z0-9_]{0,60}(?:\/[a-z0-9_]{1,60}){0,3})\}\}/, LIVEB = null;
    function liveSpan(id, field) { return liveValue(doc, brain, id, field, LIVEB && LIVEB.open ? LIVEB : (LIVEB = liveBatch(brain))) }
    // a box of facts beside the text, floated right where there is room: caption, picture, label and value rows, a foot. A value
    // is a text or a list (several people: a list of links), [[Title|id]] a link and [[Title]] a red link; of: a record's declared
    // fields with a value, read live, after the rows, the foot then saying when they were read
    function infobox(p) {
      var iRows = (rows(p.rows) || []).filter(function (r) { var v = val(r.value); return has(val(r.label)) && (hasValue(v) || (Array.isArray(v) && v.some(function (x) { return isObj(x) && has(x.name) }))) });
      var e = el("aside", "shell-infobox"), iwl = { create: val(p.create), link: val(p.create_link), dir: val(p.create_dir) };
      if (has(val(p.title))) put(e, "p", "shell-infobox-title", String(val(p.title)));
      var iimg = String(val(p.image) || "");
      if (IMG_OK.test(iimg)) { var im = e.appendChild(el("img", "shell-infobox-image")); im.setAttribute("src", iimg); im.setAttribute("alt", has(val(p.title)) ? String(val(p.title)) : ""); im.setAttribute("loading", "lazy") }
      var itb = null, row = function (label, v, href) {
        if (!itb) itb = e.insertBefore(el("table", "shell-infobox-rows"), foot).appendChild(el("tbody", ""));
        var tr = itb.appendChild(el("tr", "")); put(tr, "th", "shell-infobox-label", label).setAttribute("scope", "row");
        var td = tr.appendChild(el("td", "shell-infobox-value")), ih = pageHref(href);
        // a list: texts, or linked records {key, name} (a record with no page: red)
        if (Array.isArray(v)) { v = v.filter(function (x) { return has(x) || (isObj(x) && has(x.name)) });
          if (v.length > 1 || (v.length && isObj(v[0]))) { var ul = td.appendChild(el("ul", "shell-infobox-list")); v.forEach(function (x) { var li = ul.appendChild(el("li", ""));
            if (!isObj(x)) return inline(li, String(x), iwl);
            var xh = recordHref(x.key); if (!xh) return li.appendChild(redLink(String(x.name), iwl));
            var xa = li.appendChild(el("a", "shell-wl")); xa.textContent = String(x.name); xa.setAttribute("href", xh) }); return }
          v = v.length ? String(v[0]) : null }
        if (!ih && /\[\[|\{\{read:/.test(String(v))) return inline(td, String(v), iwl);
        var iv = fill(el(ih ? "a" : "span", ""), v); if (ih) { iv.setAttribute("href", ih); if (/^https:/.test(ih)) iv.setAttribute("rel", "noopener noreferrer") } td.appendChild(iv);
      };
      var foot = null;
      iRows.forEach(function (r) { var v = val(r.value);
        // a list a read gives as text (a projected list field): its items
        if (typeof v === "string" && /^\[.*\]$/.test(v.trim())) try { var a = JSON.parse(v); if (Array.isArray(a)) v = a } catch (x) {}
        row(String(val(r.label)), v, val(r.href)) });
      var ifoot = function () {
        if (!has(val(p.foot))) return; var ifh = pageHref(val(p.foot_href)), ift = e.appendChild(el("p", "shell-infobox-foot"));
        var ifa = ift.appendChild(el(ifh ? "a" : "span", "")); ifa.textContent = String(val(p.foot)); if (ifh) ifa.setAttribute("href", ifh) };
      ifoot(); foot = e.lastChild && e.lastChild.className === "shell-infobox-foot" ? e.lastChild : null;
      var of = String(val(p.of) || "").toLowerCase();
      if (UUID.test(of) && brain && typeof brain.byId === "function") {
        Promise.resolve().then(function () { return brain.byId(of) }).then(function (rec) {
          var b = rec && rec.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (x) { b = null }
          if (!b || typeof b !== "object" || !/^[A-Z][A-Za-z0-9]{0,60}$/.test(String(b.kind || ""))) return;
          return Promise.resolve(typeof brain.byKey === "function" ? brain.byKey("type:" + b.kind) : null).then(null, function () { return null }).then(function (t) {
            var tb = t && t.body; if (typeof tb === "string") try { tb = JSON.parse(tb) } catch (x) { tb = null }
            var fields = tb && tb.fields && typeof tb.fields === "object" ? tb.fields : {}, shown = iRows.map(function (r) { return String(val(r.label)).toLowerCase() });
            if (!has(val(p.title)) && has(b.name)) e.insertBefore(fill(el("p", "shell-infobox-title"), String(b.name)), e.firstChild);
            // a declared field with a short value, labelled by its own name; the name is the caption, and a long text belongs to the page
            Object.keys(fields).forEach(function (f) {
              var v = b[f], lab = f.charAt(0).toUpperCase() + f.slice(1).replace(/_/g, " ");
              if (f === "name" || f === "kind" || shown.indexOf(lab.toLowerCase()) >= 0) return;
              if (typeof v === "number") v = String(v);
              if (Array.isArray(v)) { v = v.filter(function (x) { return (typeof x === "string" && x.length <= 120) || typeof x === "number" }); if (!v.length) return }
              else if (!(typeof v === "string" && has(v) && v.length <= 120)) return;
              row(lab, v, Array.isArray(v) ? null : UUID.test(String(v)) || /^https:\/\//.test(String(v)) ? String(v) : null);
            });
            var S = WORDS().SENTENCES || {};
            if (has(S.infobox_live)) put(e, "p", "shell-infobox-foot shell-infobox-live", String(S.infobox_live).replace("{t}", WHEN.time(new Date(typeof brain.now === "function" ? brain.now() : Date.now()).toISOString()) || ""));
            e.className = "shell-infobox";
          });
        }, function () {});
      }
      if (!iRows.length && !has(val(p.title)) && !UUID.test(of)) e.className = "shell-empty";
      return e;
    }
    function inline(parent, s, wl) {
      var lm = LV.exec(String(s));
      if (lm) { inline(parent, String(s).slice(0, lm.index), wl); parent.appendChild(liveSpan(lm[1], lm[2])); return inline(parent, String(s).slice(lm.index + lm[0].length), wl) }
      mdInline(s).forEach(function (r) {
        if (r.t === "wl") {
          var h = r.id ? recordHref(r.id) : null;
          if (!h) return parent.appendChild(redLink(r.v, wl));
          var a = el("a", "shell-wl"); a.textContent = r.v; a.setAttribute("href", h); return parent.appendChild(a);
        }
        var x = el({ code: "code", a: "a", b: "strong", i: "em" }[r.t] || "span", "");
        x.textContent = r.v;
        if (r.t === "a") { x.setAttribute("href", r.href); x.setAttribute("rel", "noopener noreferrer") }
        parent.appendChild(x);
      });
      return parent;
    }
    function block(b, wl) {
      if (b.t === "h") return inline(el("h" + Math.min(b.n + 1, 6), ""), b.v, wl);   // the page's own title is h1
      if (b.t === "code") { var pre = el("pre", ""), cd = el("code", ""); cd.textContent = b.v; pre.appendChild(cd); return pre }
      if (b.t === "img") {   // its address set as an attribute (mdBlocks made it /v1/bytes/<uuid>), its alt as text: never markup
        var pic = el("img", "shell-md-img"); pic.setAttribute("src", b.src); pic.setAttribute("alt", b.alt); pic.setAttribute("loading", "lazy"); pic.setAttribute("decoding", "async");
        return pic;
      }
      if (b.t === "rule") return el("hr", "");
      if (b.t === "quote") return inline(el("blockquote", ""), b.v, wl);
      if (b.t === "ul" || b.t === "ol") {
        var l = el(b.t, "");
        if (b.t === "ol" && b.start !== 1) l.setAttribute("start", String(b.start));
        b.items.forEach(function (x) { l.appendChild(inline(el("li", ""), x, wl)) });
        return l;
      }
      if (b.t === "table") {
        var box = el("div", "shell-table"), t = el("table", ""), th = el("thead", ""), hr = el("tr", ""), tb = el("tbody", "");
        b.head.forEach(function (x) { hr.appendChild(inline(el("th", ""), x, wl)) }); th.appendChild(hr); t.appendChild(th);
        b.body.forEach(function (r) { var tr = el("tr", ""); r.forEach(function (x) { tr.appendChild(inline(el("td", ""), x, wl)) }); tb.appendChild(tr) });
        t.appendChild(tb); box.appendChild(t); return box;
      }
      return inline(el("p", ""), b.v, wl);
    }
    // a table: the page names the columns; the first is the row's own ref. Sorted by the first when column (newest first),
    // else by the first column; a header click sorts by that column, again reverses it.
    var AS = { due: true, money: true, text: 1, ref: 1, when: 1, number: 1, chip: 1, people: true };
    function cellRef(r, v, first) {   // a ref cell: the row itself (first column) or a {key, name} the read gave
      if (isObj(v)) return { key: v.key, name: v.name, kind: v.kind };
      return first ? { key: r.key, name: v, kind: r.kind } : { key: null, name: v };
    }
    function sortKey(r, col) {
      var v = r[col.key];
      if (col.as === "when") { var w = WHEN.parse(v); return w ? w.at.getTime() : null }
      if (col.as === "number") return typeof v === "number" ? v : has(v) && !isNaN(+v) ? +v : null;
      if (isObj(v)) v = v.name;
      if (Array.isArray(v)) v = v.length && isObj(v[0]) ? v[0].name : null;
      return has(v) ? String(v).toLowerCase() : null;
    }
    // a small thing said again each second while it is on the page
    function ticking(at0, f) {
      var seen = false; f();
      if (typeof setInterval !== "function" || typeof at0.isConnected !== "boolean") return;
      var iv = setInterval(function () { if (at0.isConnected) seen = true; else if (seen) return clearInterval(iv); f() }, 1000);
    }
    // a state bar (statebar): each state's words and look are a state kid of it, a plan's own states too;
    // the engine says which key, fills {t}, {asked} and {sub}, and alone says what a press does (VERB_WORDS, PLAN_ACTS)
    function barOf(name, kids, v) {
      var d = Array.isArray(kids) ? kids : [];
      var k = d.filter(function (x) { return isObj(x) && x.c === "state" && isObj(x.p) && val(x.p.key) === name })[0], t = {};
      if (k) Object.keys(k.p).forEach(function (x) { var y = val(k.p[x]); t[x] = Array.isArray(y) ? y : typeof y === "string" ? y.replace(/\{(t|sub|asked)\}/g, function (m, h) { return v && has(v[h]) ? v[h] : v && h in v ? "" : m }) : y });
      return t;
    }
    function stepsOf(e, t) {
      if (!Array.isArray(t.steps)) return;
      var pg = e.appendChild(el("div", "shell-callbar-steps")), at = +t.at;
      t.steps.forEach(function (w, i) { put(pg, "span", i < at ? "shell-step-done" : i === at ? "shell-step-cur" : "", isObj(w) ? val(w.word) : "") });
      if (has(t.hint)) put(e, "p", "shell-callbar-hint", t.hint);
    }
    // a planned record's card: is the bot coming, and where is it now. What it
    // says is read, not promised: its own switch, its calendar's switch, its link, and the bot's own record once there is one
    // (brain.planOf). Read again every PLAN_EVERY ms near its time; the last answer is drawn at once on a redraw
    function mayOf(id, then) { if (id && brain && typeof brain.byId === "function") Promise.resolve().then(function () { return brain.byId(id) }).then(function (r) { MAY[id] = !!r && r.can_change === true; then() }, function () {}) }   // a bar's presses show only to who may change its record; the core still judges each
    function planBar(p, kids) {
      var L = LABELS_(), W = WORDS().SENTENCES || {}, id = String(subject || ""), e = el("div", "shell-command-off"), sig = null, busy = false, pasted = PASTED[id] || { on: false, text: "" }, failed = FAILS[id] || null, table = null;
      e.hidden = true; e.shellBar = true; e.shellPlan = !(Date.now() > Date.parse(String(val(p.since) || "")) + 3 * 3600e3);   // the page's own state word gives way to it
      function fail(w) { failed = w || null; if (failed) FAILS[id] = failed; else delete FAILS[id] }
      function read(again) {
        var plan = { follow: val(p.follow), joins: (rows(p.joins) || []).map(function (r) { return { key: val(r.key), where: val(r.where) } }),
                     finds: (rows(p.finds) || []).map(function (r) { return { name: val(r.name), kind: val(r.kind), by: val(r.by), from: val(r.from) } }) };
        return Promise.resolve().then(function () { return brain.planOf(id, again, SENT[id], plan) }).then(function (o) {
          if (!o) return;
          o.at = has(val(p.since)) ? String(val(p.since)) : null; o.url = has(val(p.url)) ? String(val(p.url)) : null; o.planned = has(val(p.planned));   // its own props, as its page read them
          PLANS[id] = o; draw(o);
        }, function () {});
      }
      function set(v) {
        var sw = String(val(p.switch) || ""), put1 = {}; if (busy || !/^[a-z][a-z0-9_]{0,39}$/.test(sw)) return; busy = true; fail(null); draw(PLANS[id], true);
        put1[sw] = v;   // the field the package names as this bar's switch
        brain.write([{ op: "edit", id: id, rev: PLANS[id].rev, set: put1 }]).then(function () { busy = false; return read(true) }, function () { busy = false; fail(W.plan_not_saved); return read(true).then(function () { draw(PLANS[id], true) }) });
      }
      // one send, whatever is drawn again meanwhile: its promise is kept by the plan, and each drawing follows it. The bot's record is
      // linked About this plan (same_call's link), so the two are one on every page, also when the invite held no link
      function send(url) {
        if (busy || SENDING[id]) return;
        SENDING[id] = Promise.resolve().then(function () { return brain.ask("connection", { connection: String(val(p.connection)), call: String(val(p.start)), args: { meeting_url: url } }) })
          .then(function (a) {
            var left = 4, look = function () { return brain.arrived(a.id).then(function (nid) { return nid || --left <= 0 ? nid : look() }) };
            return typeof brain.arrived === "function" && a && a.id != null ? look() : null;
          }).then(function (nid) {
            delete PASTED[id]; if (!nid) return; SENT[id] = String(nid); SENT_AT[id] = Date.now();
            return brain.write([{ op: "link", src: String(nid), dst: id, kind: 103 }]).then(null, function () {});   // refused (linked already): SENT still says it here
          });
        var over1 = function () { delete SENDING[id] }; SENDING[id].then(over1, over1);
        followSend();
      }
      function followSend() {
        busy = true; fail(null); draw(PLANS[id], true);
        SENDING[id].then(function () { busy = false; pasted = { on: false, text: "" }; fail(null); failed = SENT[id] ? null : W.plan_sent_slow; sig = null; return read(true) },
          function (err) { busy = false; fail(W.plan_not_sent); draw(PLANS[id], true); connectOffer(e, err) });
      }
      function keyOf(r) {   // the first of the bar's keys whose field holds its value (and, with within, not longer ago than that since its from)
        var k = (rows(p.keys) || []).filter(function (x) { var v = r[String(x.field)], ago = Date.now() - Date.parse(String(r[String(x.from)] || ""));
          return has(v) && String(x.value).split("|").indexOf(String(v)) >= 0 && (!has(x.within) || ago < +x.within * 1000) })[0];
        return k ? String(k.key) : null;
      }
      function draw(o, force) {
        if (!o) return;
        var now = Date.now(), at = Date.parse(o.at || ""), soon = at - now <= 15 * 60e3, past = now > at + 3 * 60e3, over = now > at + 3 * 3600e3;
        var says = JSON.stringify([o, soon, past, over, busy, pasted.on, failed, !!table]); if (says === sig && !force) return; sig = says;
        while (e.firstChild) e.removeChild(e.firstChild);
        e.shellGoing = false;
        if (o.bot) { fail(null);   // sent: the bot's own record says the rest, with a way to its page, where the transcript is
          var q = {}, b = o.bot, k = keyOf(b), ph = k ? String(barOf(k, kids).phase || "") : ""; Object.keys(p).forEach(function (x) { q[x] = p[x] });
          (rows(p.fields) || []).forEach(function (f) { if (has(f.prop) && has(f.field)) q[String(f.prop)] = b[String(f.field)] });   // its props, read from it by name
          q.args = (rows(p.args) || []).map(function (a) { return has(a.field) ? { name: a.name, value: b[String(a.field)] } : a }); q.key = k;
          var bar = k ? liveBar(q, o.bot_id, kids) : null, h = hrefOf(brain, o.bot_id);
          e.className = "shell-plan"; e.hidden = false;
          if (bar && !bar.hidden) e.appendChild(bar); else bar = e.appendChild(el("div", "shell-callbar"));   // no state named: no words, its way to its page only
          if (h && ph !== "waiting") { var a = bar.appendChild(el("a", "shell-callbar-go")); a.setAttribute("href", h); a.textContent = ph === "in" ? L.open_call : L.open_record }
          return;
        }
        if (over || isNaN(at)) { e.className = "shell-command-off"; e.hidden = true; return }
        e.className = "shell-callbar shell-callbar-plan"; e.hidden = false; e.setAttribute("role", "group");
        var bz = busy || !!SENT[id] && Date.now() - SENT_AT[id] < LEAVE_WAIT;   // sent from here, and its record not read yet: still “Asking…”, never the send press again, for at most LEAVE_WAIT
        if (bz || (soon && !past && o.joins !== "off")) e.setAttribute("data-settling", "on"); else e.removeAttribute("data-settling");   // sending, or its bot is due: watch asks often
        var today = WHEN.dayKey(o.at) === WHEN.dayKey(new Date(now).toISOString()), v = { t: today ? WHEN.time(o.at) : WHEN.full(o.at) };
        var name = o.joins === "off" ? "off" : !o.url ? "no_link" : past ? "late" : o.joins === "yes" ? (today ? "will" : "will_day") : o.joins === "account_off" ? "account_off" : o.joins === "not_planned" ? "by_hand" : "unknown";
        var t = barOf(name, kids, v), flag = { soon: soon && !!o.url, linked: !!o.url && !past, planned: !!o.planned, open: !!o.planned && !past, pasting: pasted.on };
        var does = { send: function () { send(o.url) }, on: function () { set("on") }, off: function () { set("off") }, paste: function () { pasted = PASTED[id] = { on: true, text: "" }; draw(PLANS[id], true) } };
        var say = e.appendChild(el("span", "shell-callbar-say")); var o1 = put(say, "strong", "", t.one || ""); o1.setAttribute("role", "status");
        put(say, "span", "shell-callbar-more", failed || (bz ? t.busy_more || "" : withPlatforms(t.more, table, W.platforms_or)));
        (PLAN_ACTS[name] || []).forEach(function (x) {   // which presses a state has, and what each does, is the engine's: data gives their words
          if (MAY[id] !== true || (x[1] && !flag[x[1]]) || (x[2] && flag[x[2]])) return;
          var b = e.appendChild(el("button", "shell-callbar-go" + (t.main === "on" ? " shell-callbar-black" : ""))); b.type = "button"; b.textContent = t["act_" + x[0]] || ""; b.disabled = bz; b.addEventListener("click", does[x[0]]);
        });
        if (MAY[id] === true && pasted.on && name === "no_link") {
          var fm = e.appendChild(el("form", "shell-callbar-paste")); fm.setAttribute("novalidate", ""); var i = fm.appendChild(el("input", "")), go = fm.appendChild(el("button", "shell-callbar-go shell-callbar-black"));
          var hint = withPlatforms(t.paste, table, W.platforms_or); i.setAttribute("type", "url"); i.setAttribute("placeholder", hint); i.setAttribute("aria-label", hint); i.value = pasted.text; i.addEventListener("input", function () { pasted.text = i.value });
          go.type = "submit"; go.textContent = t.paste_go; go.disabled = busy;
          fm.addEventListener("submit", function (ev) { ev.preventDefault(); var typed = pasted.text.trim(); if (/^https:\/\/\S+$/.test(typed)) send(typed); else { fail(t.paste_bad); draw(PLANS[id], true) } });
        }
        stepsOf(e, t);
      }
      draw(PLANS[id]); read(false); mayOf(id, function () { draw(PLANS[id], true) });
      if (SENDING[id]) followSend();
      platformsOf(brain).then(function (t) { if (t) { table = t; if (PLANS[id] && !PLANS[id].url && !pasted.text) draw(PLANS[id]) } });
      if (typeof setInterval === "function" && typeof e.isConnected === "boolean") {
        var seen = false, born = Date.now(), iv = (PLAN_AT[id] = PLAN_AT[id] || born, setInterval(function () {   // PLAN_AT: when it was last read afresh, by any drawing of it: a waiting state redraws its page every few seconds, so a clock per drawing would never reach PLAN_EVERY
          if (e.isConnected) seen = true; else { if (seen || Date.now() - born > 60000) clearInterval(iv); return }
          var o = PLANS[id], at = Date.parse(o && o.at || ""), live = o && o.bot && /^(waiting|in)$/.test(String(barOf(keyOf(o.bot), kids).phase || ""));
          var near = live || (!!SENT[id] || at - Date.now() < 10 * 60e3 && Date.now() - at < 3600e3) && !(o && o.bot);
          if (Date.now() - PLAN_AT[id] < (near ? PLAN_EVERY : 60000) || (busy && !SENDING[id]) || pasted.on) return;   // a send under way: what it sent shows as soon as the brain links it, not only once the send answers
          PLAN_AT[id] = Date.now(); if (o && !near) draw(o); else read(true);
        }, 1000));
      }
      return e;
    }
    // the record's one bar under its title: where it is, and the one press on it. No colour and no
    // dot. A press says what is happening in its own place until the record says it has happened
    function liveBar(p, botId, kids) {   // botId: the bot's own record, when the page is its plan's (planBar); kids: its states
      if (!botId && "keys" in p && brain && typeof brain.planOf === "function") return planBar(p, kids);   // a planned record's: it follows the one sent for it
      var id = String(botId || subject || ""), t0 = Date.parse(String(val(p.since) || "")), a0 = Date.parse(String(val(p.asked) || ""));
      var key = String(val(p.key) || ""), ph = key && Array.isArray(kids) ? String(barOf(key, kids).phase || "") : "";   // handed its state: its kids say all
      var waits = ph === "waiting", live = ph === "in", left = !!ph && !waits && !live && has(barOf(key, kids).one);
      var e = el("div", "shell-callbar"); e.setAttribute("role", "group"); e.shellBar = true;
      if (waits) e.setAttribute("data-settling", "on");   // changing state: its page asks for it again within SETTLE_GAP (watch)
      if (!(waits || live || left)) { e.hidden = true; e.className = "shell-command-off"; return e }
      if (waits || live) ASKED[id] = null;   // LEAVING stays: a read older than the stop draws “leaving”, not the press again
      e.shellGoing = waits || live;
      var args = {}; (Array.isArray(p.args) ? p.args : []).forEach(function (a) { if (isObj(a) && has(a.name) && has(val(a.value))) args[String(a.name)] = val(a.value) });
      var door = function (k, a) { return Promise.resolve().then(function () { return brain.ask("connection", { connection: String(val(p.connection)), call: String(val(k)), args: a || args }) }) };
      var tag = e.appendChild(el("span", "shell-callbar-tag")), say = e.appendChild(el("span", "shell-callbar-say")), one = say.appendChild(el("span", "")), more = say.appendChild(el("span", "shell-callbar-more"));
      one.setAttribute("role", "status");
      var keep = e.appendChild(el("button", "shell-callbar-keep")); keep.type = "button"; keep.hidden = true;   // a press that asks first: keep beside it
      var go = e.appendChild(el("button", "shell-callbar-go")); go.type = "button"; e.shellAct = go;
      var sure = false, sureT = null, t = {}, verb = null;
      keep.addEventListener("click", function () { sure = false; if (sureT) clearTimeout(sureT); draw() });
      // put back in by the link it was planned with, which carries its passcode; with none, only one that needs none
      var url = val(p.url), start = has(url) ? { meeting_url: String(url) } : String(args.platform) === "google_meet" ? args : null;
      if (!brain || typeof brain.ask !== "function") go.disabled = true;
      var busy = false, refused = false, clock = function (x) { return isNaN(x) ? "" : durClock(Math.max(0, Math.round((Date.now() - x) / 1000))) };
      var set = function (n0, x) { x = x || ""; if (n0.textContent !== x) n0.textContent = x };
      var draw = function () {
        busy = !!ASKED[id]; var lv = LEAVING[id], gone = lv && (lv.bad || Date.now() - lv.at > LEAVE_WAIT), leaving = !gone && !!lv;
        var name = live || waits ? (gone ? "gone" : leaving ? "leaving" : sure ? "sure" : key) : key;
        t = barOf(name, kids, { t: clock(t0), asked: clock(a0), sub: has(val(p.sub)) ? "\u00b7 " + worded("platform", val(p.sub)) : "" });
        // its press: the verb its state names, in that verb's own words; none if either is unknown or the bar names no door for it
        var vb = VERB_WORDS[t.verb] ? t.verb : null, wd = vb ? VERB_WORDS[vb][t.word] : null, LW = Object.assign({}, WORDS().LABELS, WORDS().SENTENCES);
        if (vb === "stop" && !(waits && name === key) && !sure) vb = "ask";   // confirmed only by its own ask press, never by a key handed in
        if (name === "leaving") { vb = null; wd = VERB_BUSY.stop }
        if (((vb === "stop" || vb === "ask") && !has(val(p.stop))) || (vb === "start" && !has(val(p.start)))) wd = null;
        verb = vb; t.go = wd ? LW[wd] || "" : ""; if (busy && VERB_BUSY[vb]) t.go = LW[VERB_BUSY[vb]] || t.go;
        t.keep = LW.call_keep || ""; t.keep_shown = sure ? "on" : ""; t.off = name === "leaving" ? "on" : "busy"; t.busy_go = "";
        if (busy && has(t.busy_go)) t.go = t.busy_go;
        if (busy && t.busy_quiet === "on") t.more = "";
        if (refused && has(t.refused_more)) t.more = t.refused_more;
        set(tag, t.tag); tag.hidden = !has(t.tag) || (t.tag_when === "live" && !live);
        one.setAttribute("role", t.role === "timer" ? "timer" : "status");   // a clock is not read out each second
        set(one, t.one); set(more, t.more);
        set(go, t.go); go.disabled = t.off === "on" || (t.off === "busy" && busy);
        set(keep, t.keep); keep.hidden = MAY[id] !== true || t.keep_shown !== "on";
        go.hidden = MAY[id] !== true || !has(t.go) || (verb === "start" && !start) || (waits && typeof brain.keptOn === "function" && brain.keptOn());   // a waiting state drawn from the kept answer: no press until the live one is in (redrawn each second)
        go.className = "shell-callbar-go" + (has(t.look) ? " shell-callbar-" + t.look : "");
      };
      go.addEventListener("click", function () {
        if (go.disabled || go.hidden) return;
        if (verb === "ask") {   // destructive: it asks first, and forgets the question after a while
          sure = true; draw(); if (sureT) clearTimeout(sureT); sureT = setTimeout(function () { sure = false; draw() }, 8000); return;
        }
        if (verb === "stop") {   // take it out
          sure = false; if (sureT) clearTimeout(sureT);
          LEAVING[id] = { at: Date.now() }; draw();
          door(p.stop).then(null, function () { LEAVING[id] = { at: Date.now(), bad: true }; draw() });
          return;
        }
        if (verb !== "start") return;
        refused = false;   // put it back: its page opens as soon as the brain has it
        ASKED[id] = door(p.start, start).then(function (a) { return typeof brain.arrived === "function" && a && a.id != null ? brain.arrived(a.id) : null });
        (function (pr) { var clear = function () { setTimeout(function () { if (ASKED[id] === pr) ASKED[id] = null }, 4000) }; pr.then(clear, clear) })(ASKED[id]);   // nobody here to follow it: forgotten
        draw(); follow(ASKED[id]);
      });
      // the press's answer, followed by whichever drawing of this bar is on the page when it comes: one press, one bot
      function follow(pr) {
        pr.then(function (nid) {
          if (!e.isConnected) return;
          ASKED[id] = null;
          var h = nid ? hrefOf(brain, nid) : null;
          if (h) { var go2 = e.appendChild(el("a", "")); go2.hidden = true; go2.setAttribute("href", h); go2.click() }
          else { busy = false; draw(); if (typeof brain.onSent === "function") try { brain.onSent() } catch (e1) {} }
        }, function (err) { if (!e.isConnected) return; ASKED[id] = null; busy = false; refused = true; draw(); if (connectOffer(e, err)) set(more, (WORDS().SENTENCES || {}).connect_first) });
      }
      if (ASKED[id]) follow(ASKED[id]);
      ticking(e, draw); mayOf(id, draw);
      if (waits) stepsOf(e, barOf(key, kids));   // the steps, and what to press in it
      // one not yet ended (joining, live or stopping): its page reads it again every RECHECK ms until it ends, so the bar follows it
      // even when no change reaches the page's feed
      if ((waits || live) && !botId && typeof setInterval === "function" && typeof e.isConnected === "boolean" && typeof e.dispatchEvent === "function") {
        var rseen = false, rn = 0, riv = setInterval(function () {
          if (e.isConnected) rseen = true; else { if (rseen) clearInterval(riv); return }
          if (e.closest && e.closest("[hidden]")) return;
          // at most RECHECK_MOST times: one stuck in one state is not read again for as long as its page is open
          if (++rn > RECHECK_MOST) return clearInterval(riv);
          try { e.dispatchEvent(new (doc.defaultView || window).CustomEvent("shell-recheck", { bubbles: true, detail: { id: id } })) } catch (x) {}
        }, RECHECK);
      }
      return e;
    }
    // a list's own press (Start a meeting): a dialog with the link's box and the planned calls about to
    // start. Joining opens the call's own page as soon as the brain has it. The dialog hangs on the app, so the list may be drawn again under it
    function startPress(p, tp) {
      var L = LABELS_(), W = WORDS().SENTENCES || {}, b = el("button", "shell-start-press"); b.type = "button"; b.textContent = String(val(p.label));
      b.insertBefore(glyphEl(["M10 4.5v11", "M4.5 10h11"]), b.firstChild);   // a plus, then its words
      if (!brain || typeof brain.ask !== "function") b.disabled = true;
      var ks = rows(tp.columns) || [];
      b.addEventListener("click", function () {
        // the planned calls now, not when the list was drawn; none further ahead than a plan is matched to its call (host.js planFor)
        var soon = (rows(tp.rows) || []).filter(function (r) { var t = Date.parse(String(r.shell_from || "")); return r.shell_next === "on" && has(r.shell_url) && t - Date.now() <= 15 * 60e3 && Date.now() - t <= 3600e3 })
        .sort(function (x, y) { return Date.parse(x.shell_from) - Date.parse(y.shell_from) });
        var home = doc.querySelector(".shell-app") || doc.body, old = doc.querySelector(".shell-start-dialog"); if (old) old.remove();
        var d = home.appendChild(el("dialog", "shell-start-dialog")); d.setAttribute("aria-label", String(val(p.label)));
        var hd = d.appendChild(el("div", "shell-start-top")); put(hd, "h2", "shell-start-title", val(p.label));
        var x = hd.appendChild(el("button", "shell-start-btn")); x.type = "button"; x.textContent = L.close;
        var f = d.appendChild(el("form", "shell-start-form")), box = f.appendChild(el("input", "shell-start-box")); box.type = "text"; box.autocomplete = "off"; box.setAttribute("aria-label", String(val(p.placeholder) || "")); box.placeholder = String(val(p.placeholder) || "");
        var ft = f.appendChild(el("div", "shell-start-foot")), say = ft.appendChild(el("span", "shell-start-say")), go = ft.appendChild(el("button", "shell-start-go")); say.setAttribute("role", "status"); go.type = "submit"; go.textContent = L.join;
        var press = [go], busy = false;
        var table = null;   // the services, once read (platformsOf); none: no hint names one and no link is recognised
        var look = function () {
          var u = box.value.trim(), k = platformWord(platformOf(table, u));
          say.textContent = !u ? withPlatforms(W.start_hint, table, W.platforms_or) : k || (/^https?:\/\/./i.test(u) ? "" : W.start_not_link); go.disabled = busy || !u || say.textContent === W.start_not_link;
        };
        platformsOf(brain).then(function (t) { table = t; if (d.isConnected !== false) look() });
        var join = function (u, bt) {
          if (busy) return;
          busy = true; var was = bt.textContent; press.forEach(function (z) { z.disabled = true }); bt.textContent = W.start_joining; say.textContent = "";
          var a = {}; a[String(val(p.ask))] = u;
          var open = function (id) {
            var h = id ? hrefOf(brain, id) : null, at = d.isConnected && d.open !== false;
            d.remove();
            if (h && at) { var l = home.appendChild(el("a", "")); l.hidden = true; l.setAttribute("href", h); l.click(); l.remove() }   // closed meanwhile: they went on to something else
            else if (typeof brain.onSent === "function") try { brain.onSent() } catch (e1) {}
          };
          Promise.resolve().then(function () { return brain.ask("connection", { connection: String(val(p.connection)), call: String(val(p.call)), args: a }) })
            .then(function (j) { return typeof brain.arrived === "function" && j && j.id != null ? brain.arrived(j.id) : null })
            .then(open, function (err) { busy = false; bt.textContent = was; press.forEach(function (z) { z.disabled = false }); look(); say.textContent = err && err.connect ? (WORDS().SENTENCES || {}).connect_first : L.refused + (err && err.message ? ": " + String(err.message).slice(0, 200) : ""); connectOffer(ft, err) });
        };
        box.addEventListener("input", look);
        f.addEventListener("submit", function (ev) { ev.preventDefault(); if (!go.disabled) join(box.value.trim(), go) });
        if (soon.length) {
          var ls = d.appendChild(el("div", "shell-start-soon")); put(ls, "h3", "shell-start-or", L.or_);
          soon.slice(0, 4).forEach(function (r) {
            var li = ls.appendChild(el("div", "shell-start-pick")), w = li.appendChild(el("span", "shell-start-what")), min = Math.round((Date.parse(r.shell_from) - Date.now()) / 60000);
            var nm0 = r[ks.length ? ks[0].key : "name"]; put(w, "span", "shell-start-name", isObj(nm0) ? nm0.name : nm0);
            put(w, "span", "shell-start-when", [min <= 0 ? L.now + ", " + WHEN.time(r.shell_from) : min === 1 ? W.start_in_one : W.start_in.replace("{n}", String(min)), r.shell_sub].filter(has).join(" \u00b7 "));
            var jb = li.appendChild(el("button", "shell-start-btn")); jb.type = "button"; jb.textContent = min <= 5 ? L.join : L.join_now; press.push(jb);
            jb.addEventListener("click", function () { join(String(r.shell_url), jb) });
          });
        }
        var shut = function () { d.remove(); if (b.isConnected) b.focus() };
        x.addEventListener("click", shut); d.addEventListener("cancel", shut);
        d.addEventListener("click", function (ev) { if (ev.target === d) shut() });   // its backdrop
        look(); if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", ""); box.focus();
      });
      return b;
    }
    function table(p) {
      if (has(p.press) && typeof p.opens === "string") {   // a drawer's opener only: one button, the first row
        var pb = el("button", "shell-command-go shell-opener"), first = (rows(p.rows) || [])[0];
        pb.type = "button"; fill(pb, val(p.press));
        if (!first) { pb.hidden = true; pb.disabled = true }   // nothing to open yet (a call still ahead has no transcript): no press at all
        else pb.addEventListener("click", function () { openDrawer(p.opens, first) });
        return pb;
      }
      var listOf = p.peek === "on" && brain && isObj(brain.table) ? brain.table : null;
      if (listOf) listOf.rows = listOf.searching = null;   // the list drawn before this one
      // a column without as is plain text (never dropped)
      var cols = (rows(p.columns) || []).map(function (c) { return isObj(c) && !has(c.as) ? Object.assign({}, c, { as: "text" }) : c }).filter(function (c) { return AS[c.as] }), rs = rows(p.rows), opens = typeof p.opens === "string" ? p.opens : null;
      // a column no row has a value for says nothing: it is not drawn (the first, the row's own link, always is). In a table the brain
      // sorts, and over 8 rows or more, one with a value in under one row in ten is left out too; never the people, or the one it is sorted by
      var sorted0 = typeof p.sort === "string" && p.sort ? p.sort.replace(/^-/, "") : null;
      if (rs) cols = cols.filter(function (c, i) {
        if (i === 0 || c.as === "people" || c.key === sorted0) return true;
        var n = rs.filter(function (r) { var v = r[c.key]; return typeof v === "number" || (isObj(v) ? has(v.name) : Array.isArray(v) ? v.length > 0 : hasValue(v)) }).length;
        return sorted0 ? rs.length < 8 || n * 10 >= rs.length : n > 0 && (rs.length < 8 || n * 10 >= rs.length);
      });
      // tabs: Open / Closed above the table, each a link; the one shown is marked (host.js: a Type's stages, then all)
      var tabs = (rows(p.tabs) || []).filter(function (x) { return has(x.label) && typeof x.href === "string" });
      var listCard = p.peek === "on";   // a list page (host.js listPage): one card of tabs and rows
      function withTabs(box) {
        if (!tabs.length && !(listCard && has(p.add_view))) return box;
        var bar = el("nav", "shell-tabs");
        tabs.forEach(function (x) {
          var h = hereOf(x.href), a = bar.appendChild(el(h ? "a" : "span", "shell-tab" + (x.on === "on" ? " shell-tab-on" : "")));
          if (h) a.setAttribute("href", h);
          if (x.on === "on") a.setAttribute("aria-current", "page");
          a.textContent = String(x.label);
          if (has(x.count) && String(x.count) !== "0") put(a, "span", "shell-count shell-tc", x.count);   // Upcoming 11
        });
        if (listCard && has(p.add_view)) {   // New view, at the row's right: the list's view ref for the viewer's agent
          bar.appendChild(el("span", "shell-tabs-gap"));
          var nv = bar.appendChild(refPress(doc, LABELS_().ref_view, String(p.add_view), "view", "shell-pri shell-sm shell-newview"));
          nv.insertBefore(glyphEl(["M10 4.5v11", "M4.5 10h11"]), nv.firstChild);
        }
        box.insertBefore(bar, box.firstChild);
        // Keep the active tab clear of the sticky action without moving the page.
        if (typeof requestAnimationFrame === "function") requestAnimationFrame(function () {
          var current = bar.querySelector(".shell-tab-on");
          if (!current || bar.scrollWidth <= bar.clientWidth) return;
          var rect = bar.getBoundingClientRect(), selected = current.getBoundingClientRect();
          var limit = nv ? nv.getBoundingClientRect().left - 12 : rect.right;
          if (selected.right > limit || selected.left < rect.left)
            bar.scrollLeft += (selected.left + selected.right - rect.left - limit) / 2;
        });
        return box;
      }
      // the view (an Entry's, host.js): the rows going on now drawn apart above, green; then the filters; then the rest
      var lives = p.live === "on" && rs ? rs.filter(function (r) { return r.shell_live === "on" }) : [];
      if (lives.length) rs = rs.filter(function (r) { return r.shell_live !== "on" });
      // planned rows still ahead: a group of their own, soonest first, each with its switch; further ones not at all
      var nexts = p.next === "on" && rs ? rs.filter(function (r) { return r.shell_next === "on" }) : [];
      if (p.next === "on" && rs) rs = rs.filter(function (r) { return r.shell_next !== "on" && r.shell_later !== "on" });
      nexts.sort(function (a, b) { return Date.parse(a.shell_from) - Date.parse(b.shell_from) });
      var fks = typeof p.filters === "string" ? p.filters.split(",").filter(has) : [];   // a column's field, or one the rows hold beside (host.js)
      var narrows = !!(rs && (fks.length || p.period === "on" || p.attention === "on" || (p.peek === "on" && brain && typeof brain.findRows === "function")));
      // the calls going on now: a card each above the list, apart from its filters, with its state and running time
      function liveCards() {
        var box0 = el("div", "shell-live-list");
        lives.forEach(function (r) {
          var card = box0.appendChild(el("section", "shell-live-card" + (r.shell_now === "on" ? " shell-live-now" : ""))), h = hrefOf(brain, r.key);
          var mid = card.appendChild(el("div", "shell-live-mid")), nm = mid.appendChild(el(h ? "a" : "span", "shell-live-name"));
          if (h) nm.setAttribute("href", h);
          fill(nm, labelOf(r, cols.length ? cols[0].key : "name"));
          var line = mid.appendChild(el("span", "shell-live-sub")), s0 = Date.parse(String(r.shell_since || ""));
          put(line, "span", "", r.shell_now === "on" ? LABELS_().live : r.shell_state);
          if (r.shell_now === "on" && !isNaN(s0)) { var ck0 = line.appendChild(el("span", "shell-live-clock")); ticking(ck0, function () { ck0.textContent = durClock(Math.max(0, Math.round((Date.now() - s0) / 1000))) }) }
          if (has(r.shell_sub)) line.appendChild(fill(el("span", ""), r.shell_sub));
          if (h) { var op = card.appendChild(el("a", "shell-live-open")); op.setAttribute("href", h); op.textContent = LABELS_().open_live }
        });
        return box0;
      }
      function withView(inner) {
        var fb = narrows ? filterBar() : null;
        if (listOf && brain.graphTables) {
          explorer = function (items) {
            brain.graphTables.set(t, items);
            if (t.isConnected) t.dispatchEvent(new CustomEvent("shell-graph-rows", { bubbles: true }));
          };
          explorer(graphRows);
        }
        if (fb && listCard && !(fb.childNodes || fb.kids || []).length) fb = null;   // nothing but the search it no longer holds: no bar
        if (!fb && !lives.length) return withTabs(inner);
        var wrap = el("div", "shell-table-view");
        if (!lives.length) {
          if (fb && !listCard) wrap.appendChild(fb);
          var bx = wrap.appendChild(withTabs(inner));
          if (fb && listCard) { var nav0 = bx.firstChild && /shell-tabs/.test(bx.firstChild.className || "") ? bx.firstChild : null; if (typeof bx.insertBefore === "function") bx.insertBefore(fb, nav0 ? nav0.nextSibling : bx.firstChild); else bx.appendChild(fb) }   // the card's tabs first, its pickers under them
          return wrap;
        }
        wrap.className += " shell-table-apart";   // the live calls a card of their own above the list's
        wrap.appendChild(liveCards());
        var card0 = wrap.appendChild(el("div", "shell-table-card"));
        if (fb) card0.appendChild(fb);
        card0.appendChild(withTabs(inner));
        return wrap;
      }
      var vkey = cols.map(function (c) { return c.key }).join(",") + "|" + p.filters, st = filtersIn(doc, TFILTER[vkey] || (TFILTER[vkey] = { q: "", by: {}, period: "", attn: false }));
      var found = {}, extra = {}, seeking = null, findTurn = 0;   // found: what the brain answered for the words typed, beside the rows read so far
      function seek() {
        if (seeking) { clearTimeout(seeking); seeking = null }
        var mine = ++findTurn, q = st.q; st.wait = false;
        if (q.length < 2 || p.peek !== "on" || !brain || typeof brain.findRows !== "function") return;
        st.wait = true;
        seeking = setTimeout(function () {
          brain.findRows(q).then(function (more) {
            if (mine !== findTurn) return; st.wait = false; addRows(more, true); more.forEach(function (r) { found[r.key] = q }); redraw();
          }, function () { if (mine === findTurn) { st.wait = false; redraw() } });
        }, 250);
      }
      function addRows(more, sought) {   // sought: rows only a search brought: shown while it lasts, until the list reads them in their place
        var have = {}; rs.concat(nexts, lives).forEach(function (r) { have[r.key] = true });
        more.forEach(function (r) {
          if (!sought && extra[r.key]) { delete extra[r.key]; var at = rs.findIndex(function (x) { return x.key === r.key }); if (at >= 0) { rs.splice(at, 1); have[r.key] = false } }
          if (have[r.key]) return; if (sought) extra[r.key] = true; have[r.key] = true; if (p.next === "on" && (r.shell_next === "on" || r.shell_later === "on")) nexts.push(r); else rs.push(r) });
        nexts.sort(function (a, b) { return Date.parse(a.shell_from) - Date.parse(b.shell_from) });
      }
      // a cell's own words: one, or each of the linked records a cell names; one not read yet, or Can't check, is no value to pick
      var saysIn = function (r, k) { var v = r[k]; return (Array.isArray(v) ? v : [v]).map(function (x) { return isObj(x) ? x.name : x }).filter(has).map(String) };
      var labelOf = function (r, k) { return isObj(r[k]) || Array.isArray(r[k]) ? saysIn(r, k).join(", ") : r[k] };
      var picksIn = function (r, k) { return saysIn(r, k).filter(function (v) { return v !== "\u2026" && v !== LABELS_().cant_check }) };
      function passes(r) {
        if (extra[r.key] && !st.q) return false;
        if (st.q && found[r.key] !== st.q) { var hay = r.shell_sub ? String(r.shell_sub).toLowerCase() + " " : ""; hay += cols.map(function (c) { return saysIn(r, c.key).join(" ") }).join(" ").toLowerCase(); if (!st.q.split(/\s+/).every(function (w) { return hay.indexOf(w) >= 0 })) return false }
        for (var k in st.by) if (st.by[k] && picksIn(r, k).indexOf(st.by[k]) < 0) return false;
        if (st.attn && !r.shell_tone) return false;
        if (st.period) { var at = Date.parse(r.shell_at), days = { today: 1, week: 7, month: 30 }[st.period];
          if (!isFinite(at)) return false;
          if (st.period === "today") { var d0 = new Date(); d0.setHours(0, 0, 0, 0); if (at < d0.getTime() || at >= d0.getTime() + 864e5) return false }
          else if (Math.abs(Date.now() - at) > days * 864e5) return false }
        return true;
      }
      function filterBar() {
        var bar = el("div", "shell-filters"), L = LABELS_();
        // the list card has no search box: finding is the sidebar's search
        var q = listCard ? el("label", "shell-filter-q") : bar.appendChild(el("label", "shell-filter-q")), qi = el("input", ""); q.appendChild(glyphEl(["M9 4.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 0 0 0-9z", "M12.5 12.5l3.5 3.5"]));
        q.appendChild(qi); qi.setAttribute("type", "search"); qi.setAttribute("placeholder", L.search); qi.setAttribute("aria-label", L.search); qi.value = st.q;
        qi.addEventListener("input", function () { var had = st.q; st.q = String(qi.value || "").trim().toLowerCase(); seek(); redraw(); if (had && !st.q && listOf && listOf.again) listOf.again() });
        // the time first, then each field
        if (p.period === "on") bar.appendChild(pick(L.any_time, [["", L.any_time], ["today", L.today], ["week", L.last_7], ["month", L.last_30]], st.period, function (v) { st.period = v; filtersOut(doc, st); redraw() }));
        var anys = {}; String(p.anys || "").split(";").forEach(function (x) { var j = x.indexOf("="); if (j > 0) anys[x.slice(0, j)] = x.slice(j + 1) });
        fks.forEach(function (k, i) {
          var vals = []; rs.forEach(function (r) { picksIn(r, k).forEach(function (v) { if (vals.indexOf(v) < 0) vals.push(v) }) }); vals.sort();
          if (vals.length < 2 && !st.by[k]) return;   // a filter with one value narrows nothing
          var col = cols.filter(function (c) { return c.key === k })[0], cl = col ? col.label : k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " ");
          var any0 = has(anys[k]) ? anys[k] : (L.any ? L.any + " " : "") + String(cl).toLowerCase();   // a pick each: Any platform, then its values
          bar.appendChild(pick(cl, [["", any0]].concat(vals.map(function (v) { return [v, v] })), st.by[k] || "", function (v) { st.by[k] = v; filtersOut(doc, st); redraw() }));
        });
        var bad = rs.filter(function (r) { return r.shell_tone }).length;
        if (p.attention === "on" && (bad || st.attn)) {   // the rows with a red or amber badge, alone
          var at0 = bar.appendChild(el("button", "shell-filter-toggle" + (st.attn ? " shell-filter-set" : ""))); at0.type = "button";
          at0.setAttribute("aria-pressed", st.attn ? "true" : "false"); at0.textContent = L.attention + " \u00b7 " + bad;
          attnBtn = at0;   // its count follows the rows: more read in (Loading more) recount it
          at0.addEventListener("click", function () { st.attn = !st.attn; at0.className = "shell-filter-toggle" + (st.attn ? " shell-filter-set" : ""); at0.setAttribute("aria-pressed", st.attn ? "true" : "false"); filtersOut(doc, st); redraw() });
        }
        return bar;
      }
      function pick(name, opts, on, then) {
        var s0 = el("select", "shell-filter-pick" + (on ? " shell-filter-set" : "")); s0.setAttribute("aria-label", name);
        opts.forEach(function (o) { var op = s0.appendChild(el("option", "")); op.setAttribute("value", o[0]); op.textContent = o[1]; if (o[0] === on) op.setAttribute("selected", "") });
        s0.value = on; s0.addEventListener("change", function () { s0.className = "shell-filter-pick" + (s0.value ? " shell-filter-set" : ""); then(s0.value) });
        return s0;
      }
      var redrawn = null, attnBtn = null, graphRows = [], explorer;
      function redraw() { if (redrawn) redrawn() }
      function recount() { if (attnBtn) attnBtn.textContent = LABELS_().attention + " \u00b7 " + rs.concat(nexts).filter(function (r) { return r.shell_tone }).length }
      if (!lives.length && !nexts.length && (!rs || !rs.length || !cols.length)) { var eb = emptyOr("div", "shell-table-box", rs, p), etr = Array.isArray(rs) && cols.length && eb.className !== "shell-empty-quiet" ? eb.insertBefore(el("table", "shell-grid"), eb.firstChild).appendChild(el("thead", "")).appendChild(el("tr", "")) : null;
        if (etr) cols.forEach(function (c) { put(etr, "th", c.as === "number" ? "shell-num" : "", String(c.label || "")) });   // an empty list keeps its headings: what it will show
        return withTabs(eb) }
      if (lives.length && !nexts.length && (!rs || !rs.length || !cols.length)) { var lw = el("div", "shell-table-view shell-table-apart"); lw.appendChild(liveCards()); return lw }
      var box = el("div", "shell-table-box"), t = box.appendChild(el("table", "shell-grid" + (p.group === "on" || p.group === "due" ? " shell-grid-grouped" : "") + (p.peek === "on" ? " shell-grid-peek" : ""))), head = t.appendChild(el("thead", "")),
          hr = head.appendChild(el("tr", "")), body = t.appendChild(el("tbody", ""));
      // wider than its card: the box scrolls (and its headings no longer stay in sight: a box that scrolls holds them)
      var w9 = box.ownerDocument && box.ownerDocument.defaultView;
      if (w9 && typeof w9.ResizeObserver === "function" && box.classList && typeof box.classList.toggle === "function") {
        var fit = new w9.ResizeObserver(function () { box.classList.toggle("shell-table-over", t.offsetWidth > box.clientWidth + 1) });
        fit.observe(box); fit.observe(t);
      }
      var whenAt = cols.findIndex(function (c) { return c.as === "when" }), by = whenAt >= 0 ? whenAt : 0, down = whenAt >= 0;
      // sort: the rows come already in the brain's order (a list longer than one read); each header is a link (its href) to the
      // list sorted by that column, and the arrow marks the column it is sorted by
      var srv = typeof p.sort === "string" && p.sort.length > 0;
      if (srv) { down = p.sort.charAt(0) === "-"; var sk = down ? p.sort.slice(1) : p.sort; by = cols.findIndex(function (c) { return c.key === sk }) }
      var heads = cols.map(function (c, i) {
        var th = hr.appendChild(el("th", c.as === "number" ? "shell-num" : "")), h = srv ? hereOf(c.href) : null,
            _as = th.setAttribute("data-as", c.as || ""),
            b = th.appendChild(el(srv ? "a" : "button", "shell-sort"));
        if (srv) { if (h) b.setAttribute("href", h) } else b.setAttribute("type", "button");
        var lab = b.appendChild(el("span", "")); lab.textContent = c.label; var ar = b.appendChild(el("span", "shell-sort-arrow"));
        if (typeof c.note === "string" && c.note) th.setAttribute("title", c.note);   // why the column says what it says (a linked column not read)
        if (!srv) b.addEventListener("click", function () { if (by === i) down = !down; else { by = i; down = c.as === "when" || c.as === "number" } fillBody() });
        return { th: th, ar: ar };
      });
      function graphItem(r) {
        return { id: String(r.key), kind: r.kind, title: labelOf(r, cols[0].key) || r.kind,
                 date: r.shell_from || r.shell_day || (whenAt >= 0 && r[cols[whenAt].key]) };
      }
      // Only presentation changes. Filters and sorting still see the complete rows.
      var hiddenCols = new Set(), layoutChanged = false;
      if (listOf && brain.tableLayouts) brain.tableLayouts.set(t, {
        columns: cols.slice(1).filter(function (c) { return c.key && c.key !== cols[0].key }).map(function (c) {
          return { key: c.key, label: c.label }
        }),
        apply: function (layout) {
          t.classList.toggle("shell-grid-compact", layout.density === "compact");
          var next = new Set(layout.hidden);
          if (next.size === hiddenCols.size && layout.hidden.every(function (key) { return hiddenCols.has(key) })) return;
          hiddenCols = next;
          layoutChanged = hiddenCols.size > 0;
          heads.forEach(function (h, i) { h.th.hidden = i > 0 && hiddenCols.has(cols[i].key) });
          fillBody();   // Also restore hidden cells and the phone summary on cancel.
        }
      });
      var schedule = listCard && nexts.length && !p.group && LABELS_().up_next ? el("div", "shell-schedule") : null;
      if (schedule) box.insertBefore(schedule, t);
      function showSchedule(ahead) {
        schedule.textContent = "";
        var days = [], first, now = Date.now();
        ahead.forEach(function (item) {
          if (item.group) days.push({ heading: item, count: 0 });
          else if (item.r && days.length) {
            days[days.length - 1].count++;
            if (!first && Date.parse(item.r.shell_from) >= now) first = item.r;
          }
        });
        schedule.hidden = !first;
        if (!first) return;
        var url = hrefOf(brain, first.key);
        var lead = schedule.appendChild(el(url ? "a" : "div", "shell-schedule-next"));
        if (url) lead.setAttribute("href", url);
        put(lead, "span", "shell-schedule-when", LABELS_().up_next + " · " + WHEN.day(first.shell_from) + " · " + WHEN.time(first.shell_from));
        fill(lead.appendChild(el("strong", "")), labelOf(first, cols[0].key));
        if (has(first.shell_sub)) fill(lead.appendChild(el("small", "")), first.shell_sub);
        if (days.length < 2) return;
        var nav = schedule.appendChild(el("div", "shell-schedule-days"));
        var peak = Math.max.apply(null, days.map(function (d) { return d.count }));
        days.forEach(function (day) {
          var jump = nav.appendChild(el("button", "shell-schedule-day"));
          jump.type = "button";
          jump.setAttribute("aria-label", day.heading.group + " · " + day.count);
          put(jump, "span", "", String(day.count));
          var bar = jump.appendChild(el("i", ""));
          bar.style.height = Math.round(30 * day.count / peak) + "px";
          put(jump, "span", "", day.heading.group.split(" · ")[0]);
          jump.addEventListener("click", function () {
            var target = day.heading.target;
            if (target) { target.tabIndex = -1; target.focus({preventScroll:true}); target.scrollIntoView({block:"center"}) }
          });
        });
      }
      function fillBody() {
        var col = cols[by];
        var order = srv ? rs.map(function (r) { return { r: r } }) : rs.map(function (r, i) { return { r: r, k: sortKey(r, col), i: i } }).sort(function (a, b) {
          if (a.k === null || b.k === null) return a.k === b.k ? a.i - b.i : a.k === null ? 1 : -1;   // missing last, either way
          return (a.k < b.k ? -1 : a.k > b.k ? 1 : a.i - b.i) * (down ? -1 : 1);
        });
        heads.forEach(function (h, i) {
          h.ar.textContent = i === by ? (down ? ARROWS_().down : ARROWS_().up) : "";
          h.th.setAttribute("aria-sort", i === by ? (down ? "descending" : "ascending") : "none");
        });
        while (body.childNodes.length) body.removeChild(body.childNodes[0]);
        order = order.filter(function (x) { return passes(x.r) });
        recount();
        // Needs attention: the rows grouped by what their badge says, red before amber and
        // the most first, each group at most ATTN_CAP rows until its “Show all”; the day groups give way while it is on
        if (st.attn && p.group !== "due") {
          var ag = {}, agl = [], tr0 = { bad: 0, warn: 1 };
          order.forEach(function (x) { var w = String(labelOf(x.r, x.r.shell_tone_on) || LABELS_().attention); if (!ag[w]) { ag[w] = []; agl.push(w) } ag[w].push(x) });
          agl.sort(function (a, b) { return (tr0[ag[a][0].r.shell_tone] || 0) - (tr0[ag[b][0].r.shell_tone] || 0) || ag[b].length - ag[a].length });
          var all0 = st.attnAll || (st.attnAll = {});
          order = []; agl.forEach(function (w) {
            var xs = ag[w]; order.push({ group: w + " \u00b7 " + xs.length });
            (all0[w] ? xs : xs.slice(0, ATTN_CAP)).forEach(function (x) { order.push(x) });
            if (!all0[w] && xs.length > ATTN_CAP) order.push({ moreOf: w, n: xs.length });
          });
        }
        if (p.group === "due") {   // owed by when: Late, Today, Tomorrow, Later, soonest first; a row's shell_group after them
          var dcol = cols.filter(function (c) { return c.as === "due" })[0], dnow = Date.now(), dkey = function (t) { return WHEN.dayKey(new Date(t).toISOString()) }, dtk = function (d) { var y = new Date(dnow); y.setUTCDate(y.getUTCDate() + d); return y.toISOString().slice(0, 10) };
          var dgrp = function (r) { if (has(r.shell_group)) return String(r.shell_group); var t = dcol ? Date.parse(String(r[dcol.key] || "")) : NaN; if (!isFinite(t)) return LABELS_().later;
            return t < dnow ? LABELS_().late : dkey(t) === dtk(0) ? LABELS_().today : dkey(t) === dtk(1) ? LABELS_().tomorrow : LABELS_().later };
          var dorder = [LABELS_().late, LABELS_().today, LABELS_().tomorrow, LABELS_().later], dt = function (r) { var t = dcol ? Date.parse(String(r[dcol.key] || "")) : NaN; return isFinite(t) ? t : Infinity };
          order.forEach(function (x, i) { x.g = dgrp(x.r); x.gi = dorder.indexOf(x.g); x.i0 = i });
          var gfirst = {}; order.forEach(function (x) { if (x.gi < 0 && !(x.g in gfirst)) gfirst[x.g] = x.i0 });
          order.sort(function (a, b) { var ga = a.gi >= 0 ? a.gi : 4 + gfirst[a.g] / 1e6, gb = b.gi >= 0 ? b.gi : 4 + gfirst[b.g] / 1e6; return ga - gb || (a.gi >= 0 ? dt(a.r) - dt(b.r) : a.i0 - b.i0) });
          var dg0 = null; order = order.reduce(function (o, x) { if (x.g !== dg0) { o.push({ group: x.g }); dg0 = x.g } o.push(x); return o }, []);
        }
        // grouped by day: Today, Yesterday, then each month, as the rows come (newest first); else one Past
        if (p.group === "on" && !st.attn) { var g0 = null; order = order.reduce(function (o, x) { var g = dayGroup(x.r.shell_day); if (g !== g0) { o.push({ group: g || LABELS_().past }); g0 = g } if ((g === LABELS_().today || g === LABELS_().yesterday) && x.r.shell_day) x.day = WHEN.dayKey(x.r.shell_day); o.push(x); return o }, []) }
        // the planned calls under their day, soonest first (Tomorrow · Thu 10 Dec, Fri 11 Dec), then Past
        var tk = function (d) { var x = new Date(); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10) }, k0 = null, ahead = [];
        nexts.filter(function (r) { return passes(r) && (r.shell_next === "on" || found[r.key]) }).forEach(function (r) {
          var k = WHEN.dayKey(r.shell_from), dy = WHEN.day(r.shell_from);
          if (k !== k0) { ahead.push({ group: k === tk(0) ? LABELS_().today + " \u00b7 " + dy : k === tk(1) ? LABELS_().tomorrow + " \u00b7 " + dy : dy || LABELS_().upcoming }); k0 = k }
          ahead.push({ r: r, next: true, day: dy ? k : null });   // under its own day's heading, its time alone
        });
        if (schedule) showSchedule(ahead);
        if (ahead.length && order.length && p.group !== "on") ahead.push({ group: LABELS_().past });
        order = ahead.concat(order);   // the rows going on now are cards above (liveCards)
        if (listOf && brain.graphTables) {
          graphRows = order.filter(function (x) { return x.r && x.r.key }).map(function (x) { return graphItem(x.r) });
          if (explorer) explorer(graphRows);
        }
        if (!order.length) { var none = body.appendChild(el("tr", "shell-grid-none")), nd = none.appendChild(el("td", "")); nd.setAttribute("colspan", String(cols.length)); nd.textContent = st.wait ? LABELS_().searching : LABELS_().no_match }
        var headsDone = false;
        order.forEach(function (x) {
          if (x.group) {
            if ((p.group === "on" || p.group === "due") && !headsDone) {   // the columns' names once, above the first group; the table's own head is hidden then
              headsDone = true;
              var hh = body.appendChild(el("tr", "shell-grid-heads")); hh.setAttribute("aria-hidden", "true");
              cols.forEach(function (c, i) {
                var cell = hh.appendChild(el("td", c.as === "number" ? "shell-num" : ""));
                cell.textContent = c.label; cell.hidden = i > 0 && hiddenCols.has(c.key);
              });
            }
            var gtr = body.appendChild(el("tr", "shell-grid-group")), gtd = gtr.appendChild(el("td", "")); gtd.setAttribute("colspan", String(cols.length)); gtd.textContent = x.group;
            if (schedule) x.target = gtr;
            return }
          if (x.moreOf != null) {   // the rest of an attention group, a press away
            var mtr = body.appendChild(el("tr", "shell-grid-group shell-grid-more")), mtd = mtr.appendChild(el("td", "")), mb = mtd.appendChild(el("button", "shell-grid-more-b"));
            mtd.setAttribute("colspan", String(cols.length)); mb.type = "button"; mb.textContent = LABELS_().show_all + " " + x.n;
            mb.addEventListener("click", function () { (st.attnAll || (st.attnAll = {}))[x.moreOf] = true; redraw() });
            return }
          var r = x.r, tr = body.appendChild(el("tr", (opens || p.peek === "on" ? "shell-opens" : "") + (x.live ? " shell-grid-live" + (r.shell_now === "on" ? " shell-grid-now" : "") : "")));
          if (p.peek === "on") { tr.setAttribute("data-record", String(r.key)); tr.setAttribute("tabindex", "0") }   // the host opens it beside the list
          if (opens) {   // the row's press opens the page's drawer with this row; its link still goes to the record
            tr.setAttribute("tabindex", "0");
            var go = function (e) { if (e && e.target && e.target.closest && e.target.closest("a")) return; openDrawer(opens, r) };
            tr.addEventListener("click", go);
            tr.addEventListener("keydown", function (e) { var k = String(e && e.key).toLowerCase(); if (k === "enter" || k === " ") { e.preventDefault(); go(e) } });
          }
          cols.forEach(function (c, i) {
            var td = tr.appendChild(el("td", c.as === "number" ? "shell-num" : i === 0 ? "shell-grid-ref" : ""));
            td.setAttribute("data-label", c.label); td.setAttribute("data-key", c.key); td.setAttribute("data-as", c.as);
            td.hidden = i > 0 && hiddenCols.has(c.key);
            if (c.as === "when") td.setAttribute("data-when", "");
            var v = r[c.key];
            if ((c.as === "when" || c.as === "text" && typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v)) && x.day && WHEN.dayKey(v) === x.day && WHEN.time(v)) v = WHEN.time(v);   // a time field read as text too; under its own day's heading a value of that day says its time alone; another day keeps its date
            if (i > 0 && Array.isArray(v) && v.every(isObj)) {   // a list of records: the first two, linked, then “and n more”
              td.className = (td.className + " shell-cell-names").trim();
              v.slice(0, 2).forEach(function (o, j) {
                if (j) td.appendChild(doc.createTextNode(", "));
                var h2 = hrefOf(brain, o.key), a2 = td.appendChild(el(h2 ? "a" : "span", "shell-cell-link")); if (h2) a2.setAttribute("href", h2); a2.textContent = String(o.name);
              });
              if (v.length > 2) td.appendChild(fill(el("span", "shell-cell-more"), " " + String((WORDS().SENTENCES || {}).and_more || "+{n}").replace("{n}", String(v.length - 2))));
            } else if (i === 0 || c.as === "ref") {
              var rf = cellRef(r, v, i === 0), h = hrefOf(brain, rf.key), a = el(h ? "a" : "span", "shell-cell-ref");
              if (h) a.setAttribute("href", h);
              // the Type's colour dot; a table with live rows marks only the call going on now, green
              if (i === 0 && has(r.shell_av) && has(rf.name)) a.appendChild(avatarEl(rf.name, r.shell_img, r.shell_av === "square", listCard ? 32 : 24));   // its photo or logo, else initials
              else if (has(rf.name) && p.live !== "on") a.appendChild(el("span", "shell-dot" + typeClass(rf.kind)));
              else if (has(rf.name) && x.live && r.shell_now === "on") a.appendChild(el("span", "shell-dot shell-dot-live"));
              if (!has(rf.name) && typeof c.blank === "string" && c.blank) a.appendChild(el("span", "shell-cell-said")).textContent = c.blank.slice(0, 60);   // a column's own word for no value (a call with no title: Untitled call)
              else a.appendChild(fill(el("span", ""), rf.name));
              td.appendChild(a);
              if (i === 0 && has(r.shell_sub)) td.appendChild(fill(el("span", "shell-cell-sub"), r.shell_sub));   // its platform and code, small, under it
            } else if (c.as === "people") {   // who was in it: asked of the connection as the viewer who looks, once per call, drawn as avatars
              peopleCell(brain, td, r);
            } else if (x.next && c.key === "status" && has(r.shell_switch) && c.as === "chip") {   // a planned row's switch, whatever the column draws
              td.setAttribute("data-switch", ""); drawSwitch(td, r);
            } else if (r.shell_tone && r.shell_tone_on === c.key && has(v)) {   // a toned value: a red or amber badge
              var bx = td.appendChild(el("div", "shell-badge-box"));
              put(bx, "span", "shell-badge shell-badge-" + r.shell_tone, v);
              retryPress(brain, bx, r);
            } else if (c.as === "chip" && typeof v === "string" && v.indexOf(", ") > 0) {   // a list read as "a, b": one chip each
              v.split(", ").filter(has).forEach(function (x) { linkNamed(brain, put(td, "span", "shell-chip shell-chip-many" + tint(x), x), c.refs, x) });
            } else if (c.as === "chip" && has(v)) { var cw = null, ct = null; String(c.words || "").split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0 && x.slice(0, i) === String(v)) cw = x.slice(i + 1) });
              String(c.tones || "").split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0 && x.slice(0, i) === String(v) && /^(good|wait|going|off|bad)$/.test(x.slice(i + 1))) ct = x.slice(i + 1) });
              if (r.shell_blank === c.key) put(td, "span", "shell-cell-blank", v);   // nothing asked yet: quiet words, not a coloured chip
              else linkNamed(brain, put(td, "span", "shell-chip" + (ct ? " shell-tone shell-tone-" + ct : tint(v)), cw || v), c.refs, v) }   // a column's words: draft=Draft; its tones: done=good|working=wait, a status's dot (a chart colour) and plain words, never a filled chip
            else if (c.as === "number" && typeof v === "number") td.textContent = String(v);
            else if (c.as === "money" && has(v) && isFinite(Number(v))) td.textContent = "$" + Math.round(Number(v)).toLocaleString("en-US");   // $1,200
            else if (c.as === "due" && isFinite(Date.parse(String(v || "")))) { if (r.shell_settled === "on") td.appendChild(el("span", "shell-cell-text shell-cell-said")).textContent = WHEN.day(new Date(Date.parse(String(v))).toISOString()); else dueCell(td, Date.parse(String(v))) }   // a settled row: its date, plain
            else if (x.next && c.key === "status" && has(r.shell_switch)) drawSwitch(td, r);
            else if (x.live && c.key === "length" && isFinite(Date.parse(r.shell_since))) {   // a live row's length runs
              var lsp = td.appendChild(el("span", "shell-cell-text shell-grid-clock")), since0 = Date.parse(r.shell_since);
              var tk0 = function () { lsp.textContent = durClock(Math.max(0, (Date.now() - since0) / 1000)) }; tk0();
              if (typeof setInterval === "function" && typeof lsp.isConnected === "boolean") { var iv0 = setInterval(function () { if (!lsp.isConnected) clearInterval(iv0); else tk0() }, 1000) }
            }
            else {   // a text cell: clamped to two lines on tablets (shell.css), the whole value in its title
              var tx = isObj(v) ? v.name : v, sp;
              if (typeof tx === "string" && PROSE_MARKS.test(tx)) {   // an agent's text with links, ids, comments or marks: read as prose, connected (linked)
                sp = td.appendChild(el("span", "shell-cell-text shell-cell-prose" + (r.shell_quiet === c.key ? " shell-quiet" : ""))); linked(sp, tx);
                sp.setAttribute("title", sp.textContent);
              } else sp = td.appendChild(fill(el("span", "shell-cell-text" + (r.shell_quiet === c.key ? " shell-quiet" : "") + (String(r.shell_said || "").indexOf("|" + c.key + "|") >= 0 ? " shell-cell-said" : "")), tx));   // a call gone quiet, or a linked column's said word (Never met): grey
              if (listCard && typeof tx === "string" && WHEN.parse(tx)) sp.textContent = WHEN.day(tx);   // in a list card a time as a text column reads as its day (“11 Dec”), the whole in its title
              if (has(tx) && typeof tx !== "object" && !/shell-cell-prose/.test(sp.className)) { sp.setAttribute("title", String(tx)); linkNamed(brain, sp, c.refs, tx, listCard) }
              if (typeof tx === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(tx)) td.setAttribute("data-when", "");   // a time sent as text is a time: one line
            }
          });
          // a phone joins a row's values with dots (shell.css): the first shown, non-empty one carries none
          var vals = Array.prototype.slice.call(tr.children || tr.childNodes || []).filter(function (td) {
            var as = td.getAttribute("data-as"), t = String(td.textContent || "").trim();
            return !td.hidden && !/shell-grid-ref/.test(td.className) && as !== "chip" && as !== "people" && t !== "" && t !== MARK();
          });
          Array.prototype.slice.call(tr.children || tr.childNodes || []).forEach(function (td) { var as = td.getAttribute("data-as"), t = String(td.textContent || "").trim();
            if (!/shell-grid-ref/.test(td.className) && vals.indexOf(td) < 0 && !((as === "chip" || as === "people") && t !== "" && t !== MARK())) td.className = (td.className + " shell-grid-blank").trim() });   // a chip or a face is shown, only never dotted
          if (vals[0]) vals[0].className = (vals[0].className + " shell-grid-first").trim();
          // a phone's row (shell.css, the list row): its title, then one line of its values joined by “·” (the platform first, a
          // number with its label, a missing value left out), then its switch or chips on the right. Never a dot that starts a line.
          var ref0 = tr.children && tr.children[0], waits = [], metaOf = function () { var meta = [];
          if (has(r.shell_sub)) meta.push(String(r.shell_sub));
          vals.forEach(function (td) {
            var as = td.getAttribute("data-as"), t = String(td.textContent || "").trim();
            if (td.querySelector && td.querySelector(".shell-switch")) return;   // a control stays a control
            var ids = td.querySelectorAll ? Array.prototype.filter.call(td.querySelectorAll("[data-named]"), function (x) { return !x.getAttribute("data-known") }) : [];
            if (ids.length) { ids.forEach(function (x) { waits.push(x.getAttribute("data-named")) }); return }   // a record's name still being read: said once it is known
            if (t === "") return;
            var key = td.getAttribute("data-key"), bdg = td.querySelector && td.querySelector(".shell-badge");
            if (bdg) t = String(bdg.textContent || "").trim();   // a badge's word alone, never run into its press
            meta.push(key === "length" ? lengthWords(t) : (as === "number" || /^[+\u2212-]?\d[\d.,\s]*%?$/.test(t)) && td.getAttribute("data-label") ? td.getAttribute("data-label") + " " + t : t);   // a bare number says what it counts
          }); return meta }, meta = metaOf();
          cols.forEach(function (c, i) {   // a chip whose value is the usual one (column usual: “Completed|Done”) is not said on a phone
            var td = tr.children && tr.children[i];
            if (td && has(c.usual) && String(val(c.usual)).split("|").indexOf(String(isObj(r[c.key]) ? r[c.key].name : r[c.key])) >= 0) td.className = (td.className + " shell-grid-usual").trim();
          });
          if (ref0 && (meta.length || waits.length)) {
            var mtd = tr.appendChild(el("td", "shell-row-meta")); fill(mtd, meta.join(" \u00b7 "));   // its own cell: hidden on wider screens
            waits.forEach(function (id) { if (NAMES_READ[id]) NAMES_READ[id].then(function () { mtd.textContent = metaOf().join(" \u00b7 ") }) });
          }
          if (listCard && cols.length > 1 && tr.children && tr.children[cols.length - 1]) tr.children[cols.length - 1].className = (tr.children[cols.length - 1].className + " shell-grid-last").trim();   // the last column, muted
          if (listCard && p.rowref === "on" && has(r.key) && has(LABELS_().copy_ref)) {   // Copy ref, on hover at the row's right: <ref_at>/<its id>/view
            var rc = tr.appendChild(el("td", "shell-row-ref")), rb = rc.appendChild(refPress(doc, LABELS_().copy_ref, String(r.key), "view", "shell-row-copy", "ref_copied_to"));
            rb.insertBefore(glyphEl(["M8.5 11.5l3-3", "M9.5 6.5l1.2-1.2a2.5 2.5 0 0 1 3.5 3.5L13 10", "M7 10l-1.2 1.2a2.5 2.5 0 0 0 3.5 3.5L10.5 13.5"]), rb.firstChild);
          }
        });
      }
      fillBody();
      var out = withView(box);
      if (listCard) out.className = (out.className + " shell-list-card").trim();   // the one card: tabs, rows
      redrawn = function () { fillBody() };   // a filter changed: the rows again
      if (listOf) {   // a list: the next page's rows join these, so a filter keeps them (host.js more)
        listOf.searching = function () { return !!st.q };
        listOf.rows = function (more) { addRows(more); var on = layoutChanged || st.q || st.period || st.attn || Object.keys(st.by).some(function (k) { return st.by[k] }); if (on) fillBody();
          else if (explorer && more.length) {
            graphRows = graphRows.concat(more.filter(function (r) { return r.key }).map(graphItem));
            explorer(graphRows);
          }
          return !!on };
        if (st.q) seek();   // the words typed before this redraw
      }
      return out;
    }
    // a planned row's switch: the bot joins its call, or not; pressed, the row's field is written, and put back when refused
    function drawSwitch(td, r) {   // a planned row's status is its switch: the bot joins, or not
      var sw = td.appendChild(el("button", "shell-switch" + (r.shell_on === "on" ? " shell-switch-on" : "")));
      sw.type = "button"; sw.setAttribute("role", "switch"); sw.setAttribute("aria-checked", r.shell_on === "on" ? "true" : "false");
      sw.setAttribute("aria-label", LABELS_().bot_joins); sw.setAttribute("title", LABELS_().bot_joins);
      sw.appendChild(el("span", "shell-switch-knob"));
      var swLab = td.appendChild(el("span", "shell-switch-word")); swLab.textContent = LABELS_().bot_joins;
      (function (r, sw) {
        sw.addEventListener("click", function (e) {
          if (e && e.stopPropagation) e.stopPropagation();
          if (!brain || typeof brain.write !== "function" || sw.disabled) return;
          var to = r.shell_on === "on" ? "off" : "on", was = r.shell_on, set = {}; set[r.shell_switch] = to;
          var paint = function (v) { r.shell_on = v; sw.className = "shell-switch" + (v === "on" ? " shell-switch-on" : ""); sw.setAttribute("aria-checked", v === "on" ? "true" : "false") };
          paint(to); sw.disabled = true;
          Promise.resolve().then(function () { return brain.write([{ op: "edit", id: r.key, rev: r.shell_rev, set: set }]) }).then(function (res) {
            var x0 = res && res.results && res.results[0]; if (x0 && x0.rev != null) r.shell_rev = x0.rev; sw.disabled = false;
          }, function () { paint(was); sw.disabled = false });   // refused: back as it was
        });
      })(r, sw);
    }
    // a due cell's time, then a call's length on a phone's row: “42 min”, “1 h 5 min”, from the clock the cell says (42:18, 1:05:00); else as it is
    function dueCell(td, at) {   // by 18:00 (today or tomorrow), by 15 Dec (later); once past, 2 hours late: against the clock, each minute
      var sp = td.appendChild(el("span", "shell-cell-text shell-due")), S = WORDS().SENTENCES || {}, f = function (t, o) { return String(t || "").replace(/\{(\w+)\}/g, function (_, k) { return o[k] }) };
      var iso = new Date(at).toISOString(), draw = function () { var now = Date.now(), late = now > at;
        if (!late) { var soon = WHEN.dayKey(iso) <= WHEN.dayKey(new Date(now + 864e5).toISOString()); sp.textContent = f(S.due_by || "by {t}", { t: soon ? WHEN.time(iso) : WHEN.day(iso) }) }
        else { var m = Math.floor((now - at) / 6e4), h = Math.floor(m / 60), d = Math.floor(h / 24);
          sp.textContent = d >= 2 ? f(S.due_late_days, { n: d }) : h >= 2 ? f(S.due_late_hours, { n: h }) : h === 1 ? S.due_late_hour : f(S.due_late_min, { n: Math.max(1, m) }) }
        sp.className = "shell-cell-text shell-due" + (late ? " shell-due-late" : "") };
      draw(); if (typeof setInterval === "function" && typeof sp.isConnected === "boolean") { var iv = setInterval(function () { if (sp.isConnected === false) clearInterval(iv); else draw() }, 60000) }
    }
    function lengthWords(t) {
      var m = /^(?:(\d+):)?(\d{1,2}):(\d\d)$/.exec(String(t).trim()); if (!m) return t;
      var mins = Math.round(((+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3])) / 60), h = Math.floor(mins / 60), mi = mins % 60;
      var W0 = WORDS().SENTENCES || {}; if (!W0.len_h || !W0.len_m || !W0.len_hh || mins < 1) return t;   // under half a minute: the clock as it is
      return !h ? fill0(W0.len_m, { m: mi }) : mi ? fill0(W0.len_h, { h: h, m: mi }) : fill0(W0.len_hh, { h: h });
    }
    function fill0(s, o) { return String(s).replace(/\{(\w+)\}/g, function (_, k) { return o[k] }) }
    // a row's group by its day, in the words' calendar (UTC, as when.js): Today, Yesterday, a month, its year when not this one
    function dayGroup(at) {
      var d = new Date(Date.parse(at)); if (!isFinite(d.getTime())) return null;
      var now = new Date(), day = function (x) { return Date.UTC(x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate()) }, n = (day(now) - day(d)) / 864e5;
      if (n === 0) return LABELS_().today;
      if (n === 1) return LABELS_().yesterday;
      var o = { timeZone: "UTC", month: "long" }; if (d.getUTCFullYear() !== now.getUTCFullYear()) o.year = "numeric";
      try { return d.toLocaleDateString((LABELS_().dates || {}).locale || "en-GB", o) } catch (e) { return d.toISOString().slice(0, 7) }
    }
    function dateLabel(at) {
      var d = new Date(Date.parse(at)); if (!isFinite(d.getTime())) return at;
      var o = { timeZone: "UTC", day: "numeric", month: "short" }; if (d.getUTCFullYear() !== new Date().getUTCFullYear()) o.year = "numeric";
      try { return d.toLocaleDateString((LABELS_().dates || {}).locale || "en-GB", o) } catch (e) { return d.toISOString().slice(0, 10) }
    }
    function durClock(sec) { var x = Math.floor(sec), hh = Math.floor(x / 3600), m = Math.floor(x / 60) % 60, s2 = x % 60;
      return (hh ? hh + ":" + (m < 10 ? "0" : "") + m : String(m)) + ":" + (s2 < 10 ? "0" : "") + s2 }
    function glyphEl(paths) { var g = svg("svg", "shell-glyph"); g.setAttribute("viewBox", "0 0 20 20"); g.setAttribute("aria-hidden", "true");
      paths.forEach(function (d) { g.appendChild(svg("path")).setAttribute("d", d) }); return g }
    function svg(tag, cls) { var e = doc.createElementNS(SVG, tag); if (cls) e.setAttribute("class", cls); return e }
    // ── the drawer: opened by a row's press, drawn over the page, its kids for that row ─────────────────────────────────────
    function rowIn(id, row, key) {   // the row's sub (the drawer's own) is one of the drawer's key values: its streams, or its unfolds
      var q = drawers[id] && drawers[id].p || {}, w = cur.row; if (!row || !has(val(q[key]))) return false;
      cur.row = row; var sv = val(q.sub); cur.row = w; return has(sv) && String(val(q[key])).split("|").indexOf(String(sv)) >= 0;
    }
    function openDrawer(id, row) {
      var old = OPEN && OPEN.get(comp), other0 = DOC_OPEN && DOC_OPEN.get(doc);
      if (old && old.close) old.close();
      var other = DOC_OPEN && DOC_OPEN.get(doc);
      if (other && other !== old && other.close) other.close();
      var st = { id: id, row: row, data: {}, panel: null, render: null, close: null, anchors: [], born: Date.now() }, turn = {};
      st.turn = turn;
      // the same call's drawer, drawn by another drawing of its page or read again as the call went live or ended: what the viewer
      // chose (folded or open) stays, and so does the page it is tied to
      [old, other0].forEach(function (o) { if (o && o.id === id && o.row && row && String(o.row.key) === String(row.key)) { st.picked = st.picked || o.picked; (o.anchors || []).forEach(function (a) { anchorTo(st, a) }) } });
      anchorTo(st, anchors[id]);
      orphanWatch(doc);
      if (OPEN) OPEN.set(comp, st);
      if (DOC_OPEN) DOC_OPEN.set(doc, st);
      var reads = comp.reads || {}, picks = Object.keys(reads).filter(function (n) { return reads[n].pick === id });
      picks.forEach(function (n) { st.data[n] = WAIT });   // a skeleton until each answers, never a missing mark too early
      st.render = renderDrawer; renderDrawer(st);
      // its page left (the host's shell-leave: another list, a record, Settings): the drawer goes with it, its feeds stopped
      if (doc.addEventListener) {
        var leave = function () { doc.removeEventListener("shell-leave", leave); if (st.close && OPEN && OPEN.get(comp) === st) st.close() };
        doc.addEventListener("shell-leave", leave);
      }
      picks.forEach(function (n) {
        readOne(reads[n], brain, subject, row).then(function (v) {
          if (st.turn !== turn || (OPEN && OPEN.get(comp) !== st)) return;   // closed, or another row opened since
          st.data[n] = v; st.render(st);
          var stop = liveFeed(reads[n], brain, subject, row, v, function (items) {
            if (st.turn !== turn) return; st.data[n] = items; st.render(st);
          }, rowIn(id, row, "streams"));
          if (stop) (st.stops || (st.stops = [])).push(stop);
        });
      });
      return st;
    }
    function renderDrawer(st) {
      var n = drawers[st.id];
      if (!n) { if (st.close) st.close(); return }
      var host = doc.body || pageEl; if (!host) return;
      var win = doc.defaultView || (typeof window !== "undefined" ? window : null), rootEl = doc.documentElement || null;
      if (!st.panel || !st.panel.parentNode) {
        // docked, never modal: the page stays usable beside or above it (no scrim)
        var panel = host.appendChild(el("aside", "shell-dock shell-drawer"));
        panel.setAttribute("role", "complementary");
        var grip = panel.appendChild(el("div", "shell-dock-grip"));
        grip.setAttribute("role", "separator"); grip.setAttribute("tabindex", "0"); grip.setAttribute("aria-label", LABELS_().resize);
        var bar = panel.appendChild(el("div", "shell-dock-bar")), head = bar.appendChild(el("div", "shell-drawer-head"));
        var peek = bar.appendChild(el("div", "shell-dock-peek"));   // folded, what is going on (st.peek, below)
        var tools = bar.appendChild(el("div", "shell-dock-tools"));
        // the bar's tools are icons with their word as tooltip and name: Copy, Collapse/Expand, Close
        var GLYPH = { copy: ["M7.5 7.5h8v8h-8z", "M4.5 12.5v-8h8"], done: ["M4.5 10.5l3.5 3.5 7.5-8"], fold: ["M5.5 8l4.5 4.5 4.5-4.5"],
                      open: ["M5.5 12l4.5-4.5 4.5 4.5"], close: ["M5.5 5.5l9 9", "M14.5 5.5l-9 9"] };
        var tool = function (cls, g, word) {
          var b = tools.appendChild(el("button", "shell-dock-tool " + cls)); b.type = "button";
          b.shellGlyph = function (name, w) {
            while (b.firstChild) b.removeChild(b.firstChild);
            var s = svg("svg"); s.setAttribute("viewBox", "0 0 20 20"); s.setAttribute("aria-hidden", "true");
            GLYPH[name].forEach(function (d) { s.appendChild(svg("path")).setAttribute("d", d) });
            b.appendChild(s); b.setAttribute("aria-label", w); b.setAttribute("title", w);
          };
          b.shellGlyph(g, word); return b;
        };
        var copy = tool("shell-dock-copy", "copy", LABELS_().copy);
        var fold = tool("shell-dock-fold", "fold", LABELS_().fold);
        // no Close: the transcript drawer only folds and unfolds.
        // Folded, its one row still says what is going on: a live call's newest line, a finished one's player
        var body = panel.appendChild(el("div", "shell-drawer-body"));
        st.peek = function () {
          var shut = dockStore("collapsed") === "1", q = function (n, sel) { return n && n.querySelector ? n.querySelector(sel) : null };
          var pl = q(body, ".shell-player") || q(peek, ".shell-player");
          Array.prototype.slice.call(peek.childNodes).forEach(function (c) { if (c !== pl) peek.removeChild(c) });
          if (pl && shut) { if (pl.parentNode !== peek) peek.appendChild(pl); return }
          if (pl && !shut) { if (pl.parentNode === peek) { var tr = q(body, ".shell-transcript"); if (tr) tr.insertBefore(pl, tr.firstChild); else peek.removeChild(pl) } return }
          if (!shut || !body.querySelectorAll) return;
          var ls = body.querySelectorAll(".shell-line"), last = ls.length ? ls[ls.length - 1] : null;
          if (!last) return;
          var turn = last.closest ? last.closest(".shell-turn") : null, who = q(turn, ".shell-who");
          if (who && who.textContent) put(peek, "span", "shell-peek-who", who.textContent);
          var tm = q(turn, ".shell-time"); if (tm && tm.textContent) put(peek, "span", "shell-peek-at", tm.textContent);
          put(peek, "span", "shell-peek-line" + (/shell-line-draft/.test(last.className) ? " shell-line-draft" : ""), last.textContent);
        };
        var jump = panel.appendChild(el("button", "shell-pill shell-dock-latest")); jump.type = "button"; jump.textContent = LABELS_().latest; jump.hidden = true;
        // Esc folds it; the page's own leaving closes it (st.close)
        var esc = function (e) { if (e && e.key === "Escape" && panel.parentNode && (dockStore("collapsed") !== "1" || st.live && !st.picked)) { e.preventDefault(); st.picked = true; dockStore("collapsed", "1"); st.layout() } };
        var onResize = function () { if (st.layout) st.layout() };
        st.close = function (byPerson) {
          st.turn = null; (st.stops || []).forEach(function (f) { try { f() } catch (e) {} }); st.stops = [];
          if (panel.parentNode) panel.parentNode.removeChild(panel);
          if (rootEl && rootEl.style) { rootEl.style.removeProperty("--shell-dock-r"); rootEl.style.removeProperty("--shell-dock-b") }
          if (doc.removeEventListener) { doc.removeEventListener("keydown", esc, true); doc.removeEventListener("visibilitychange", onResize) }
          if (win && win.removeEventListener) win.removeEventListener("resize", onResize);
          if (OPEN && OPEN.get(comp) === st) OPEN.delete(comp);
          if (DOC_OPEN && DOC_OPEN.get(doc) === st) DOC_OPEN.delete(doc);
          if (byPerson && SHUT) SHUT.set(comp, true);
        };
        // where it sits and how big: beside the page when the page has room, else at its foot
        st.layout = function () {
          var vw = win && win.innerWidth || 1500, vh0 = win && win.innerHeight || 900, folded = !!(doc.querySelector && doc.querySelector(".shell-app-shut")), nav = vw >= DOCK.minView && !folded ? DOCK.nav : 0;   // a folded sidebar leaves the window
          // the sidebar as it is drawn (260, the 76 px rail, or none): the drawer starts at its edge, never over it
          var sbe = doc.querySelector ? doc.querySelector(".shell-app .shell-sidebar") : null, sbr = sbe && sbe.getBoundingClientRect ? sbe.getBoundingClientRect() : null;
          if (sbr) nav = sbr.width > 0 && sbr.right > 0 && !(win && win.getComputedStyle && win.getComputedStyle(sbe).visibility === "hidden") ? Math.round(sbr.right) : 0;
          // a phone's tab bar at the window's foot: the drawer sits on it
          var tbe = doc.querySelector ? doc.querySelector(".shell-app .shell-tabbar") : null, tbh = tbe && tbe.getBoundingClientRect ? Math.max(0, Math.round(tbe.getBoundingClientRect().height)) : 0;
          var vh = vh0 - tbh, room = vw - nav;
          var sv0 = dockStore("collapsed"), shut = sv0 === "1" || (sv0 == null && vw < 640), side = !shut && room >= DOCK.minView;   // a phone starts it folded to its bar
          // a live call's transcript is the page's main content: open, beside at a wide window, a tall sheet on a phone, until the viewer
          // folds it on this page
          var lv = st.live && !st.picked; if (lv) { shut = false; side = room >= DOCK.minView }
          var w = Math.round(Math.min(Math.max(+dockStore("width") || DOCK.width, DOCK.wmin), Math.max(DOCK.wmin, room * DOCK.wmax)));
          // folded beside the sidebar, its top edge is the sidebar foot's (the account row): one line across the window
          var sf = nav && doc.querySelector ? doc.querySelector(".shell-side-foot") : null, ft = sf && sf.getBoundingClientRect ? sf.getBoundingClientRect().top : 0;
          var foldH = ft > 0 && vh - ft >= 40 && vh - ft <= 120 ? Math.round(vh - ft) : DOCK.head;
          var hk = +dockStore("height"); if (hk && hk < DOCK.hmin) hk = DOCK.hmin; var h = shut ? foldH : Math.round(Math.min(Math.max(lv ? vh * DOCK.liveShare : hk || vh * DOCK.share, DOCK.hmin), vh - 120));
          if (lv && side) w = Math.round(Math.min(Math.max(w, room * DOCK.liveSide), Math.max(DOCK.wmin, room * DOCK.wmax)));
          panel.className = "shell-dock shell-drawer " + (side ? "shell-dock-side" : "shell-dock-foot") + (shut ? " shell-dock-shut" : "");
          // a call that ended with no line heard: no dock, no empty bar under the page saying “None”
          panel.hidden = !!st.empty;
          if (st.empty) { if (rootEl && rootEl.style) { rootEl.style.setProperty("--shell-dock-r", "0px"); rootEl.style.setProperty("--shell-dock-b", "0px") } st.side = false; return }
          var ps = panel.style || (panel.style = {}); ps.width = side ? w + "px" : ""; ps.height = side ? "" : h + "px"; ps.left = side ? "" : nav + "px"; ps.bottom = side ? "" : tbh + "px";
          grip.setAttribute("aria-orientation", side ? "vertical" : "horizontal");   // folded too: dragging it up opens it
          fold.shellGlyph(shut ? "open" : "fold", shut ? LABELS_().expand : LABELS_().fold); fold.setAttribute("aria-expanded", shut ? "false" : "true");
          body.hidden = shut;
          if (rootEl && rootEl.style) { rootEl.style.setProperty("--shell-dock-r", side ? w + "px" : "0px"); rootEl.style.setProperty("--shell-dock-b", side ? "0px" : (h + tbh) + "px") }
          st.side = side; st.w = w; st.h = h; st.room = room; st.vh = vh;
          if (st.peek) st.peek();
        };
        // dragging the grip: the side's left edge sets its width, the foot's top edge its height
        var size = function (v) {
          if (st.live && !st.picked) { st.picked = true; dockStore("collapsed", "0") }   // the viewer sizes it: theirs from now on
          if (dockStore("collapsed") === "1") {   // a folded drawer dragged up past its row opens at that height
            if (v < DOCK.hmin) return;
            dockStore("collapsed", "0");
          }
          if (st.side) dockStore("width", Math.round(Math.min(Math.max(v, DOCK.wmin), Math.max(DOCK.wmin, st.room * DOCK.wmax))));
          else if (v < DOCK.hmin * 0.75) { dockStore("collapsed", "1") }   // dragged down past its least: folded to the newest line, not a slice of text
          else { var hv = Math.round(Math.min(Math.max(v, DOCK.hmin), st.vh - 120)); dockStore("height", hv) }
          st.layout();
        };
        grip.addEventListener("pointerdown", function (e) {
          if (e.preventDefault) e.preventDefault();
          var x0 = e.clientX, y0 = e.clientY, w0 = st.w, h0 = st.h;
          var move = function (m) { size(st.side ? w0 + (x0 - m.clientX) : h0 + (y0 - m.clientY)) };
          var up = function () { doc.removeEventListener("pointermove", move); doc.removeEventListener("pointerup", up); panel.className = panel.className.replace(/ shell-dock-drag\b/, "") };
          panel.className += " shell-dock-drag";
          doc.addEventListener("pointermove", move); doc.addEventListener("pointerup", up);
        });
        grip.addEventListener("keydown", function (e) {
          var k = e && e.key, d = st.side ? (k === "ArrowLeft" ? 1 : k === "ArrowRight" ? -1 : 0) : (k === "ArrowUp" ? 1 : k === "ArrowDown" ? -1 : 0);
          if (!d) return; e.preventDefault(); size((st.side ? st.w : st.h) + d * DOCK.step);
        });
        fold.addEventListener("click", function () { var was = st.live && !st.picked ? "0" : dockStore("collapsed"); st.picked = true; dockStore("collapsed", was === "1" ? "0" : "1"); st.layout() });
        copy.addEventListener("click", function () {   // the turns as plain text, "who: what they said" per turn
          var out = []; (body.querySelectorAll ? Array.prototype.slice.call(body.querySelectorAll(".shell-turn")) : []).forEach(function (t) {
            var w = t.querySelector(".shell-who"), who = w ? w.textContent : "";
            var said = Array.prototype.slice.call(t.querySelectorAll(".shell-line")).map(function (l) { return l.textContent }).join(" ");
            out.push((who ? who + ": " : "") + said) });
          copyOrShow(doc, out.join("\n\n")).then(function (ok) { if (!ok) return;
            copy.shellGlyph("done", LABELS_().copied); setTimeout(function () { copy.shellGlyph("copy", LABELS_().copy) }, 1500) });
        });
        var atEndOf = function () { return body.scrollHeight - body.scrollTop - (body.clientHeight || 0) < 48 };
        body.addEventListener("scroll", function () { jump.hidden = !(st.stops && st.stops.length) || atEndOf() });
        jump.addEventListener("click", function () { body.scrollTop = body.scrollHeight; jump.hidden = true });

        if (doc.addEventListener) { doc.addEventListener("keydown", esc, true); doc.addEventListener("visibilitychange", onResize) }   // laid out again when its tab comes to the front: a background tab lays it out at no size
        if (win && win.addEventListener) win.addEventListener("resize", onResize);
        st.panel = panel; st.head = head; st.body = body; st.jump = jump; panel.shellClose = function () { st.close(true) };
        st.layout();
      }
      var was = { row: cur.row, data: cur.data };
      cur.row = st.row; cur.data = {};
      Object.keys(st.data).forEach(function (k) { cur.data[k] = st.data[k] === WAIT ? undefined : st.data[k] });
      var p = n.p || {}, y = st.body.scrollTop || 0;
      while (st.head.firstChild) st.head.removeChild(st.head.firstChild);
      // its head: the title when the row has one (no missing mark in a head), and its state; a live one says nothing: the page's bar does
      var tv = val(p.title), pt = doc.querySelector ? doc.querySelector("h1.shell-title") : null;
      if (has(tv) && (pt && String(pt.textContent || "").trim() === String(tv).trim() || String(doc.title || "").trim() === String(tv).trim())) tv = LABELS_().transcript;   // the page says its title once; the tab's title too: the dock can draw before the page's head
      var isTr = (n.kids || []).some(function (k) { return k && k.c === "transcript" });
      if (!has(tv) && isTr) tv = LABELS_().transcript;   // a transcript's dock always says what it is
      var t = has(tv) ? put(st.head, "h2", "shell-title", tv) : null;
      var live0 = rowIn(st.id, st.row, "unfolds");
      if (!!st.live !== live0) { st.live = live0; if (st.layout) st.layout() }
      if ("sub" in p) {
        var sv = val(p.sub), say = has(sv) && !live0 ? (rows(p.says) || []).filter(function (r) { return isObj(r) && String(val(r.value) || "").split("|").indexOf(String(sv)) >= 0 })[0] : null;
        if (say && has(val(say.text))) {   // its says: the word for its sub, and its mark, of the engine's closed set: done (a check), nothing else drawn; none, no word
          var sb2 = st.head.appendChild(el("p", "shell-drawer-sub"));
          if (val(say.mark) === "done") { var ck = svg("svg"); ck.setAttribute("viewBox", "0 0 20 20"); ck.setAttribute("aria-hidden", "true"); ck.setAttribute("class", "shell-sub-done");
            var cc = svg("circle"); cc.setAttribute("r", "7"); cc.setAttribute("cx", "10"); cc.setAttribute("cy", "10"); ck.appendChild(cc);
            ck.appendChild(svg("path")).setAttribute("d", "M7 10.2l2 2 4-4.4"); sb2.appendChild(ck) }
          put(sb2, "span", "", String(val(say.text)));
        }
      }
      st.panel.setAttribute("aria-label", t ? t.textContent : LABELS_().transcript);
      var atEnd = st.body.scrollHeight - y - (st.body.clientHeight || 0) < 48, prev = st.shown ? texts(st.body) : null;
      while (st.body.firstChild) st.body.removeChild(st.body.firstChild);
      var waiting = Object.keys(st.data).some(function (k) { return st.data[k] === WAIT });
      if (waiting) { var sk = st.body.appendChild(el("div", "shell-skeleton")); sk.setAttribute("aria-label", LABELS_().loading) }
      else (n.kids || []).forEach(function (k) { st.body.appendChild(node(k)) });
      st.body.scrollTop = atEnd && st.shown ? st.body.scrollHeight : y;   // a live transcript follows its newest line unless scrolled up
      if (st.jump) st.jump.hidden = !(st.stops && st.stops.length) || !st.shown || atEnd;
      if (!waiting) { flash(st.body, prev); st.shown = true }
      var empty0 = !waiting && isTr && !live0 && !!st.body.querySelector && !st.body.querySelector(".shell-line, .shell-player");
      if (!!st.empty !== empty0) { st.empty = empty0; if (st.layout) st.layout() }
      if (st.peek) st.peek();
      cur.row = was.row; cur.data = was.data;
    }
    // ── the transcript: lines in speaker turns, its recording's player bound to them ──────────────────────────────────────
    function clock(sec) {   // 0:07, 12:40, 1:02:05: digits only
      var x = Math.max(0, Math.floor(sec)), h = Math.floor(x / 3600), m = Math.floor(x / 60) % 60, s2 = x % 60;
      return (h ? h + ":" + (m < 10 ? "0" : "") + m : String(m)) + ":" + (s2 < 10 ? "0" : "") + s2;
    }
    function secs(v) { var x = typeof v === "number" ? v : has(v) && !isNaN(+v) ? +v : null;
      if (x == null && typeof v === "string") { var cm = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/.exec(v.trim()); if (cm) x = (+(cm[1] || 0)) * 3600 + (+cm[2]) * 60 + (+cm[3]) }   // 10:40, 1:02:05: an offset written as a clock
      return x != null && isFinite(x) && x >= 0 ? x : null }
    function transcript(p) {
      var ls = rows(p.lines);
      if (!ls || !ls.length) {
        var on1 = String(val(p.live) || ""), say1 = ((rows(p.says) || []).filter(function (r) { return isObj(r) && String(val(r.value) || "").split("|").indexOf(on1) >= 0 })[0] || {}).text;   // its says: the line for the live value now
        if (!has(val(say1)) || !Array.isArray(ls)) return emptyOr("div", "shell-transcript", ls, p);
        var e1 = el("div", "shell-transcript"); put(e1, "p", "shell-empty", String(val(say1))).setAttribute("role", "status"); return e1;
      }
      var box = el("div", "shell-transcript"), audio = null, lines = [], now = null, tm = null, scrub = null, fillTo = null;
      var going = has(val(p.live)) && String(val(p.waiting) || "").split("|").indexOf(String(val(p.live))) >= 0;   // its waiting: no player while live is one of them, the recording not done
      var src = !going && has(val(p.media)) && brain && typeof brain.media === "function"
        ? brain.media(val(p.connection), val(p.call), val(p.node), val(p.media)) : null;
      if (typeof src === "string" && src.indexOf("/api/connections/") === 0) {   // only the core's bytes door plays here
        // one row: a round play button (its word its name and tooltip), the time, the scrubber, the length, the speed
        var bar = box.appendChild(el("div", "shell-player")), play = bar.appendChild(el("button", "shell-play"));
        play.type = "button";
        var GL = { play: ["M7 4.5v11l9-5.5z"], pause: ["M6.5 4.5v11", "M13.5 4.5v11"] };
        var glyph = function (name) {
          while (play.firstChild) play.removeChild(play.firstChild);
          var g = svg("svg"); g.setAttribute("viewBox", "0 0 20 20"); g.setAttribute("aria-hidden", "true"); g.setAttribute("class", "shell-play-" + name);
          GL[name].forEach(function (d) { g.appendChild(svg("path")).setAttribute("d", d) });
          play.appendChild(g); var w = LABELS_()[name]; play.setAttribute("aria-label", w); play.setAttribute("title", w); play.shellState = name;
        };
        glyph("play");
        tm = bar.appendChild(el("span", "shell-player-time")); tm.textContent = clock(0);
        scrub = bar.appendChild(el("input", "shell-scrub"));
        scrub.setAttribute("type", "range"); scrub.setAttribute("min", "0"); scrub.setAttribute("step", "1"); scrub.setAttribute("value", "0");
        scrub.setAttribute("aria-label", LABELS_().position);
        var len = bar.appendChild(el("span", "shell-player-time shell-player-len"));
        var speed = bar.appendChild(el("button", "shell-speed")); speed.type = "button"; speed.setAttribute("aria-label", LABELS_().speed); speed.setAttribute("title", LABELS_().speed);
        var RATES = [1, 1.5, 2];
        fillTo = function (t) {   // the scrubber's played part, drawn by its --shell-at
          var mx = +scrub.getAttribute("max") || 0, at = mx > 0 ? Math.min(100, t / mx * 100) : 0;
          if (scrub.style && scrub.style.setProperty) scrub.style.setProperty("--shell-at", at.toFixed(2) + "%");
        };
        // one sound per recording: a redraw (the live feed's next lines) moves the same audio into the new player, so it keeps playing
        var SOUND = SOUNDS ? (SOUNDS.get(doc) || (SOUNDS.set(doc, {}), SOUNDS.get(doc))) : {};
        audio = SOUND[src] && !SOUND[src].ended ? SOUND[src] : null;
        if (audio && audio.shellOff) audio.shellOff();
        if (!audio) { audio = el("audio", "shell-audio"); audio.setAttribute("preload", "metadata"); audio.setAttribute("src", src); SOUND[src] = audio }
        bar.appendChild(audio);
        var offs = [], on = function (t, f) { audio.addEventListener(t, f); offs.push([t, f]) };
        audio.shellOff = function () { offs.forEach(function (o) { if (audio.removeEventListener) audio.removeEventListener(o[0], o[1]) }); offs = [] };
        var total = function () { var d = audio.duration; if (isFinite(d) && d > 0) return d; var last = lines.length ? lines[lines.length - 1] : null; return last ? last.end || last.start : 0 };
        play.addEventListener("click", function () { if (audio.paused === false) audio.pause(); else if (audio.play) { var q = audio.play(); if (q && q.catch) q.catch(function () {}) } });
        var sized = function () { var d = total(); scrub.setAttribute("max", String(Math.floor(d))); len.textContent = d ? clock(d) : ""; fillTo(audio.currentTime || 0) };
        var rated = function () { var r = audio.playbackRate || 1; speed.textContent = (Math.round(r * 10) / 10) + "×" };
        speed.addEventListener("click", function () { var i = RATES.indexOf(audio.playbackRate || 1); audio.playbackRate = RATES[(i + 1) % RATES.length]; rated() });
        on("play", function () { glyph("pause") });
        on("pause", function () { glyph("play") });
        on("loadedmetadata", sized);
        on("durationchange", sized);
        on("ratechange", rated);
        on("timeupdate", function () { var t = audio.currentTime || 0; tm.textContent = clock(t); scrub.value = String(Math.floor(t)); fillTo(t); mark(t) });
        scrub.addEventListener("input", function () { seek(+scrub.value, false) });
        sized(); rated();
        if (audio.paused === false) glyph("pause");
        if (audio.currentTime) { tm.textContent = clock(audio.currentTime); scrub.value = String(Math.floor(audio.currentTime)); fillTo(audio.currentTime) }
      }
      function seek(t, go) {
        if (!audio) return;
        try { audio.currentTime = t } catch (e) {}
        if (tm) tm.textContent = clock(t);
        if (scrub) { scrub.value = String(Math.floor(t)); if (fillTo) fillTo(t) }
        mark(t);
        if (go && audio.play) { var q = audio.play(); if (q && q.catch) q.catch(function () {}) }
      }
      function mark(t) {   // the line playing: the last whose start is at or before t, while t is before its end (or the next start)
        var hit = null;
        lines.forEach(function (l, i) { var stop = l.end != null ? l.end : i + 1 < lines.length ? lines[i + 1].start : Infinity; if (l.start != null && l.start <= t && t < stop) hit = l });
        if (hit === now) return;
        if (now) { now.el.className = now.el.className.replace(/ shell-line-now\b/, ""); now.el.removeAttribute ? now.el.removeAttribute("aria-current") : null }
        now = hit;
        if (now) { now.el.className += " shell-line-now"; now.el.setAttribute("aria-current", "true");
          if (audio && audio.paused === false && now.el.scrollIntoView) try { now.el.scrollIntoView({ block: "nearest" }) } catch (e) {} }   // playback keeps the line played in view
      }
      // times: a service that stamps its lines in seconds since 1970 (a live call) reads from the transcript's first line, so
      // the heads say 0:00, 1:24 and the player seeks inside its recording; a recording's own offsets read as they are
      var t0 = null;
      ls.forEach(function (r) { var x = secs(val(r.start)); if (x != null && (t0 == null || x < t0)) t0 = x });
      var o = secs(val(p.origin)); if (o != null && o > 1e11) o = o / 1000;   // the recording's start, in ms or s since 1970
      var base = t0 != null && t0 > 1e8 ? (o != null && o > 1e8 && o <= t0 ? o : t0) : 0;
      var list = box.appendChild(el("ol", "shell-turns")), turn = null, last = {}, named = {};
      ls.forEach(function (r) { var x = val(r.who); if (has(x)) named[String(x)] = 1 });
      // a voice nobody was named for is the next speaker after the named ones: “Speaker 2”
      var nobody = String(LABELS_().speaker_n || "Speaker {n}").replace("{n}", String(Object.keys(named).length + 1));
      // the call's participants (names): when exactly one of them is not named in the lines, the unnamed voice is that one
      var left = {}; (Array.isArray(val(p.names)) ? val(p.names) : []).forEach(function (r) { var x = isObj(r) ? val(r.name) : r; if (has(x) && !named[String(x).trim()]) left[String(x).trim()] = 1 });
      if (Object.keys(left).length === 1 && Object.keys(named).length) nobody = Object.keys(left)[0];
      ls.forEach(function (r) {
        var who = val(r.who), start = secs(val(r.start)), end = secs(val(r.end)), text = val(r.text);
        if (start != null) start = Math.max(0, start - base);
        if (end != null) end = Math.max(0, end - base);
        var w = has(who) ? String(who) : "";
        // a new speaker starts a new turn, under one head (the speaker and the turn's start); lines that name nobody are
        // their own turn (a live call's unnamed voice is another channel: the video played into it, not the last speaker)
        if (!turn || w !== last.who) {
          turn = list.appendChild(el("li", "shell-turn"));
          var hd = turn.appendChild(el("div", "shell-turn-head"));
          put(hd, "span", "shell-who" + (has(who) ? " shell-who-hue " + hue(who) : " shell-who-none"), has(who) ? who : nobody);   // each speaker in their own colour, as their face
          if (start != null) put(hd, "span", "shell-time", clock(start));
          turn.lines = turn.appendChild(el("p", "shell-turn-lines"));
          last.who = w; turn.para = start; last.end = "";
        } else if (start != null && turn.para != null && (start - turn.para >= 45 || (start - turn.para >= 30 && /[.?!…]["\u00bb”)]?\s*$/.test(last.end)))) {
          // one voice for minutes (a talk, a video) reads as paragraphs, not a wall: a new one after 30 s at a sentence end, 45 s at most,
          // each with its own small time
          var pt = turn.appendChild(el("div", "shell-turn-para-at")); put(pt, "span", "shell-time", clock(start));
          turn.lines = turn.appendChild(el("p", "shell-turn-lines")); turn.para = start;
        }   // a turn reads as a paragraph per half minute or so: its lines run on, a space between them (shell.css)
        last.end = String(text == null ? "" : text);
        var ln = turn.lines.appendChild(fill(el("span", "shell-line" + (r.done === false ? " shell-line-draft" : "")), text));
        lines.push({ el: ln, start: start, end: end });
        if (start != null && ln.setAttribute) ln.setAttribute("data-start", String(start));
        if (audio && start != null) {
          ln.className += " shell-line-seek"; ln.setAttribute("role", "button"); ln.setAttribute("tabindex", "0");
          ln.addEventListener("click", function () { seek(start, true) });
          ln.addEventListener("keydown", function (e) { var k = String(e && e.key).toLowerCase(); if (k === "enter" || k === " ") { e.preventDefault(); seek(start, true) } });
        }
      });
      box.shellSeek = seek;   // play from a time
      return box;
    }
    function rows(v) { var x = val(v); return Array.isArray(x) ? x.filter(isObj) : null }
    function movePop(brain, key, words, stagesStr, cur, callsKind) {
        var e = el("div", "shell-create shell-move");
        var mw = String(words).split("|"), mcur = String(cur || ""), mst = [];
        String(stagesStr).split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0 && x.slice(0, i) !== mcur) mst.push([x.slice(0, i), x.slice(i + 1)]) });
        var mb0 = e.appendChild(el("button", "shell-ref-move shell-ref-move-main")); mb0.type = "button"; mb0.textContent = mw[0] || MISSING;
        var mbox = e.appendChild(el("div", "shell-create-box")); mbox.hidden = true; mbox.setAttribute("role", "dialog"); mbox.setAttribute("aria-label", mw[0] || "");
        var ml1 = mbox.appendChild(el("label", "shell-create-field")); put(ml1, "span", "shell-create-label", mw[1]);
        var msel2 = ml1.appendChild(el("select", "shell-create-select")); mst.forEach(function (s) { var o = msel2.appendChild(el("option", "")); o.value = s[0]; o.textContent = s[1] });
        var ml2 = mbox.appendChild(el("label", "shell-create-field")); put(ml2, "span", "shell-create-label", mw[2]);
        var mwhy = ml2.appendChild(el("input", "shell-fileto-q")); mwhy.type = "text"; mwhy.maxLength = 300; if (has(mw[3])) mwhy.placeholder = mw[3]; mwhy.setAttribute("aria-label", mw[2] || "");
        var ml3 = mbox.appendChild(el("div", "shell-create-field")); put(ml3, "span", "shell-create-label", mw[4]);
        var mrow = ml3.appendChild(el("div", "shell-create-place"));
        var mcall = mrow.appendChild(el("select", "shell-create-select")); mcall.setAttribute("aria-label", mw[4] || "");
        var mo0 = mcall.appendChild(el("option", "")); mo0.value = ""; mo0.textContent = mw[5] || MISSING;
        var mat = mrow.appendChild(el("input", "shell-fileto-q shell-move-at")); mat.type = "text"; mat.maxLength = 8; mat.placeholder = mw[6] || ""; mat.setAttribute("aria-label", mw[6] || ""); mat.hidden = true;
        mcall.addEventListener("change", function () { mat.hidden = !mcall.value });
        var mrow2 = mbox.appendChild(el("div", "shell-edit-row"));
        var mcan = mrow2.appendChild(el("button", "shell-ref-move")); mcan.type = "button"; mcan.textContent = mw[7] || MISSING;
        var mgo = mrow2.appendChild(el("button", "shell-ref-move shell-ref-move-main")); mgo.type = "button"; mgo.textContent = mw[8] || MISSING;
        var msaid = mbox.appendChild(el("p", "shell-fileto-said")); msaid.hidden = true;
        var mloaded = false;
        var mopen = function (on) { mbox.hidden = !on; mb0.hidden = on; if (on) { mwhy.focus();
          if (!mloaded && typeof brain.ofType === "function" && has(callsKind)) { mloaded = true; brain.ofType(String(callsKind), null, "-started_at").then(function (o) {
            ((o && o.recs) || []).slice(0, 30).forEach(function (r) { var b = {}; try { b = typeof r.body === "string" ? JSON.parse(r.body) : r.body || {} } catch (x) {}
              if (!has(b.title)) return; var op = mcall.appendChild(el("option", "")); op.value = String(r.id); op.textContent = String(b.title) + (WHEN.parse(String(b.started_at || "")) ? " · " + WHEN.day(String(b.started_at)) : "") }) }, function () {}) } } };
        mb0.addEventListener("click", function () { mopen(true) });
        mcan.addEventListener("click", function () { mwhy.value = ""; mcall.value = ""; mat.value = ""; mat.hidden = true; msaid.hidden = true; mopen(false) });
        mgo.addEventListener("click", function () {
          var why = String(mwhy.value || "").trim(), to = msel2.value; if (!why) { mwhy.focus(); return } if (!to) return;
          var sec = null, mm = /^\s*(\d{1,3}):([0-5]\d)\s*$/.exec(String(mat.value || ""));
          if (mcall.value && mm) sec = String(Number(mm[1]) * 60 + Number(mm[2]));
          mgo.disabled = true; mcan.disabled = true;
          Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(key)) }).then(function (rec) {
            var set = { stage: to }, fb = { kind: "moved", to: to, why: why };
            if (mcall.value) { set.meeting = mcall.value; fb.src = mcall.value; if (sec) { set.said_at = sec; fb.at = sec } }
            var ops = [{ op: "edit", id: String(key), rev: rec && rec.rev, set: set }, { op: "fact", node: String(key), body: fb, source: "Shell" }];
            if (mcall.value) ops.push({ op: "link", src: String(key), dst: mcall.value, kind: 103 });
            return brain.write(ops);
          }).then(function () { var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
            function (err) { mgo.disabled = false; mcan.disabled = false; msaid.textContent = notMoved(err); msaid.hidden = false });
        });
        return e;
    }
    function touched(brain, id, field, value, ops) {
      if (!/^[a-z_]{1,40}$/.test(String(field || ""))) return brain.write(ops);
      return Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(id)) }).then(function (rec) {
        var set = {}; set[field] = String(value || "").slice(0, 600);
        return brain.write(ops.concat([{ op: "edit", id: String(id), rev: rec && rec.rev, set: set }]));
      });
    }
    // the newest row per item (rows come newest first; a later at wins over row order)
    function newestBy(rs) {
      var out = {};
      (rs || []).forEach(function (r) { var k = String(val(r.item) || "").toLowerCase(); if (!k) return;
        var o = out[k], a = String(val(r.at) || ""), b = o ? String(val(o.at) || "") : "";
        if (!o || (a && b && a > b)) out[k] = r });
      return out;
    }
    // a statement's state for this reader: its newest checked fact's; none or one not known: it holds (nothing said against it)
    function stState(chk) { var s = chk ? String(val(chk.state) || "") : ""; return s === "stale" || s === "false" ? "stale" : s === "cant" ? "cant" : "true" }
    // References: each source a statement cites says whether what it backs still holds, in the Shell's words;
    // one no statement cites says nothing
    function citeChecks(e, p) {
      var S = WORDS().SENTENCES || {}, chk = newestBy(rows(p.checks)), by = {}, srcOf = {};
      var sts = rows(p.statements) || []; if (!sts.length) return;
      (rows(p.items) || []).forEach(function (r) { var n = String(val(r.n) || "").replace(/\D/g, ""); if (n && UUID.test(String(val(r.src) || ""))) srcOf[String(val(r.src)).toLowerCase()] = n });
      var mark = function (n, st) { if (!n) return; by[n] = by[n] === "stale" || st === "stale" ? "stale" : "true" };
      sts.forEach(function (s) { var k = String(val(s.key) || "").toLowerCase(), c = chk[k], st = stState(c);
        if (st === "cant") st = "true";   // a check that can't run says nothing against its sources
        var re = /\[(\d{1,3})\]/g, m; while ((m = re.exec(String(val(s.text) || "")))) mark(m[1], st === "stale" && c && has(val(c.source)) ? "true" : st);
        // the source a stale check names is the one that changed; the others it cites still hold
        if (st === "stale" && c) { var src = String(val(c.source) || "").replace(/^\[|\]$/g, ""); mark(/^\d{1,3}$/.test(src) ? src : srcOf[src.toLowerCase()], "stale");
          if (!has(val(c.source))) { re.lastIndex = 0; while ((m = re.exec(String(val(s.text) || "")))) mark(m[1], "stale") } } });
      [].slice.call(e.childNodes).forEach(note);
      function note(li) {
        var n = String((li.getAttribute && li.getAttribute("value")) || ""); if (!by[n] || !/\bshell-citation\b/.test(li.className)) return;
        if ([].slice.call(li.childNodes).some(function (c) { return /shell-citation-state/.test(c.className || "") })) return;   // the page said it already
        var w = by[n] === "stale" ? S.stmt_changed : S.stmt_holds; if (!has(w)) return;
        put(li, "span", "shell-citation-check" + (by[n] === "stale" ? " shell-citation-changed" : ""), w);
      }
    }
    // a ghost's empty word claims listening; once the page already shows the call's transcript lines (its foot drawer), that is
    // not so: the word says the transcript is in and what fills the exchange, without the shimmer. Looked at while it is on the page
    function heardOr(g) {
      var say = (WORDS().SENTENCES || {}).ghost_heard, seen = false, n = 0, d0 = g.ownerDocument || doc;
      if (!say || typeof setTimeout !== "function" || !d0 || typeof d0.querySelector !== "function" || typeof g.isConnected !== "boolean") return;
      var look = function () {
        if (g.isConnected) seen = true; else if (seen || ++n > 20) return;   // gone from the page (or never put on it): no more looks
        var hit = d0.querySelector(".shell-transcript .shell-line");
        if (!hit) { setTimeout(look, 2000); return }
        var em = typeof g.querySelector === "function" ? g.querySelector(".shell-empty") : null; if (em) em.textContent = String(say);
        Array.prototype.slice.call(typeof g.querySelectorAll === "function" ? g.querySelectorAll(".shell-ghost") : []).forEach(function (x) { if (x.parentNode) x.parentNode.removeChild(x) });
        if (g.classList && g.classList.remove) { g.classList.remove("shell-ghosts"); g.classList.add("shell-ghost-heard") }
      };
      setTimeout(look, 300);
    }
    function emptyOr(tag, cls, list, p) {
      var w = "empty" in p ? val(p.empty) : null;
      // an absent list is the missing mark; only an empty one says none
      var e = el(tag, cls);
      if (!Array.isArray(list)) { put(e, "p", "shell-missing", MARK()); return e }
      if (w === "") { e.className = "shell-empty-quiet"; return e }   // empty "": a quiet nothing, and a section of nothing else is not drawn
      put(e, "p", "shell-empty", has(w) && typeof w !== "object" ? w : LABELS_().none); return e;
    }
    // a cell that names a record (a person's company): a link to it, once the brain says which one that is
    // face: a list card's cell also shows the named record's face, 22 px, when its own Type's view declares one
    function linkNamed(brain, at, kind, name, face) {
      if (!kind || !at || !brain || typeof brain.named !== "function") return;
      brain.named(String(kind), String(name)).then(function (id) {
        var h = id && hrefOf(brain, id); if (!h || at.textContent !== String(name)) return;
        var a = doc.createElement("a"); a.className = "shell-cell-link"; a.setAttribute("href", h); a.textContent = String(name);
        at.textContent = ""; at.appendChild(a);
        if (face && typeof brain.faceOf === "function") {
          a.setAttribute("data-face", String(id));   // the page may be drawn again (or copied) before the face comes: each link of it then
          Promise.resolve(brain.faceOf(id)).then(function (f) {
            if (!f) return;
            var ls = [a];   // the page may be drawn off-screen and copied in: the copies on the window's own page too
            [doc, typeof document !== "undefined" ? document : null].forEach(function (D) { if (D && D.querySelectorAll) Array.prototype.forEach.call(D.querySelectorAll("a.shell-cell-link[data-face]"), function (x) { if (x.getAttribute("data-face") === String(id) && ls.indexOf(x) < 0) ls.push(x) }) });
            ls.forEach(function (x) { if (/shell-cell-faced/.test(x.className)) return; x.className += " shell-cell-faced"; x.insertBefore(avatarEl(String(name), f.url, !!f.square, 22), x.firstChild) });
          }, function () {});
        }
      }, function () {});
    }
    // a line's source, public or private: public only when the source is a
    // NamedSource somebody called public, given by its id or by its address. A bare address may be a private page, so
    // it is private until named; so are a call, anything else, and no source at all.
    function sourceOf(r) {
      var s = val(r.source), s1 = typeof s === "string" ? s.trim() : "", no = { tier: "private" };
      if (has(val(r.src)) || !brain || typeof brain.ask !== "function") return Promise.resolve(no);
      var id = UUID.test(s1) ? Promise.resolve(s1) : /^https?:\/\/\S+$/.test(s1) && typeof brain.named === "function" ? brain.named("NamedSource", s1, "where") : Promise.resolve(null);
      return id.then(function (k) {
        return !k ? no : brain.ask("read", { key: k }).then(function (a) {
          var b = a && (a.fields || a.body) || {}, ns = b.kind === "NamedSource";
          return { tier: ns && b.tier === "public" ? "public" : "private", name: ns && typeof b.name === "string" ? b.name.trim() : a && typeof a.name === "string" ? a.name.trim() : "", where: ns ? b.where : null };
        });
      }).then(null, function () { return no });
    }
    function line(r) {
      var tv = has(val(r.field)) ? worded(val(r.field), val(r.text)) : val(r.text);   // a row naming its field says its text in the page's words
      var body = el("div", "shell-body");
      if (has(r.said_act)) put(body, "span", "shell-line-act", r.said_act);   // what was done, before what it was done to
      if (typeof tv === "string") tv = tv.replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/`([^`\n]+)`/g, "$1").replace(/\[([^\]\n]+)\]\(<?[^)\n]*\)/g, "$1").replace(/\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]/g, "$1");   // a note's markup reads as its words
      // a long note reads as its first sentence, the rest behind More, its own date said once by the row
      var whole = typeof tv === "string" ? tv.replace(/^\s*\d{1,2} [A-Z][a-z]{2,8} \d{4}:\s*/, "") : tv, first = whole;
      if (typeof whole === "string" && r.shell_cap && /^[a-z]/.test(whole)) whole = whole.charAt(0).toUpperCase() + whole.slice(1);   // a dated note starts with its capital
      first = whole;
      if (typeof whole === "string") { var m1 = /^[\s\S]{20,}?[.!?](?=\s+[A-Z(“"])/.exec(whole); if (m1 && m1[0].length < whole.length - 1) first = m1[0] }
      var t = put(body, "span", "shell-text shell-clamp", first), b = null;
      if (has(val(r.text))) {
        b = el("button", "shell-more"); b.setAttribute("type", "button"); b.setAttribute("aria-expanded", "false");
        b.textContent = LABELS_().more; b.hidden = first === whole;
        if (first !== whole) t.setAttribute("data-cut", "");
        b.addEventListener("click", function () {
          var open = b.getAttribute("aria-expanded") !== "true";
          if (first !== whole) t.textContent = open ? whole : first;
          t.className = open ? "shell-text" : "shell-text shell-clamp";
          b.setAttribute("aria-expanded", open ? "true" : "false"); b.textContent = open ? LABELS_().less : LABELS_().more;
        });
      }
      var lsrc = val(r.src);
      if (typeof lsrc === "string" && UUID.test(lsrc) && brain && typeof brain.ask === "function") {   // from a call: its name and moment, a link there
        var lat = secs(val(r.at)), lk = body.appendChild(el("span", "shell-line-src"));
        brain.ask("read", { key: lsrc }).then(function (a) {
          if (!a || typeof a.name !== "string" || !a.name.trim()) return;
          var h = hrefOf(brain, lsrc), x = el(h ? "a" : "span", "shell-ref-name"); x.textContent = a.name + (lat != null ? " \u00b7 " + durClock(lat) : "");
          if (h && lat != null) h += (h.indexOf("?") >= 0 ? "&" : "?") + "at=" + lat;
          if (h) x.setAttribute("href", h); lk.appendChild(x);
        }, function () {});
      }
      var foot = el("div", "shell-foot"), cs = chips(val(r.source));
      if (b) foot.appendChild(b);
      var box = null;
      if (cs.length) {
        box = el("span", "shell-sources");
        cs.forEach(function (c) {
          var h = c.items.length === 1 ? hrefOf(brain, c.items[0]) : null, a = el(h ? "a" : "span", "shell-chip" + tint(c.kind));
          if (h) a.setAttribute("href", h);
          a.textContent = c.kind + (c.items.length > 1 ? " " + TIMES_() + c.items.length : "");
          a.setAttribute("title", c.items.join("; "));
          box.appendChild(a);
        });
        foot.appendChild(box);
      }
      if (has(r.shell_tiers)) {   // its source by name, and whether it is public
        var tw = String(r.shell_tiers).split("|"), tb = foot.appendChild(el("span", "shell-tier")); tb.hidden = true;
        sourceOf(r).then(function (o) {
          tb.hidden = false; tb.className = "shell-tier shell-tier-" + o.tier; tb.textContent = (o.tier === "public" ? tw[0] : tw[1]) || MISSING;
          var sc = box && box.childNodes[0];
          if (sc && o.name) { sc.textContent = o.name; if (/^https:\/\/\S+$/.test(String(o.where || ""))) sc.setAttribute("title", String(o.where)) }
        });
      }
      if (foot.childNodes.length) body.appendChild(foot);
      return body;
    }
    // no empty space beside a short column: the taller column's last cards go under both, full width, once
    // the two that stay are about the same height. Cards fill as their reads answer, so it looks again whenever either one's height moves.
    function balance(e) {
      var w = e.ownerDocument && e.ownerDocument.defaultView;
      if (!w || typeof w.ResizeObserver !== "function") return;
      var due = false, waiting = false, seen = [], ro = new w.ResizeObserver(function () { if (!due) { due = true; w.requestAnimationFrame(look) } });
      function kids(x) { return Array.prototype.slice.call(x.children) }
      function look() {
        due = false;
        var cols = kids(e).filter(function (c) { return !c.shellRest }), rest = kids(e).filter(function (c) { return c.shellRest })[0];
        cols.forEach(function (c) { if (seen.indexOf(c) < 0) { seen.push(c); ro.observe(c) } });
        // a column with nothing drawn in it (each section quiet, none to say) gives its room to the other. Measured by what is drawn, not
        // by size: it keeps reading as it fills
        if (e.offsetWidth) cols.forEach(function (c) {
          var none = !kids(c).some(function (k) { return k.getClientRects && k.getClientRects().length > 0 }), was = / shell-side-empty\b/.test(c.className);
          if (none !== was) c.className = none ? c.className + " shell-side-empty" : c.className.replace(/ shell-side-empty\b/, "");
        });
        if (cols.length !== 2 || !e.offsetWidth || cols.some(function (c) { return c.hidden || / shell-side-empty\b/.test(c.className) })) return;
        var act = e.ownerDocument.activeElement;
        if (act && e.contains(act) && act.matches && act.matches("input, textarea, select, [contenteditable]")) {   // someone is typing in a card: nothing moves until they are done
          if (!waiting) { waiting = true; act.addEventListener("blur", function () { waiting = false; due = true; w.setTimeout(look, 300) }, { once: true }) }
          return;
        }
        if (rest) { kids(rest).forEach(function (k) { rest.shellOf.appendChild(k) }); e.removeChild(rest) }
        var one = cols[0].offsetTop !== cols[1].offsetTop, tail = null;   // one column, where there is no room for two: nothing to even out
        if (!one) {
          var h = cols.map(function (c) { return kids(c).filter(function (k) { return k.offsetHeight > 0 }) });
          var ht = cols.map(function (c) { return c.offsetHeight }), long = ht[0] > ht[1] ? 0 : 1, short = ht[1 - long], best = ht[long] - short, left = ht[long];
          var top = cols[long].getBoundingClientRect().top;
          for (var i = h[long].length - 1; i > 0 && best > 80; i--) {
            left = h[long][i - 1].getBoundingClientRect().bottom - top;
            if (Math.abs(left - short) >= best) break;
            best = Math.abs(left - short); tail = h[long].slice(i);
          }
        }
        if (tail) {
          var r = e.ownerDocument.createElement("div"); r.className = "shell-side shell-side-rest"; r.shellRest = true; r.shellOf = cols[long];
          tail.forEach(function (k) { r.appendChild(k) }); e.appendChild(r);
        }
      }
      w.requestAnimationFrame(look);
    }

    function byDay(ts, oldest, limit) {   // rows by the day they fall on, the day once as a heading, each row with only its time. oldest: a story, first thing first; else newest first
      var dated = [], rest = [];
      ts.forEach(function (r, i) { var w = val(r.who), p = WHEN.parse(w);
        if (!p && has(val(r.made))) { w = val(r.made); p = WHEN.parse(w) }   // a note with no date of its own: when it was written
        (p ? dated : rest).push({ r: r, w: w, at: p ? p.at.getTime() : 0, i: i }) });
      dated.sort(function (a, b) { return (oldest ? a.at - b.at : b.at - a.at) || a.i - b.i });
      var box = el("div", "shell-thread shell-dated"), groups = [];
      dated.forEach(function (x) { var k = WHEN.dayKey(x.w); if (!groups.length || groups[groups.length - 1].key !== k) groups.push({ key: k, w: x.w, rows: [] }); groups[groups.length - 1].rows.push(x) });
      if (rest.length) groups.push({ key: null, rows: rest });
      groups.forEach(function (g) {
        var sec = el("section", "shell-day"), h = el("h3", "shell-day-head");
        if (g.key) { h.textContent = WHEN.day(g.w); h.setAttribute("title", g.key) } else fill(h, undefined);
        sec.appendChild(h);
        var ol = el("ol", "");
        g.rows.forEach(function (x) {
          var li = el("li", ""), tm = el("span", "shell-time"), t = g.key ? WHEN.time(x.w) : null;
          if (t) { tm.textContent = t; tm.setAttribute("title", String(x.w).trim()) }
          li.appendChild(tm); li.appendChild(line(Object.assign({ shell_cap: true }, x.r))); ol.appendChild(li);
        });
        sec.appendChild(ol); box.appendChild(sec);
      });
      // a long story: its newest few, the rest behind Show all
      var lim = parseInt(val(limit), 10), lis = box.querySelectorAll ? Array.prototype.slice.call(box.querySelectorAll(".shell-day li")) : [];
      if (lim > 0 && lis.length > lim) {
        var cut = lis.slice(lim); cut.forEach(function (li) { li.hidden = true });
        var secs0 = Array.prototype.slice.call(box.querySelectorAll(".shell-day"));
        var hideEmpty = function (on) { secs0.forEach(function (s) { var any = Array.prototype.some.call(s.querySelectorAll("li"), function (li) { return !li.hidden }); s.hidden = on && !any }) };
        hideEmpty(true);
        var all = box.appendChild(el("button", "shell-more shell-show-all")); all.type = "button"; all.textContent = LABELS_().show_all;
        all.addEventListener("click", function () { cut.forEach(function (li) { li.hidden = false }); hideEmpty(false); all.remove() });
      }
      return box;
    }
    // ── the session tree's shared parts (Waits, Tree, Layer, a Frame's chip): one answer row, durations, a state chip ──
    function sjson(v) { v = val(v); if (typeof v === "string") { try { return JSON.parse(v) } catch (x) { return null } } return v == null ? null : v }
    function sms(v) { var t = Date.parse(String(val(v) || "")); return isFinite(t) ? t : null }
    function slong(ms) {   // 51 min, 1 h 02 min, 3 d
      var m = Math.max(0, Math.round(ms / 60000));
      if (m < 60) return m + " min";
      if (m < 1440) { var mm = m % 60; return Math.floor(m / 60) + " h" + (mm ? " " + (mm < 10 ? "0" : "") + mm + " min" : "") }
      return Math.floor(m / 1440) + " d";
    }
    function sago(ms, now) { return ms == null ? "" : now - ms < 60000 ? "now" : slong(now - ms) }
    function snamed(span, id, pre) {   // a record's id said as its name, once read
      if (typeof id !== "string" || !UUID.test(id) || !brain || typeof brain.ask !== "function") return;
      brain.ask("read", { key: id }).then(function (a) { if (a && typeof a.name === "string" && a.name.trim()) span.textContent = (pre || "") + a.name }, function () {});
    }
    function sblocks(r) {   // what a wait blocks: {kind, ref} or nothing
      var b = sjson(r.blocks); return isObj(b) && has(b.kind) ? b : null;
    }
    function sstate(open, last, ended, now) {   // waits on you · working · idle · finished
      if (open > 0) return "wait";
      if (ended) return "done";
      return last != null && now - last < 15 * 60000 ? "work" : "idle";
    }
    function schip(parent, st, words) {
      var w = String(words || "").split("|"), i = { wait: 0, work: 1, idle: 2, done: 3 }[st];
      return put(parent, "span", "shell-chip shell-chip-" + st, has(w[i]) ? w[i] : st);
    }
    var SPENDING = [], SHOOKED = false;   // answers still inside their Undo time: sent at once when the page goes
    function sflushAll() { SPENDING.slice().forEach(function (f) { f() }) }
    function sopts(r) {
      var o = sjson(r.options);
      return Array.isArray(o) ? o.map(function (x) { return typeof x === "string" ? { label: x } : isObj(x) ? x : null }).filter(function (x) { return x && has(x.label) }) : [];
    }
    // the presses under a wait: an option sends at once into an Undo line (the answer is written when it runs out, or the page
    // goes); the viewer's own words, typed, send with the option pressed, or alone on Enter. An option sends only its label. The answer carries the wait's wkey:
    // <the id of the record it is on>/<the wait's id>, or the wkey the wait itself carries, so what keys a job by it finds it
    function swkey(r, key) { var own = val(r.wkey); return has(own) ? String(own) : key && has(val(r.id)) ? String(key) + "/" + String(val(r.id)) : "" }
    function sanswer(li, box, opts, wkey, wid, W, akey) {
      var can = !!(wkey && brain && typeof brain.write === "function"), inp = null, lab = null, timer = null, pending = null;
      var bw = box.appendChild(el("div", "shell-wait-options")), said = box.appendChild(el("div", "shell-wait-said")); said.hidden = true;
      opts.forEach(function (o, i) {
        var b = bw.appendChild(el("button", "shell-wait-option" + (i === 0 ? " shell-wait-option-main" : ""))); b.type = "button"; b.textContent = String(o.label); b.disabled = !can;
        // what is sent is what the person sees: the option's own label, and only words they typed; nothing a wait carries unseen
        b.addEventListener("click", function () { go(String(o.label), String(inp && inp.value || "").trim()) });
      });
      if (W.say) {
        lab = box.appendChild(el("label", "shell-wait-say")); put(lab, "span", "", W.say);
        inp = lab.appendChild(el("input", "shell-wait-input")); inp.type = "text"; inp.maxLength = 2000; inp.disabled = !can; if (W.ph) inp.placeholder = W.ph;
        inp.addEventListener("keydown", function (ev) { var t = String(inp.value || "").trim(); if (ev.key === "Enter" && t) { ev.preventDefault(); go("", t) } });
      }
      function shown(on) { bw.hidden = on; if (lab) lab.hidden = on; said.hidden = !on; li.classList[on ? "add" : "remove"]("shell-wait-done") }
      function flush() {
        if (timer) { clearTimeout(timer); timer = null }
        var i = SPENDING.indexOf(flush); if (i >= 0) SPENDING.splice(i, 1);
        if (!pending) return; var a = pending; pending = null;
        var u = said.querySelector(".shell-wait-undo"); if (u) u.remove();
        brain.write([{ op: "fact", node: wkey, body: { kind: "answer", body: Object.assign({ wait: wid, option: a.option, words: a.words }, akey ? { wkey: akey } : {}) }, source: "Shell" }]).then(function () {
          if (typeof brain.fresh === "function") brain.fresh(); if (W.sent) put(said, "span", "shell-wait-sent", W.sent);
        }, function (err) { shown(false); put(box, "span", "shell-ref-said", notMoved(err)) });
      }
      function go(option, words) {
        if (!can || pending) return; pending = { option: option, words: words };
        said.textContent = ""; put(said, "span", "shell-wait-picked", W.answered + ": " + (option || "“" + words + "”"));
        if (option && words && words !== option) put(said, "span", "shell-wait-words", "“" + words + "”");
        var u = said.appendChild(el("button", "shell-wait-undo")); u.type = "button"; u.textContent = W.undo;
        u.addEventListener("click", function () { if (timer) clearTimeout(timer); timer = null; pending = null; var i = SPENDING.indexOf(flush); if (i >= 0) SPENDING.splice(i, 1); shown(false) });
        shown(true); timer = setTimeout(flush, 6000); SPENDING.push(flush);
        var wv = doc.defaultView; if (wv && !SHOOKED && typeof wv.addEventListener === "function") { SHOOKED = true; wv.addEventListener("pagehide", sflushAll) }
      }
    }
    // PROSE, CONNECTED: a turn's or a recap's text reads as a sentence. [[Name|<id>]] is an inline link to that record's page; a name
    // said plainly that is one of the page's records (nm: {name, lower case: {id, name}}) is that link too, the first time; a bare
    // record id (“Meeting <id>”) is a link reading that record's name; a figure (“20 years”) is plain words. What an agent
    // left in the text for itself never shows: HTML comments, heading and quote marks, bold and code ticks.
    // kd: {id: what it is}, said in the link's title; tn: {id: tone}, a new or proposed record's link dashed; play: unused
    function linked(p0, s, tn, kd, nm, play) {
      var text = wikiPlain(proseClean(s));
      var parts = text.split(/(\[\[[^\[\]|]{1,80}\|[0-9a-fA-F-]{36}\]\])/);
      var saw = {}; parts.forEach(function (pt) { var l9 = /\|([0-9a-fA-F-]{36})\]\]$/.exec(pt); if (l9) saw[l9[1].toLowerCase()] = true });   // linked already: not again where it is plain
      parts.forEach(function (pt) { var m = /^\[\[([^\[\]|]{1,80})\|([0-9a-fA-F-]{36})\]\]$/.exec(pt);
        if (!m) {
          if (!pt) return;
          var tks = nm ? said(pt, nm, false, saw) : [{ s: pt }];
          tks.forEach(function (k) { if (k.t === "name") proseLink(p0, k.s, k.id, tn, kd); else bareIds(p0, k.s) });
          return;
        }
        proseLink(p0, m[1], m[2], tn, kd);
      });
      return p0;
    }
    function proseLink(p0, name, id, tn, kd) {
      var k = String(id).toLowerCase(), h = recordHref(k), t0 = tn && tn[k], kw = kd && kd[k];
      var a = p0.appendChild(el(h ? "a" : "span", "shell-wl shell-wl-prose" + (t0 === "new" || t0 === "proposed" ? " shell-wl-new" : "")));
      if (h) a.setAttribute("href", h);
      if (kw) { a.setAttribute("data-kind", kw); a.setAttribute("title", kw.charAt(0).toUpperCase() + kw.slice(1)) }
      a.textContent = name;
      return a;
    }
    // a bare record id in a text: a link, named as the record says (as the viewer looking may read it); a kind word before it
    // (“Meeting <id>”) is part of the link and its words until the name is read; no record readable: the kind word, else “record”
    var NAMES_READ = {};
    function bareIds(p0, s) {
      var re = /(?:\b(Meeting|Call|Person|Company|Deal|Topic|Space|Page|Doc|Email|Thread)\s+)?\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b(\s*\(([^()]{1,120})\))?/gi, at = 0, m;
      while ((m = re.exec(s))) {
        if (m.index > at) p0.appendChild(doc.createTextNode(s.slice(at, m.index)));
        var id = m[2].toLowerCase(), told = m[4] ? m[4].trim() : "", h = recordHref(id), a = p0.appendChild(el(h ? "a" : "span", "shell-wl shell-wl-prose"));
        if (h) a.setAttribute("href", h);
        a.textContent = told || String((m[1] && /^(meeting|call)$/i.test(m[1]) ? LABELS_().named_call : LABELS_().named_record) || MARK());
        var alone = m[0] === String(s).trim();
        if (!told && brain && typeof brain.byId === "function") (function (a, id) {
          var q = NAMES_READ[id] || (NAMES_READ[id] = Promise.resolve().then(function () { return brain.byId(id) }).then(function (r) {
            var b = r && r.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (x) { b = null }
            return b && typeof b === "object" ? String(b.name || b.title || "").trim() : "" }, function () { return "" }));
          a.setAttribute("data-named", id);   // the page may be drawn off-screen and copied in before the name comes: the copies too
          q.then(function (nm0) {
            [doc, typeof document !== "undefined" ? document : null].forEach(function (D) { if (D && D.querySelectorAll) Array.prototype.forEach.call(D.querySelectorAll('[data-named="' + id + '"]'), named1) });
            named1(a);
            function named1(x) {   // a table's cell that holds only an id the viewer may not read says nothing, never a link that opens nothing
              var td = x.parentNode && x.parentNode.parentNode;
              x.setAttribute("data-known", "on");
              if (nm0) x.textContent = nm0;
              else if (alone && td && /shell-cell-prose/.test(x.parentNode.className)) { td.className = (td.className + " shell-grid-blank").trim(); x.parentNode.textContent = "" }
            } });
        })(a, id);
        at = re.lastIndex;
      }
      if (at < s.length) p0.appendChild(doc.createTextNode(s.slice(at)));
    }
    // ── an article's body: rows as prose, Contents over the same rows, a change table naming parts ──
    // rows smallest first by a field holding a number (order); a row with none goes last; ties keep their place
    function byOrder(rs, f) {
      if (typeof f !== "string" || !/^[a-z_]{1,30}$/.test(f)) return rs;
      var num = function (r) { var x = parseFloat(String(val(r[f]))); return isFinite(x) ? x : Infinity };
      return rs.map(function (r, i) { return { r: r, i: i } }).sort(function (a, b) { var x = num(a.r), y = num(b.r); return x === y ? a.i - b.i : x < y ? -1 : 1 }).map(function (o) { return o.r });
    }
    function partDepth(r) { return Math.max(1, Math.min(6, parseInt(String(val(r.depth) || "1"), 10) || 1)) }
    // Text's items: each row a heading (h2, h3 deeper) whose id is shell-s-<anchor> (where Contents goes), then its text drawn
    // as a Text of its own (markdown, links, red links, [n]); a row with no heading is its text alone
    function isParts(rs) { return Array.isArray(rs) && rs.length > 0 && rs.every(function (r) { return isObj(r) && ANCHOR.test(String(val(r.anchor) || "")) && (has(val(r.title)) || has(val(r.text))) }) }
    function articleBody(p) {
      var rs = byOrder(rows(p.items) || [], val(p.order_by)).filter(function (r) { return has(val(r.title)) || has(val(r.text)) });
      var b = el("div", rs.length ? "shell-article-body" : "shell-empty");
      if (!rs.length) { if ("empty" in p && val(p.empty) === "") { b.className = "shell-empty-quiet"; return b } put(b, "p", "", "empty" in p ? val(p.empty) : undefined); return b }   // empty "": a quiet nothing, never a “—”
      rs.forEach(function (r) {
        if (has(val(r.title))) {
          var h = put(b, partDepth(r) > 1 ? "h3" : "h2", "shell-article-head", String(val(r.title))), anc = String(val(r.anchor) || "");
          if (ANCHOR.test(anc)) h.id = "shell-s-" + anc;
        }
        if (has(val(r.text))) b.appendChild(node({ c: "text", p: { value: val(r.text), cite: p.cite, cites: p.cites, uncited: p.uncited, create: p.create, create_link: p.create_link } }));
      });
      return b;
    }
    // Contents' rows: those with a title, in order_by's order, numbered by place when number is on (1, 2, 3, 3.1), and a last
    // entry (tail, label=anchor) to a part that is no row (References=refs)
    function contentsRows(p) {
      var cr = byOrder((rows(p.items) || []).filter(function (r) { return has(val(r.title)) }), val(p.order_by));
      var tl = /^([^=|]{1,40})=([a-z][a-z0-9-]{0,40})$/.exec(String(val(p.tail) || ""));
      if (tl && cr.length) cr = cr.concat([{ title: tl[1], anchor: tl[2], depth: String(Math.min.apply(null, cr.map(partDepth))) }]);
      if (p.number !== "on" || !cr.length) return cr;
      var top = Math.min.apply(null, cr.map(partDepth)), at = [];
      return cr.map(function (r) {
        if (has(val(r.n))) return r;
        var d = partDepth(r) - top; at.length = d + 1; for (var i = 0; i < d; i++) at[i] = at[i] || 1; at[d] = (at[d] || 0) + 1;
        return Object.assign({}, r, { n: at.join(".") });
      });
    }
    // a thread's table look: when, who, which part, why; a row names its part by id (what), looked up
    // in parts; a part no longer there says the Shell's part_gone, a row about the whole record says whole
    function changeTable(ts, p) {
      var heads = String(val(p.heads) || "").split("|"), named = {}, gone = (WORDS().SENTENCES || {}).part_gone;
      (rows(p.parts) || []).forEach(function (r) { if (has(val(r.key)) && has(val(r.title))) named[String(val(r.key)).toLowerCase()] = String(val(r.title)) });
      var box = el("div", "shell-table-box"), t = box.appendChild(el("table", "shell-table shell-changes"));
      if (heads.some(has)) { var hr = t.appendChild(el("thead", "")).appendChild(el("tr", "")); [0, 1, 2, 3].forEach(function (i) { var th = hr.appendChild(el("th", "")); th.textContent = has(heads[i]) ? heads[i] : ""; th.setAttribute("scope", "col") }) }
      var tb = t.appendChild(el("tbody", ""));
      ts.forEach(function (r) {
        var tr = tb.appendChild(el("tr", "")), w = String(val(r.who) || ""), wd = WHEN.parse(w) ? ((WHEN.day(w) || "") + " " + (WHEN.time(w) || "")).trim() : "";
        var tm = put(tr, "td", "shell-changes-when", wd || undefined); if (wd) tm.setAttribute("data-at", w.trim());
        put(tr, "td", "shell-changes-who", has(val(r.source)) ? String(val(r.source)) : undefined);
        var what = String(val(r.what) || "").trim(), part = has(val(r.part)) ? String(val(r.part))
          : !what ? (has(val(p.whole)) ? String(val(p.whole)) : undefined)
          : named[what.toLowerCase()] || (UUID.test(what) ? gone : what);
        put(tr, "td", "shell-changes-part" + (what && !has(val(r.part)) && !named[what.toLowerCase()] && UUID.test(what) ? " shell-changes-gone" : ""), part);
        put(tr, "td", "shell-changes-why", has(val(r.text)) ? String(val(r.text)) : undefined);
      });
      return box;
    }
    function node(n) {   // each block draws in its own catch: a block that throws stands as one line, the rest of the page draws
      if (isObj(n) && n.c === "shell_cant") return cant();
      try { return node0(n) } catch (err) { if (typeof console !== "undefined" && console.warn) console.warn("shell: a block could not be drawn", n && n.c, err); return cant() }
    }
    function cant() { var x = el("p", "shell-cant"); x.textContent = (LABELS_() || {}).cant_show || "This part can\u2019t be shown."; return x }
    function firstTab(p) {
      return has(val(p.first_among)) && String(val(p.first_among)).split("|").indexOf(String(val(p.first_when))) >= 0;
    }
    function node0(n) {
      var p = n.p || {}, e;
      if (n.c === "frame") {
        // look article: a serif title over a thin rule, serif section heads
        e = el("article", "shell-frame" + (p.look === "article" ? " shell-look-article" : ""));
        var up0 = (rows(p.up) || []).filter(function (r) { return has(val(r.key)) && has(val(r.name)) })[0];   // where it lives: the host's path goes through it
        if (up0) { e.setAttribute("data-up", String(val(up0.key))); e.setAttribute("data-up-name", String(val(up0.name))); if (has(val(up0.kind))) e.setAttribute("data-up-kind", String(val(up0.kind))) }
        var upAll = (rows(p.up) || []).filter(function (r) { return has(val(r.key)) && has(val(r.name)) });
        if (upAll.length > 1) e.setAttribute("data-up-path", JSON.stringify(upAll.map(function (r) { return { key: String(val(r.key)), name: String(val(r.name)) } })));   // a tree: every step up, the top first
        var head = e.appendChild(el("header", "shell-head")), eb = val(p.eyebrow);
        if ("eyebrow" in p) put(head, "p", "shell-eyebrow" + (has(eb) ? typeClass(eb) : ""), eb);   // the record's Type, in its colour
        var tt = firstOf(p.title), trow = "chip_words" in p ? head.appendChild(el("div", "shell-title-row")) : head;
        var ownsHead = (n.kids || []).some(function (k) { return isObj(k) && k.c === "page" });   // a record page: its Page draws the one h1 (head.js), the frame none
        if (!ownsHead) put(trow, "h1", "shell-title", has(tt) ? tt : val(p.alt));   // no title: its alt (a meeting's code)
        var fparts = (rows(p.parts) || []).filter(function (x) { return has(x.label) && typeof x.href === "string" });
        if (fparts.length > 1) {   // a primitive's parts: one switch under the title, the part shown pressed
          var pbar = head.appendChild(el("nav", "shell-parts")); pbar.setAttribute("aria-label", String(tt));
          fparts.forEach(function (x) {
            var h = hereOf(x.href), on = x.on === "on", a = pbar.appendChild(el(h && !on ? "a" : "span", "shell-part" + (on ? " shell-part-on" : "")));
            if (h && !on) a.setAttribute("href", h);
            if (on) a.setAttribute("aria-current", "page");
            a.textContent = String(x.label);
          });
          // more parts than fit: the one shown is scrolled into sight, never cut at the edge
          if (typeof requestAnimationFrame === "function") requestAnimationFrame(function () {
            var onp = pbar.querySelector ? pbar.querySelector(".shell-part-on") : null;
            if (onp && pbar.scrollWidth > pbar.clientWidth) pbar.scrollLeft = Math.max(0, onp.offsetLeft - pbar.offsetLeft - (pbar.clientWidth - onp.offsetWidth) / 2);
          });
        }
        if ("chip_words" in p) {   // a session's state beside its title: waits on you while one of its waits on chip_on is unanswered, else working or idle by its newest fact
          var cdone = {}, cnow = Date.now(), clast = null, con = val(p.chip_on);
          (rows(p.chip_answers) || []).forEach(function (a) { cdone[String(val(a.wait) || "")] = true });
          var copen = (rows(p.chip_waits) || []).filter(function (r) { return has(val(r.id)) && !cdone[String(val(r.id))] && (!has(con) || String(val(r.on)) === String(con)) }).length;
          [p.chip_waits, p.chip_answers, p.chip_seen].forEach(function (x) { (rows(x) || []).forEach(function (r) { var t = sms(r.at); if (t != null && (clast == null || t > clast)) clast = t }) });
          if (copen || clast != null) schip(trow, sstate(copen, clast, false, cnow), val(p.chip_words));
        }
        if (hasValue(val(p.lede))) put(head, "p", "shell-lede", val(p.lede));
        if (has(val(p.add)) && has(val(p.add_ref))) {   // the list's add: at the head's right, a ref for the viewer's agent
          head.className += " shell-head-adds";
          var addB = head.appendChild(refPress(doc, String(val(p.add)), String(val(p.add_ref)), "new", "shell-pri shell-head-add"));
          addB.insertBefore(glyphEl(["M10 4.5v11", "M4.5 10h11"]), addB.firstChild);
        }
        var ftabs = (rows(p.tabs) || []).filter(function (x) { return has(x.label) && typeof x.href === "string" });
        if (ftabs.length) {   // a page's own narrowing: links under its title, the one shown marked
          var fbar = head.appendChild(el("nav", "shell-tabs shell-head-tabs"));
          ftabs.forEach(function (x) {
            var h = hereOf(x.href), a = fbar.appendChild(el(h ? "a" : "span", "shell-tab" + (x.on === "on" ? " shell-tab-on" : "")));
            if (h) a.setAttribute("href", h);
            if (x.on === "on") a.setAttribute("aria-current", "page");
            a.textContent = String(x.label);
            if (has(x.count)) put(a, "span", "shell-count", x.count);
          });
        }
        if ("image" in p) {   // the record's photo or logo: an image when set, else initials; a press changes it
          head.className += " shell-head-with-av";
          var imSq = val(p.image_shape) === "square", imName = String(tt || val(p.alt) || "");
          var avw = head.appendChild(el("div", "shell-head-av"));   // placed at the left by its style
          avw.appendChild(avatarEl(imName, val(p.image), imSq, 88));
          var iw = String(val(p.image_words) || "").split("|"), ifield = String(val(p.image_field) || "");
          if (iw.length >= 8 && /^[a-z_]{1,40}$/.test(ifield) && subject && brain && typeof brain.write === "function") {
            var cb = avw.appendChild(el("button", "shell-av-change")); cb.type = "button"; cb.textContent = iw[0];
            var ib = head.appendChild(el("div", "shell-create-box shell-av-pop")); ib.hidden = true; ib.setAttribute("role", "dialog"); ib.setAttribute("aria-label", iw[1]);
            put(ib, "p", "shell-create-title", iw[1]);
            var if1 = ib.appendChild(el("label", "shell-create-field")); put(if1, "span", "shell-create-label", iw[2]);
            var iu = if1.appendChild(el("input", "shell-fileto-q")); iu.type = "text"; iu.maxLength = 500; iu.placeholder = "https://";
            var if2 = ib.appendChild(el("label", "shell-create-field")); put(if2, "span", "shell-create-label", iw[3]);
            var isrc = if2.appendChild(el("select", "shell-create-select"));
            String(val(p.image_srcs) || "").split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0) { var o = isrc.appendChild(el("option", "")); o.value = x.slice(0, i); o.textContent = x.slice(i + 1) } });
            var ipv = ib.appendChild(el("div", "shell-av-preview")); ipv.appendChild(avatarEl(imName, val(p.image), imSq, 88));
            iu.addEventListener("input", function () { ipv.textContent = ""; ipv.appendChild(avatarEl(imName, iu.value, imSq, 88)) });
            var irow = ib.appendChild(el("div", "shell-edit-row"));
            var irm = irow.appendChild(el("button", "shell-ref-move")); irm.type = "button"; irm.textContent = iw[5]; irm.hidden = !hasValue(val(p.image));
            var icn = irow.appendChild(el("button", "shell-ref-move")); icn.type = "button"; icn.textContent = iw[6];
            var isv = irow.appendChild(el("button", "shell-ref-move shell-ref-move-main")); isv.type = "button"; isv.textContent = iw[7];
            var isaid = ib.appendChild(el("p", "shell-fileto-said")); isaid.hidden = true;
            var iclose = function () { ib.hidden = true; cb.setAttribute("aria-expanded", "false"); isaid.hidden = true };
            cb.setAttribute("aria-expanded", "false");
            cb.addEventListener("click", function () { ib.hidden = !ib.hidden; cb.setAttribute("aria-expanded", ib.hidden ? "false" : "true"); if (!ib.hidden) { iu.value = hasValue(val(p.image)) ? String(val(p.image)) : ""; iu.focus() } });
            icn.addEventListener("click", iclose);
            var iwrite = function (edit, fact) {
              isv.disabled = irm.disabled = true;
              Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(subject)) }).then(function (rec) {
                var ops = [Object.assign({ op: "edit", id: String(subject), rev: rec && rec.rev }, edit)];
                if (fact) ops.push({ op: "fact", node: String(subject), body: fact, source: "Shell" });
                return brain.write(ops);
              }).then(function () { var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location) wv.location.reload() },
                function (err) { isv.disabled = irm.disabled = false; isaid.textContent = notMoved(err); isaid.hidden = false });
            };
            isv.addEventListener("click", function () {
              var u = picUrl(iu.value); if (!u) { iu.focus(); return }
              var st = {}; st[ifield] = u; st[ifield + "_src"] = isrc.value;
              iwrite({ set: st }, { kind: ifield, url: u, src: isrc.value });
            });
            irm.addEventListener("click", function () { var su0 = {}; su0[ifield] = ""; su0[ifield + "_src"] = ""; iwrite({ set: su0 }, { kind: ifield + "_removed" }) });
          }
        }
        WORDS0 = rows(p.words);   // this page's words only: never the last page's
        var stF = "status", stv = firstOf(p.state, function (x, y) { var f = fieldOf(x); if (f !== "status" && worded(f, String(y)) === String(y)) return false; stF = f; return true }), metas = (rows(p.meta) || []).filter(function (m) { return has(val(m.value)) });
        var quietW = val(p.quiet);   // a call gone quiet (view.live.within): no bar, its state says when it last had word, grey
        var barOf = (n.kids || []).filter(function (k) { return k.c === "statebar" })[0], bar0 = barOf && !has(quietW) ? node(barOf) : null;
        if (has(quietW)) stv = String(quietW);
        if (bar0 && !bar0.hidden) { stv = null; if (bar0.shellGoing) metas = [] }   // the bar says where the call is, once
        if (bar0 && bar0.shellPlan) stv = null;
        var stS = Array.isArray(p.state) ? val(p.state.filter(function (x) { return fieldOf(x) === "status" })[0]) : stv;   // the record's own status, whichever entry is drawn
        if (has(stv) && String(stS) === "completed") stv = null;
        if (has(stv) && has(val(p.passed)) && String(val(p.passed_from) || "").split("|").indexOf(String(stv)) >= 0) {   // a call still “scheduled” an hour after its time: it was not recorded
          var pa = Date.parse(String(val(p.ahead) || "")); if (!isNaN(pa) && Date.now() > pa + 3600e3) stv = String(val(p.passed));
        }   // the ordinary end says nothing new
        if (!has(stv)) { var noneWord = (WORDS0 || []).filter(function (x) { return x.field === "status" && x.value === "" && has(x.word) })[0]; if (noneWord) stv = noneWord.word }   // no state: the Type's word for none (a document reads Draft)
        if (has(stv) || metas.length) {   // one quiet line under the title: the state, then the rest
          var ml = head.appendChild(el("p", "shell-head-meta"));
          if (has(stv)) {
            var sv = String(stv), qh = has(quietW), mk = qh ? null : markOf(stF, sv), on = mk === "on", going = !!mk, si = ml.appendChild(el("span", "shell-head-state" + (qh ? " shell-quiet" : "")));
            if (going) si.appendChild(el("span", "shell-state-dot" + (on ? " shell-state-on" : "")));
            put(si, "span", "", qh ? sv : worded(stF, sv));
          }
          var lastM = null, clocked = false;
          metas.forEach(function (m) {
            var mv = val(m.value);
            if (val(m.as) === "span") {   // from one time to this one, as a clock (a call without its length in seconds): 13:36
              var a0 = Date.parse(String(val(m.from) || "")), b0 = Date.parse(String(mv || ""));
              if (clocked || isNaN(a0) || isNaN(b0) || b0 <= a0) return;
              mv = durClock(Math.round((b0 - a0) / 1000)); clocked = true;
            } else if (val(m.as) === "clock" && secs(mv) != null) { mv = durClock(secs(mv)); clocked = true }   // seconds read as a clock: 13:36
            if (val(m.as) === "joined" && lastM) { lastM.textContent += " \u00b7 " + String(worded(val(m.field), mv)); return }   // Google Meet · abc-defg-hij
            lastM = fill(ml.appendChild(el("span", "")), worded(val(m.field), mv));
          });
        }
        var pg = has(val(p.people)) ? peopleOf(brain, val(p.people), val(p.people_args)) : null;
        if (pg) {   // who was in it, chips under the title: asked as the viewer looking; nothing drawn when no one
          var pl = (head.querySelector(".shell-head-meta") || head.appendChild(el("p", "shell-head-meta"))).appendChild(el("span", "shell-head-people"));
          // the records linked to it (people_link): a name that is one of them opens it and reads as the record says (“Example,
          // Ana” is Ana Example); a name with no record stays words, drawn apart
          var pof = has(val(p.people_of)) && UUID.test(String(val(p.people_of))) ? String(val(p.people_of)) : null;
          var plk = !!pof;
          if (pof) e.setAttribute("data-people-of", pof);   // the page's people: its transcript, exchange and cards name them by the same read (personLink)
          Promise.all([pg, peopleByName(brain, pof)]).then(function (both) {
            var names = both[0], by = both[1];
            var drawn = {};
            (names || []).forEach(function (nm) {
              var hit = by[personKey(nm)], href = hit ? recordHref(hit.id) : null;
              if (hit && drawn[hit.id]) return; if (hit) drawn[hit.id] = 1;   // the same person once, however the call spelled them
              var shown = hit ? hit.name : nm, c = pl.appendChild(el(href ? "a" : "span", "shell-person" + (href ? " shell-person-link" : plk ? " shell-person-none" : "")));
              if (href) c.setAttribute("href", href);
              else if (plk && LABELS_().person_unlinked) c.setAttribute("title", LABELS_().person_unlinked);
              put(c, "span", "shell-av shell-av-named " + hue(shown), initials(shown)).setAttribute("aria-hidden", "true");
              put(c, "span", "", shown);
            });
          });
        }
        // the frame places what it holds by what that holds (railed): fields and links in the rail, the rest in main;
        // each keeps its place in the page's order (shell-n<i>) for one column
        var main = e.appendChild(el("div", "shell-main")), rail = e.appendChild(el("div", "shell-rail"));
        // the rail only sits beside main: a page with nothing for one side is all main, one column
        var ks = n.kids || [], split = p.solo !== "on" && ks.some(function (k) { return !railed(k) }) && ks.some(railed);
        if (!split) e.className += " shell-solo";
        if (p.board === "on") e.className += " shell-board-frame";
        // a record page (it holds a Page: the one-row head and its Facts box): main plus a 300 px aside
        var rec = ks.some(function (k) { return isObj(k) && k.c === "page" });
        if (rec) e.className += " shell-record";
        function pressT(k) { return k.c === "table" && k.p && has(k.p.press) && typeof k.p.opens === "string" }
        if (ks.some(function (k) { return k.c === "table" && !pressT(k) || k.c === "concerns" })) e.className += " shell-wide";   // a table gets the frame's full width
        var filings = null, fsecs = [];
        (n.kids || []).forEach(function (k, i) {
          if (k === barOf) { if (bar0) head.appendChild(bar0); return }   // the call's one bar, under its title
          var x = node(k); x.className += " shell-n" + Math.min(i, 19); if (k.c === "section") fsecs.push(x);
          if (k.c === "filing") {   // where it is filed and what it links to: one row of chips under the head, never a card each
            if (!filings) filings = head.appendChild(el("div", "shell-head-filings"));
            filings.appendChild(x); return }
          if (pressT(k)) { x.className += " shell-head-act"; head.appendChild(x); return }   // a drawer's opener: in the head
          if (k.c === "command" && !has((k.p || {}).ask)) { x.className += " shell-head-act"; head.appendChild(x); return }   // a page's own press: in its head
          if ((k.c === "moves" && k.p && k.p.stepper === "on")) { /* the stepper: under the title, the page's width */ }
          else if (k.c === "moves" || k.c === "edit" || k.c === "create" || (k.c === "adopt" && k.p && k.p.bare === "on") || k.c === "rulepress") { x.className += " shell-head-act"; head.appendChild(x); return }   // a press on the record: in the head, beside the title
          var tb2 = k.c === "command" && has((k.p || {}).ask) ? ks.filter(function (k2) { return k2.c === "table" })[0] : null;
          if (tb2) { head.className += " shell-head-start"; head.appendChild(startPress(k.p, tb2.p || {})); return }   // a list's (Start a meeting): one press in its head, its dialog holds the box
          if (k.c === "command" && ks.some(function (k2) { return k2.c === "table" })) { x.className += " shell-head-form"; head.appendChild(x); return }   // a list's (Send bot): in its head, at the right
          if (rec && k.c === "page") { x.className += " shell-record-top"; e.insertBefore(x, main);
            // its Fields (facts marked aside) join the aside at the Page's own place in the page's order (never moved by the Shell)
            var fl = split && typeof x.querySelector === "function" ? x.querySelector(".shell-fields") : null;
            if (fl) { fl.className += " shell-n" + Math.min(i, 19); rail.appendChild(fl) }
            return }   // the head and Facts box: the page's width, over both columns
          (split && railed(k) ? rail : main).appendChild(x);
        });
        if (bar0 && filings && bar0.shellAct) bar0.insertBefore(filings, bar0.shellAct);   // Add to space, in the bar
        // a bar drawn in one of its own sections says the state as its head would: the head's state goes
        var barIn = function (x) { if (!x || x.hidden && !x.shellPlan || /\bshell-frame\b/.test(x.className || "")) return null; if (x.shellBar) return x; for (var k = x.childNodes || [], i = 0; i < k.length; i++) { var b = barIn(k[i]); if (b) return b } return null };   // a plan's bar counts while it reads
        var fbar = !bar0 && ml ? fsecs.map(barIn).filter(Boolean)[0] : null;
        if (fbar && fbar.shellGoing) head.removeChild(ml); else if (fbar && si) { ml.removeChild(si); if (!ml.firstChild) head.removeChild(ml) }
        return e;
      } else if (n.c === "tabs") {   // one page in parts, a press each (a meeting's Prep, Call, Actions); its tabs follow, below
        var solo = (n.kids || []).find(function (t) { return t.c === "tab" && t.p && t.p.solo === "on" && firstTab(t.p) });
        if (solo) return node({c:"section", p:{look:"bare",title:""}, kids:solo.kids});
        e = el("div", "shell-tabset");
      } else if (n.c === "columns") {   // parts side by side, where there is room
        e = el("div", "shell-sides");
        balance(e);
      } else if (n.c === "column") {
        e = el("div", "shell-side" + (p.wide === "on" ? " shell-side-wide" : ""));
      } else if (n.c === "tab") {
        e = el("div", "shell-tab-pane"); e.setAttribute("role", "tabpanel");
        var tcv = val(p.count); if (Array.isArray(tcv)) tcv = tcv.length || null;
        var tbg = has(val(p.badge)) && has(val(p.badge_among)) && String(val(p.badge_among)).split("|").indexOf(String(val(p.badge_when))) >= 0;
        var tfs = firstTab(p);
        e.shellTab = { label: String(val(p.label)), note: has(val(p.note)) ? String(val(p.note)) : "", count: has(tcv) ? String(tcv) : "",
                       badge: tbg ? String(val(p.badge)) : "", first: tfs, drawers: (function () { var ids = []; (function w(k) { if (!isObj(k)) return; if (k.c === "drawer" && k.p) ids.push(String(k.p.id)); (k.kids || []).forEach(w) })(n); return ids })() };
      } else if (n.c === "section") {
        e = el("section", "shell-section" + (p.look === "plain" ? " shell-section-plain" : p.look === "bare" ? " shell-section-bare" : p.look === "note" ? " shell-section-note" : p.look === "compact" ? " shell-section-compact" : ""));
        if (p.look !== "bare") { var st = val(p.title) === "" ? e.appendChild(el("h2", "shell-title shell-title-none")) : put(e, "h2", "shell-title", val(p.title)), scv = val(p.count);   // "": no heading, only its way on
          if (Array.isArray(scv)) scv = scv.length || null;   // a list counts its rows
          if (has(scv)) put(st, "span", "shell-count", scv)   // a board column's count
          if (p.fold === "on" || p.fold === "open") {   // on: folded to its title and count, a press unfolds it; open: the same press, starting open
            var fk = String(subject || "") + "|" + String(val(p.id) || val(p.title)), fm = FOLD_MEMORY[fk], fo = fm ? fm === "open" : p.fold === "open";   // the viewer's last press on this page's section wins over the start, however the page is drawn again
            if (!fo) e.className += " shell-folded"; st.setAttribute("role", "button"); st.tabIndex = 0; st.setAttribute("aria-expanded", fo ? "true" : "false"); if (fm) e.setAttribute("data-chose", fm);
            (function (sec, h, fk) { var tg = function () { var on = /shell-folded/.test(sec.className); sec.className = on ? sec.className.replace(/ shell-folded\b/, "") : sec.className + " shell-folded"; h.setAttribute("aria-expanded", on ? "true" : "false"); sec.setAttribute("data-chose", on ? "open" : "folded"); FOLD_MEMORY[fk] = on ? "open" : "folded" };   // the viewer's choice: every redraw keeps it
              h.addEventListener("click", tg); h.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); tg() } }) })(e, st, fk) }
          var mh = hereOf(val(p.more_href)) || (/^#[a-z][a-z0-9-]{0,40}$/.test(String(val(p.more_href) || "")) ? String(val(p.more_href)) : null); if (mh && subject) mh = mh.replace("{id}", encodeURIComponent(String(subject)));   // {id}: this record (a meeting's own actions); a link at the title's right to the whole list
          if (mh && has(val(p.more))) { var ma = st.appendChild(el("a", "shell-section-more")); ma.setAttribute("href", mh); ma.textContent = String(val(p.more));
            if (mh.charAt(0) === "#") ma.addEventListener("click", function (ev) { var d0 = ma.ownerDocument, to = d0 && d0.getElementById("shell-s-" + mh.slice(1)); if (!to) return;   // this page's section: open it where it is
              if (ev && ev.preventDefault) ev.preventDefault(); to.className = to.className.replace(/ shell-folded\b/, "") + (/shell-phone-open/.test(to.className) ? "" : " shell-phone-open"); var tob = to.querySelector && to.querySelector(".shell-phone-press"); if (tob) tob.setAttribute("aria-expanded", "true");
              if (to.scrollIntoView) to.scrollIntoView({ block: "start" }) }) } }
        if (typeof val(p.id) === "string" && ANCHOR.test(val(p.id))) e.id = "shell-s-" + val(p.id);   // its anchor (more_href “#<id>”)
      } else if (n.c === "addfact") {   // a line added in place, as the viewer
        e = el("div", "shell-addfact");
        var ab = e.appendChild(el("button", "shell-ref-move")); ab.type = "button"; ab.textContent = String(val(p.label));
        var af = e.appendChild(el("div", "shell-edit-row")); af.hidden = true;
        var ai = af.appendChild(el("input", "shell-fileto-q")); ai.type = "text"; ai.maxLength = 300; if (has(val(p.placeholder))) ai.placeholder = String(val(p.placeholder)); ai.setAttribute("aria-label", String(val(p.label)));
        var ac = af.appendChild(el("button", "shell-ref-move")); ac.type = "button"; ac.textContent = String(val(p.cancel));
        var as0 = af.appendChild(el("button", "shell-ref-move shell-ref-move-main")); as0.type = "button"; as0.textContent = String(val(p.save));
        var akind = String(val(p.kind) || "");
        var anode = String(val(p.node) || "");
        if (!subject || !brain || typeof brain.write !== "function" || !(anode ? /^[A-Z][A-Za-z]{0,40}$/.test(anode) : /^[a-z_]{1,40}$/.test(akind))) ab.disabled = true;
        ab.addEventListener("click", function () { af.hidden = false; ab.hidden = true; ai.focus() });
        ac.addEventListener("click", function () { ai.value = ""; af.hidden = true; ab.hidden = false });
        as0.addEventListener("click", function () { var t = String(ai.value || "").trim(); if (!t) { ai.focus(); return } as0.disabled = true;
          (anode ? writeAbout(anode, t) : brain.write([{ op: "fact", node: String(subject), body: { kind: akind, text: t }, source: "Shell" }])).then(function () {
            if (typeof brain.fresh === "function") brain.fresh(); var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location) wv.location.reload() },
            function (err) { as0.disabled = false; put(e, "span", "shell-ref-said", notMoved(err)) }) });
      } else if (n.c === "rulepress") {   // a rule's presses on its page (keep, drop, turn off, turn back on); the practice goes one version on, as the keep_rule tool does
        var rv = String(val(p.value) || ""), rmove = String(val(p.move) || "");
        if (!/^(in_use|off)$/.test(rv) || String(val(p.only) || "") !== String(val(p.current) || "") || !/^[a-z_]{1,20}$/.test(rmove) || !subject || !brain || typeof brain.write !== "function" || typeof brain.byId !== "function") e = el("span", "shell-empty");
        else {
          e = el("div", "shell-moves");
          var rb = e.appendChild(el("button", "shell-ref-move")); rb.type = "button"; rb.textContent = String(val(p.label));
          var rbody = function (r) { var b = r && r.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (x) { b = {} } } return b || {} };
          rb.addEventListener("click", function () {
            rb.disabled = true; var rule;
            Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(subject)) }).then(function (rec) {
              rule = rec; if (!rec || rbody(rec).state !== String(val(p.only))) throw new Error("stale");
              var outs = (rec.links || []).filter(function (l) { return l && l.dir === "out" && Number(l.kind) === 103 && l.readable !== false }).map(function (l) { return l.id });
              return Promise.all(outs.map(function (id) { return brain.byId(id) }));
            }).then(function (ps) {
              var pr = (ps || []).filter(function (r) { return r && rbody(r).kind === "JobPractice" })[0];
              if (!pr) throw new Error("no_practice");
              var m0 = /^v(\d{1,6})$/.exec(String(rbody(pr).version || "")), v1 = "v" + ((m0 ? +m0[1] : 0) + 1), what = String(val(p.text) || rbody(rule).text || "");
              return brain.write([{ op: "edit", id: String(subject), rev: rule.rev, set: { state: rv } },
                                  { op: "edit", id: pr.id, rev: pr.rev, set: { version: v1, last_change: what } },
                                  { op: "fact", node: pr.id, body: { kind: "changed", what: what, move: rmove, why: "pressed on the rule's page", where: "page", version: v1 }, source: "Shell" },
                                  { op: "fact", node: String(subject), body: { kind: "changed", what: what, move: rmove, why: "pressed on the rule's page", where: "page", version: v1 }, source: "Shell" }]);
            }).then(function () {
              var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload();
            }, function (err) { rb.disabled = false; var m = String((err && err.message) || "");   // a stale press: someone changed it since it was read
              rb.textContent = (/stale|409|revision/.test(m) && has(val(p.stale))) ? String(val(p.stale)) : notMoved(err) });
          });
        }
      } else if (n.c === "suggest") {   // edits the agent suggests from a call where a reader misread the page; Accept, Edit first, Dismiss
        e = el("div", "shell-suggest");
        var sw = String(val(p.words) || "").split("|"), sfield = String(val(p.field) || ""), sdone = {};
        (rows(p.taken) || []).forEach(function (r) { if (has(val(r.key))) sdone[String(val(r.key))] = true });
        var sx = (rows(p.items) || []).filter(function (r) { return has(val(r.old)) && has(val(r.new)) && !sdone[String(val(r.src) || "") + "|" + String(val(r.at) || "") + "|" + String(val(r.old))] });
        if (!sx.length) put(e, "p", "shell-empty", val(p.empty));
        var swrite = function (r, nw, box, how) {
          var key = String(val(r.src) || "") + "|" + String(val(r.at) || "") + "|" + String(val(r.old));
          Array.prototype.forEach.call(box.querySelectorAll("button, textarea"), function (b) { b.disabled = true });
          Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(subject)) }).then(function (rec) {
            var b0 = rec && rec.body; if (typeof b0 === "string") { try { b0 = JSON.parse(b0) } catch (x) { b0 = {} } } var before = String((b0 || {})[sfield] || "");
            var ops = [{ op: "fact", node: String(subject), body: { kind: "taken", of: key, what: how }, source: "Shell" }];
            if (how !== "skip") ops.unshift({ op: "edit", id: String(subject), rev: rec && rec.rev, patch: [{ path: [sfield], old: String(val(r.old)), new: nw }] },
                                            { op: "fact", node: String(subject), body: { kind: "edited", why: String(sw[6] || "") + ": " + String(val(r.why) || nw).slice(0, 200), field: sfield, prev: before }, source: "Shell" });
            return brain.write(ops);
          }).then(function () { var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location) wv.location.reload() },
            function (err) { Array.prototype.forEach.call(box.querySelectorAll("button, textarea"), function (b) { b.disabled = false }); put(box, "p", "shell-ref-said", sw[7] || notMoved(err)) });
        };
        sx.forEach(function (r) {
          var c = e.appendChild(el("section", "shell-suggest-card"));
          if (has(val(r.quote))) {   // what was said, by whom, at which moment of which call
            var q = c.appendChild(el("blockquote", "shell-suggest-quote")); q.textContent = String(val(r.quote));   // its quote marks are the stylesheet's (no literal on the screen)
            var qm = c.appendChild(el("p", "shell-suggest-from")), qh = has(val(r.src)) ? hrefOf(brain, val(r.src)) : null;
            if (has(val(r.who))) qm.appendChild(doc.createTextNode(String(val(r.who)) + " · "));
            var qa = qm.appendChild(el(qh ? "a" : "span", "")); if (qh) qa.setAttribute("href", qh + (secs(val(r.at)) != null ? (qh.indexOf("?") < 0 ? "?" : "&") + "at=" + secs(val(r.at)) : ""));
            qa.textContent = String(val(r.call) || "") + (secs(val(r.at)) != null ? " · " + clock(secs(val(r.at))) : "");
          }
          if (has(val(r.why))) put(c, "p", "shell-suggest-why", val(r.why));
          var df = c.appendChild(el("p", "shell-suggest-diff"));
          put(df, "del", "", val(r.old)); put(df, "ins", "", val(r.new));   // the gap between them is the stylesheet's
          var ta = c.appendChild(el("textarea", "shell-fileto-q shell-suggest-edit")); ta.hidden = true; ta.value = String(val(r.new)); ta.maxLength = 2000; ta.setAttribute("aria-label", sw[1] || "");
          var row = c.appendChild(el("div", "shell-edit-row"));
          var ba = row.appendChild(el("button", "shell-ref-move shell-ref-move-main")); ba.type = "button"; ba.textContent = sw[0] || MISSING;
          var be = row.appendChild(el("button", "shell-ref-move")); be.type = "button"; be.textContent = sw[1] || MISSING;
          var bd = row.appendChild(el("button", "shell-ref-move")); bd.type = "button"; bd.textContent = sw[2] || MISSING;
          if (!subject || !brain || typeof brain.write !== "function" || !/^[a-z_]{1,40}$/.test(sfield)) { ba.disabled = be.disabled = bd.disabled = true }
          ba.addEventListener("click", function () { swrite(r, ta.hidden ? String(val(r.new)) : String(ta.value || "").trim() || String(val(r.new)), c, ta.hidden ? "accepted" : "edited") });
          be.addEventListener("click", function () { ta.hidden = false; df.hidden = true; be.hidden = true; ba.textContent = sw[3] || ba.textContent; ta.focus() });
          bd.addEventListener("click", function () { swrite(r, "", c, "skip") });
        });
      } else if (n.c === "job") {   // ask the viewer's agent (Research this company): an AgentJob About this record, as the viewer
        // Every press says what happened to its request: the line under it is read from the newest job About this record
        // with this title, live while it waits or runs, so a reload shows that request, never a fresh button.
        e = el("div", "shell-job");
        var jb = e.appendChild(el("button", "shell-ref-move")); jb.type = "button"; jb.textContent = String(val(p.label));
        var jsaid = e.appendChild(el("div", "shell-ask")); jsaid.hidden = true;
        var jnm = String(val(p.name) || ""), jfill = function (t) { return String(t || "").split("{name}").join(jnm) };
        var JW = WORDS().SENTENCES || {}, jw = function (k, o) { return String(JW[k] || "").replace(/\{(\w+)\}/g, function (_, x) { return o && o[x] !== undefined ? String(o[x]) : "" }) };
        var jtitle = jfill(val(p.title)).slice(0, 200), jkind = String(val(p.kind) || ""), jtimer = null, jturn = 0;
        var jok = !!subject && !!brain && typeof brain.write === "function" && /^[A-Z][A-Za-z]{0,40}$/.test(jkind);
        if (!jok) jb.disabled = true;
        var jshow = function (st) {   // st: {state, what, why, todo, job, busy}; busy keeps the button off while the request is out
          jsaid.textContent = ""; jsaid.hidden = !st; jsaid.className = "shell-ask" + (st ? " shell-ask-" + st.state : "");
          if (!st) { jb.disabled = !jok; return }
          var ln = jsaid.appendChild(el("div", "shell-ask-line"));
          ln.appendChild(el("span", "shell-ask-dot")); put(ln, "span", "shell-ask-what", st.what);
          if (st.why) put(ln, "span", "shell-ask-why", "\u00B7 " + st.why);
          if (st.todo) put(jsaid, "div", "shell-ask-do", st.todo);
          var jh = st.job ? hrefOf(brain, st.job) : null;
          if (jh) { var ja = jsaid.appendChild(el("a", "shell-ask-job")); ja.href = jh; ja.textContent = jw("press_job") }
          jb.disabled = !jok || !!st.busy;
          if (st.again) jb.textContent = st.again;
        };
        var jmins = function (at) { var t = Date.parse(at); return isFinite(t) ? Math.max(0, Math.floor((Date.now() - t) / 60000)) : null };
        var jstate = function (rec) {   // the job's own record says where the request is: its stage, when, and its next
          var b = rec && rec.body || {}, at = rec && rec.at, t = at && WHEN.parse(String(at)) ? WHEN.time(String(at)) : "", m = jmins(at);
          if (b.stage === "done") return { state: "done", what: jw("press_done", { t: t }), why: has(b.next) ? String(b.next) : "", job: rec.id };
          if (b.stage === "failed") return { state: "failed", what: jw("press_failed", { t: t }), why: has(b.next) ? jw("press_failed_why", { why: String(b.next) }) : "", job: rec.id, again: jw("press_retry") || null };
          if (b.stage === "claimed") return { state: "running", what: jw("press_running"), why: t ? jw("press_running_why", { t: t }) : "", job: rec.id, busy: true };
          if (m !== null && m >= 10) return { state: "stuck", what: jw("press_stuck", { n: m }), why: jw("press_stuck_why"), todo: jw("press_stuck_do"), job: rec.id, busy: true };
          return { state: "queued", what: jw("press_queued", { t: t }), why: has(val(p.done)) ? String(val(p.done)) : jw("press_queued_why"), job: rec.id, busy: true };   // the page's own words: Asked your agent
        };
        var jread = function () {   // the newest such job; again every 15 s while it waits or runs and the part is on the page
          if (!jok || typeof brain.find !== "function") return Promise.resolve(null);
          var mine = ++jturn; clearTimeout(jtimer);
          return brain.find({ kind: jkind, lim: 1, order: "seq", desc: true, where: { all: [{ path: "record.about", op: "eq", value: String(subject) }, { path: "record.title", op: "eq", value: jtitle }] } })
            .then(function (a) {
              if (mine !== jturn) return;
              var rec = a && a.results && a.results[0];
              if (!rec) return;
              var st = jstate(rec); jshow(st);
              if (st.busy) jnext(st, rec);
            }, function () {});
        };
        // the next read of a job that waits or runs: 15 s, backing off once it is stuck (60 s past 10 min, 5 min past 30), and none
        // while the tab is hidden (the read comes back when it is shown again) or the part has left the page
        var jnext = function (st, rec) {
          var m = jmins(rec && rec.at), wait = m !== null && m >= 30 ? 300000 : m !== null && m >= 10 ? 60000 : 15000;
          var d = typeof document !== "undefined" ? document : null;
          jtimer = setTimeout(function () {
            if (e.isConnected === false || !e.parentNode) return;
            if (d && d.hidden && typeof d.addEventListener === "function") {
              var back = function () { if (d.hidden) return; d.removeEventListener("visibilitychange", back); if (e.isConnected !== false && e.parentNode) jread() };
              d.addEventListener("visibilitychange", back); return;
            }
            jread();
          }, wait);
        };
        jread();
        var JWAIT = brain && brain.pressWait > 0 ? brain.pressWait : 20000;   // a request with no answer in 20 s says so (a test shortens it)
        jb.addEventListener("click", function () {
          if (jb.disabled) return;
          jturn++; clearTimeout(jtimer);
          jshow({ state: "sending", what: jw("press_sending"), busy: true });
          var gone = false, late = setTimeout(function () { gone = true; jshow({ state: "timeout", what: jw("press_timeout"), why: jw("press_timeout_why", { s: JWAIT / 1000 }), todo: jw("press_timeout_do"), again: jw("press_retry") || null }) }, JWAIT);
          // the job is the viewer's own, About the record, never filed in a collection: a viewer who may not write to the collection would
          // have the whole write refused; agents find it by kind and its About link
          var jops = [{ op: "node", as: "j", body: { kind: jkind, title: jtitle, role: String(val(p.role)), how: jfill(val(p.how)), about: String(subject), stage: "waiting" } },
                      { op: "link", src: "j", dst: String(subject), kind: 103 }];
          Promise.resolve().then(function () { return brain.write(jops) }).then(function (res) {
            clearTimeout(late); if (gone) return;
            var r0 = res && res.results && res.results[0], id = r0 && (r0.id || r0.node) ? String(r0.id || r0.node) : null;
            var rec = { id: id, body: { stage: "waiting" }, at: new Date().toISOString() };
            jshow(jstate(rec));
            jread();   // then the job's own record, live
          }, function (err) {
            clearTimeout(late); if (gone) return;
            var m = String(err && err.message || ""), no = /^40[13]$|refus|may not|not allowed|cannot|can't/i.test(m);
            jshow(no ? { state: "refused", what: jw("press_refused"), why: m && !/^\d+$/.test(m) ? m : jw("press_refused_why"), todo: jw("press_refused_do") }
                     : { state: "failed", what: jw("press_notsent"), why: m && !/^\d+$/.test(m) ? m : "", todo: jw("press_timeout_do"), again: jw("press_retry") || null });
          });
        });
      } else if (n.c === "create") {   // a new record made in place, as the viewer, filed in this one
        var ckind = String(val(p.kind) || "");
        var cpk = has(val(p.places_kind)) ? String(val(p.places_kind)) : null;   // on a list: where it goes is picked among the viewer's records of this kind
        if (!/^[A-Z][A-Za-z]{0,40}$/.test(ckind) || (!subject && !cpk) || !brain || typeof brain.write !== "function") e = el("span", "shell-empty");
        else {
          e = el("div", "shell-create");
          var cb0 = e.appendChild(el("button", "shell-ref-move shell-ref-move-main")); cb0.type = "button"; cb0.textContent = String(val(p.label)); cb0.setAttribute("aria-expanded", "false");
          var dlg = e.appendChild(el("div", "shell-create-box")); dlg.hidden = true; dlg.setAttribute("role", "dialog"); dlg.setAttribute("aria-label", String(val(p.title)));
          put(dlg, "p", "shell-create-title", val(p.title));
          var nl = dlg.appendChild(el("label", "shell-create-field")); put(nl, "span", "shell-create-label", val(p.name_label));
          var cname = nl.appendChild(el("input", "shell-fileto-q")); cname.type = "text"; cname.maxLength = 80;
          if (has(val(p.name_aria))) cname.setAttribute("aria-label", String(val(p.name_aria)));
          // the calls that mention it: a press unfolds them (name · date), and Fill from them, on by default, makes the agent's
          // request part of Create, the viewer's choice up front
          // drawn only when the page names what to look for (found, found_kind): else no hidden, nameless press in the dialog
          var cfound = null, cfb = null, cfls = null, cfill = null;
          if (has(val(p.found)) && has(val(p.found_kind))) {
            cfound = dlg.appendChild(el("div", "shell-create-found")); cfound.hidden = true;
            cfb = cfound.appendChild(el("button", "shell-create-found-b")); cfb.type = "button"; cfb.setAttribute("aria-expanded", "false");
            if (has(LABELS_().create_found)) cfb.setAttribute("aria-label", String(LABELS_().create_found));
            if (has(val(p.fill_label))) { var cfl = cfound.appendChild(el("label", "shell-create-fill")); cfill = cfl.appendChild(el("input", "")); cfill.type = "checkbox"; cfill.checked = true; put(cfl, "span", "", val(p.fill_label)) }
            cfls = cfound.appendChild(el("ul", "shell-create-calls")); cfls.hidden = true;
            cfb.addEventListener("click", function () { cfls.hidden = !cfls.hidden; cfb.setAttribute("aria-expanded", cfls.hidden ? "false" : "true") });
          }
          var cfrom = "blank", cmeet = null, cms = (rows(p.meetings) || []).filter(function (r) { return has(val(r.key)) && has(val(r.name)) });
          var copts = []; String(val(p.options) || "").split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0) copts.push([x.slice(0, i), x.slice(i + 1)]) });
          if (!cms.length) copts = copts.filter(function (o) { return o[0] !== "meeting" });   // no meeting to start from: no such choice
          if (copts.length < 2) copts = [];   // one way to start is no choice
          if (copts.length) {
            var fl = dlg.appendChild(el("div", "shell-create-field")); put(fl, "span", "shell-create-label", val(p.from_label));
            var seg = fl.appendChild(el("div", "shell-seg")), msel = null;
            copts.forEach(function (o) {
              var b = seg.appendChild(el("button", "shell-seg-b")); b.type = "button"; b.textContent = o[1]; b.setAttribute("aria-pressed", o[0] === cfrom ? "true" : "false");
              b.addEventListener("click", function () { cfrom = o[0]; Array.prototype.slice.call(seg.children).forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false") }); if (msel) msel.hidden = cfrom !== "meeting" });
            });
            if (cms.length) {
              msel = fl.appendChild(el("select", "shell-create-select")); msel.hidden = true;
              cms.forEach(function (r) { var op = msel.appendChild(el("option", "")); op.value = String(val(r.key)); op.textContent = String(val(r.name)) });
            }
          }
          var cplace = null;   // the picked place, on a list
          var cstage = null, ccall = null;   // on a list: its stage and the call it came from, picked
          if (has(val(p.stages)) && has(val(p.stage_label))) {
            var sl = dlg.appendChild(el("label", "shell-create-field")); put(sl, "span", "shell-create-label", val(p.stage_label));
            cstage = sl.appendChild(el("select", "shell-create-select"));
            String(val(p.stages)).split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0) { var o = cstage.appendChild(el("option", "")); o.value = x.slice(0, i); o.textContent = x.slice(i + 1) } });
          }
          if (has(val(p.calls)) && has(val(p.calls_label)) && typeof brain.ofType === "function") {
            var kl = dlg.appendChild(el("label", "shell-create-field")); put(kl, "span", "shell-create-label", val(p.calls_label));
            ccall = kl.appendChild(el("select", "shell-create-select"));
            var k0 = ccall.appendChild(el("option", "")); k0.value = ""; k0.textContent = String(val(p.calls_none) || MISSING);
            brain.ofType(String(val(p.calls)), null, "-started_at").then(function (o) {
              ((o && o.recs) || []).slice(0, 30).forEach(function (r) { var b = {}; try { b = typeof r.body === "string" ? JSON.parse(r.body) : r.body || {} } catch (x) {}
                if (!has(b.title)) return; var op = ccall.appendChild(el("option", "")); op.value = String(r.id); op.textContent = String(b.title) + (WHEN.parse(String(b.started_at || "")) ? " \u00B7 " + WHEN.day(String(b.started_at)) : "") }) }, function () {});
          }
          if (has(val(p.goes_label))) {
            var gl = dlg.appendChild(el("div", "shell-create-field")); put(gl, "span", "shell-create-label", val(p.goes_label));
            var gp = gl.appendChild(el("p", "shell-create-place"));
            if (cpk && !subject) {
              cplace = gp.appendChild(el("select", "shell-create-select")); cplace.setAttribute("aria-label", String(val(p.goes_label)));
              if (has(val(p.place_none))) { var opn = cplace.appendChild(el("option", "")); opn.value = ""; opn.textContent = String(val(p.place_none)) }
              if (typeof brain.ofType === "function") brain.ofType(cpk).then(function (o) {
                var seenP = {}, picks = [];   // A to Z, each name once
                ((o && o.recs) || []).forEach(function (r) { var b = {}; try { b = typeof r.body === "string" ? JSON.parse(r.body) : r.body || {} } catch (x) {}
                  if (!has(b.name)) return; var k = String(b.name).trim().toLowerCase(); if (seenP[k]) return; seenP[k] = true; picks.push([String(r.id), String(b.name).trim()]) });
                picks.sort(function (a, b) { return a[1].localeCompare(b[1], undefined, { sensitivity: "base" }) });
                picks.forEach(function (x) { var op = cplace.appendChild(el("option", "")); op.value = x[0]; op.textContent = x[1] });
                if (has(val(p.place_search)) && picks.length > 8) {   // a long pick: a find field over it
                  var fq = el("input", "shell-fileto-q shell-create-find"); fq.type = "search"; fq.placeholder = String(val(p.place_search)); fq.setAttribute("aria-label", String(val(p.place_search)));
                  cplace.parentNode.insertBefore(fq, cplace);
                  fq.addEventListener("input", function () { var q = String(fq.value || "").trim().toLowerCase(), first = null;
                    Array.prototype.forEach.call(cplace.options, function (op) { var hit = !op.value || !q || op.textContent.toLowerCase().indexOf(q) >= 0; op.hidden = !hit; if (hit && op.value && !first) first = op });
                    if (q && first) cplace.value = first.value });
                }
                if (!cplace.options.length || (cplace.options.length === 1 && !cplace.options[0].value && !has(val(p.place_none)) && !has(val(p.place_field)))) cgo.disabled = true;
              }, function () { cgo.disabled = true });
            } else put(gp, "strong", "", val(p.place));
            if (has(val(p.place_hint))) put(gp, "span", "shell-create-hint", val(p.place_hint));
          }
          var crow = dlg.appendChild(el("div", "shell-edit-row"));
          var ccan = crow.appendChild(el("button", "shell-ref-move")); ccan.type = "button"; ccan.textContent = String(val(p.cancel));
          var cgo = crow.appendChild(el("button", "shell-ref-move shell-ref-move-main")); cgo.type = "button"; cgo.textContent = String(val(p.create));
          var csaid = dlg.appendChild(el("p", "shell-fileto-said")); csaid.hidden = true;
          var cmatch = 0, ctimer = null, cturn = 0;
          cname.addEventListener("input", function () {   // the calls that already mention it, as the viewer types (search's own read)
            clearTimeout(ctimer); var q = String(cname.value || "").trim(), my = ++cturn;
            if (q.length < 3 || typeof brain.search !== "function" || !cfound) { cmatch = 0; if (cfound) cfound.hidden = true; return }
            ctimer = setTimeout(function () { brain.search(q, [String(val(p.found_kind) || "")].filter(has)).then(function (rs) { if (my !== cturn) return;
              cmatch = (rs || []).length; cfb.textContent = String(val(p.found)).replace("{n}", String(cmatch)); cfound.hidden = !cmatch;
              while (cfls.firstChild) cfls.removeChild(cfls.firstChild);
              (rs || []).forEach(function (x) {
                var b = x.body || {}, nm1 = b[String(val(p.found_name) || "")], w1 = b[String(val(p.found_when) || "")], li = cfls.appendChild(el("li", "")), h1 = hrefOf(brain, x.id);
                var a1 = li.appendChild(el(h1 ? "a" : "span", "")); if (h1) { a1.setAttribute("href", h1); a1.setAttribute("target", "_blank") } a1.textContent = has(nm1) ? String(nm1) : MISSING;
                if (has(w1) && WHEN.parse(String(w1))) put(li, "span", "shell-create-hint", WHEN.day(String(w1)));
              }) }, function () {}) }, 350);
          });
          var copen = function (on) { dlg.hidden = !on; cb0.hidden = on; cb0.setAttribute("aria-expanded", on ? "true" : "false"); if (on) cname.focus(); else cb0.focus() };
          cb0.addEventListener("click", function () { copen(true) });
          var cclose = function () { cname.value = ""; if (cfound) cfound.hidden = true; copen(false) };
          ccan.addEventListener("click", cclose);
          dlg.addEventListener("keydown", function (ev) {   // Escape closes it, as Cancel does, and the focus goes back to its press
            if (ev.key !== "Escape" || dlg.hidden || ccan.disabled) return;
            ev.preventDefault(); ev.stopPropagation(); cclose() });
          cgo.addEventListener("click", function () {
            var nm = String(cname.value || "").trim(); if (!nm) { cname.focus(); return }
            cgo.disabled = true; ccan.disabled = true;
            var into = subject ? String(subject) : cplace && cplace.value ? String(cplace.value) : null;
            var pf = /^[a-z_]{1,40}$/.test(String(val(p.place_field) || "")) ? String(val(p.place_field)) : null;   // the pick held in a field (a record's company), none allowed
            if (!into && !pf && !(cplace && has(val(p.place_none)))) { cgo.disabled = false; ccan.disabled = false; return }
            var cbody = { kind: ckind, name: nm };
            if (/^[a-z_]{1,40}$/.test(String(val(p.stage) || ""))) cbody.stage = String(val(p.stage));
            if (cstage && cstage.value) cbody.stage = cstage.value;
            var cfld = /^[a-z_]{1,40}$/.test(String(val(p.calls_field) || "")) ? String(val(p.calls_field)) : null;
            if (ccall && ccall.value && cfld) cbody[cfld] = ccall.value;
            if (pf && into) { cbody[pf] = into; var pnf = String(val(p.place_name_field) || ""); if (/^[a-z_]{1,40}$/.test(pnf) && cplace && cplace.selectedIndex >= 0) cbody[pnf] = cplace.options[cplace.selectedIndex].textContent }
            var plk = /^[0-9]{1,4}$/.test(String(val(p.place_link) || "")) ? Number(val(p.place_link)) : "in";
            var mef = /^[a-z_]{1,40}$/.test(String(val(p.me_field) || "")) ? String(val(p.me_field)) : null;
            var meP = mef && typeof brain.whoami === "function" ? brain.whoami().then(function (who) { var b = who && who.node ? who.node.body : null;   // who made it owns it
              if (typeof b === "string") { try { b = JSON.parse(b) } catch (x) { b = null } } if (b && typeof b.name === "string" && b.name.trim()) cbody[mef] = b.name.trim().slice(0, 120) }, function () {}) : Promise.resolve();
            var ops = [{ op: "node", as: "p", body: cbody }];
            if (into) ops.push({ op: "link", src: "p", dst: into, kind: plk });
            if (ccall && ccall.value) ops.push({ op: "link", src: "p", dst: ccall.value, kind: 103 });   // the call it came from
            if (into && val(p.log) !== "off") ops.push({ op: "fact", node: into, body: { kind: "activity", what: "added", name: nm }, source: "Shell" });
            if (cfrom === "meeting" && msel && msel.value) ops.push({ op: "link", src: "p", dst: String(msel.value), kind: 103 });   // what it starts from
            meP.then(function () { return brain.write(ops) }).then(function (j) {
              var id = j && j.results && j.results[0] && j.results[0].id, h = id ? hrefOf(brain, String(id)) : null;
              var wv = e.ownerDocument && e.ownerDocument.defaultView;
              if (h && wv) wv.location.href = h;
            }, function (err) { cgo.disabled = false; ccan.disabled = false; csaid.textContent = notMoved(err); csaid.hidden = false });
          });
        }
      } else if (n.c === "edit") {   // the viewer edits a field in place; each save says what it was, so Undo puts it back
        var efield = String(val(p.field) || ""), ecur = hasValue(val(p.value)) ? String(val(p.value)) : "";
        if (!/^[a-z_]{1,40}$/.test(efield) || !subject || !brain || typeof brain.write !== "function") e = el("span", "shell-empty");
        else {
          e = el("div", "shell-moves");
          var eb2 = e.appendChild(el("button", "shell-ref-move")); eb2.type = "button"; eb2.textContent = String(val(p.label)); eb2.setAttribute("aria-expanded", "false");
          var enew = (rows(p.history) || [])[0] || {}, ewhat = String(val(enew.what) || ""), eof = val(enew.of);
          var eprev = ewhat === "edited" || !ewhat ? val(enew.prev) : null; eprev = has(eprev) ? String(eprev) : null;
          var esave = function (to, why, btns) {   // written as the viewer, the page read again; a refusal says so
            btns.forEach(function (x) { x.disabled = true });
            Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(subject)) }).then(function (rec) {
              var set = {}; set[efield] = to;
              return brain.write([{ op: "edit", id: String(subject), rev: rec && rec.rev, set: set },
                                  { op: "fact", node: String(subject), body: { kind: "edited", why: why, field: efield, prev: ecur }, source: "Shell" }]);
            }).then(function () { var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
              function (err) { btns.forEach(function (x) { x.disabled = false }); put(e, "span", "shell-ref-said", notMoved(err)) });
          };
          var ub = null;
          if (eprev != null && hasValue(val(p.undo)) && eprev !== ecur) {
            ub = e.appendChild(el("button", "shell-ref-move")); ub.type = "button"; ub.textContent = String(val(p.undo));
            ub.addEventListener("click", function () { esave(eprev, String(val(p.undone) || val(p.why)), [ub, eb2]) });
          } else if (ewhat === "hidden" && has(eof) && hasValue(val(p.undo))) {   // the last change hid a line: Undo shows it again
            ub = e.appendChild(el("button", "shell-ref-move")); ub.type = "button"; ub.textContent = String(val(p.undo));
            ub.addEventListener("click", function () {
              ub.disabled = true;
              touched(brain, subject, val(p.touch), String(eof), [{ op: "fact", node: String(subject), body: { kind: "shown", of: String(eof), why: String(val(p.shown) || val(p.undone) || "") }, source: "Shell" }]).then(function () {
                var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
                function (err) { ub.disabled = false; put(e, "span", "shell-ref-said", notMoved(err)) });
            });
          }
          var ebox = el("div", "shell-edit-box"); ebox.hidden = true;
          var eta = ebox.appendChild(el("textarea", "shell-edit-text")); eta.value = ecur; eta.rows = p.body === "on" ? 24 : 5;
          var erow = ebox.appendChild(el("div", "shell-edit-row"));   // Cancel and Save together, at the right
          var cb2 = erow.appendChild(el("button", "shell-ref-move")); cb2.type = "button"; cb2.textContent = String(val(p.cancel));
          var sb2 = erow.appendChild(el("button", "shell-ref-move shell-ref-move-main")); sb2.type = "button"; sb2.textContent = String(val(p.save));
          var eopen = function (on) {   // the text is edited in its place: the box stands where the summary was, Edit and Undo away meanwhile
            var hd = e.closest && e.closest(".shell-head"), led = hd && hd.querySelector(".shell-lede");
            if (p.body === "on") { var fr = e.closest && e.closest(".shell-frame"); led = fr && fr.querySelector(".shell-text-long, .shell-text-long + *") ? fr.querySelector(".shell-text-long") : null; hd = led ? led.parentNode : hd }   // a doc's text: edited where it is drawn
            if (!ebox.parentNode) { if (led) led.parentNode.insertBefore(ebox, led.nextSibling); else (hd || e).appendChild(ebox) }
            ebox.hidden = !on; if (led) led.hidden = on; e.hidden = on; eb2.setAttribute("aria-expanded", on ? "true" : "false"); if (on) eta.focus() };
          eb2.addEventListener("click", function () { eopen(true) });
          cb2.addEventListener("click", function () { eta.value = ecur; eopen(false) });
          sb2.addEventListener("click", function () { var to = String(eta.value || "").trim(); if (!to || to === ecur) { eopen(false); return } esave(to, String(val(p.why)), [sb2, cb2, eb2]) });
        }
      } else if (n.c === "adopt") {   // an agent's suggestion for a field, and Use it: written as the viewer, the page read again
        var av = val(p.value), afield = String(val(p.field) || "");
        var aonly = val(p.only), abare = p.bare === "on";   // only: drawn while the field says this (Back to draft, on a final one); bare: the press alone, in the head
        if (!hasValue(av) || String(av) === String(val(p.current) || "") || (has(aonly) && String(aonly) !== String(val(p.current) || "")) || !/^[a-z_]{1,40}$/.test(afield) || !subject || !brain || typeof brain.write !== "function") e = el("span", "shell-empty");
        else {
          e = el(abare ? "div" : "p", abare ? "shell-moves" : "shell-adopt");
          if (!abare) { put(e, "span", "shell-adopt-text", val(p.text)); put(e, "strong", "shell-adopt-value", av) }
          var ab = e.appendChild(el("button", "shell-ref-move" + (abare && has(aonly) ? "" : " shell-ref-move-main"))); ab.type = "button"; ab.textContent = String(val(p.label));
          ab.addEventListener("click", function () {
            ab.disabled = true; var set = {}; set[afield] = String(av);
            Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return brain.byId(String(subject)) }).then(function (rec) {
              return brain.write([{ op: "edit", id: String(subject), rev: rec && rec.rev, set: set }]);
            }).then(function () {
              var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload();
            }, function (err) { ab.disabled = false; ab.textContent = notMoved(err) });
          });
        }
      } else if (n.c === "moves" && has(val(p.why)) && has(val(p.stages)) && subject && brain && typeof brain.write === "function") {
        // one Move press: to any other stage, why (required), the call and moment that caused it, as the viewer
        e = movePop(brain, String(subject), String(val(p.why)), String(val(p.stages)), String(val(p.stage) || ""), String(val(p.calls) || ""));
        if (p.stepper === "on") {   // the stepper: every stage, its own marked; another's press opens Move set to it
          var sw0 = el("div", "shell-steps-row"), stcur = String(val(p.stage) || ""), past = true;
          sw0.setAttribute("role", "list");
          String(val(p.stages)).split("|").forEach(function (x) { var i = x.indexOf("="); if (i <= 0) return; var k = x.slice(0, i);
            var b = sw0.appendChild(el("button", "shell-step" + (k === stcur ? " shell-step-now" : past ? " shell-step-past" : ""))); b.type = "button"; b.textContent = x.slice(i + 1);
            b.setAttribute("role", "listitem"); if (k === stcur) { b.setAttribute("aria-current", "step"); b.disabled = true; past = false }
            else b.addEventListener("click", function () { var sel = e.querySelector("select"); if (sel) sel.value = k; var mb = e.querySelector(":scope > button"); if (mb) mb.click() });
          });
          var wrap0 = el("div", "shell-stepper"); wrap0.appendChild(sw0); wrap0.appendChild(e); e = wrap0;
        }
      } else if (n.c === "moves") {   // the record's own moves on its page: a press each, the page read again once it moved
        e = el("div", "shell-moves");
        var mlab = {}; String(val(p.labels) || "").split("|").forEach(function (x) { var kv = x.split("="); if (kv.length === 2 && has(kv[0]) && has(kv[1])) mlab[kv[0]] = kv[1] });
        var mstage = String(val(p.stage) || ""), mkey = String(subject || "");
        if (brain && typeof brain.flow === "function" && typeof brain.move === "function" && mkey) brain.flow(String(val(p.kind))).then(function (flow) {
          if (!flow || !flow.moves) return;
          var mfrom = Object.keys(flow.moves).filter(function (m) { var mv = flow.moves[m]; return (mv.from || []).indexOf(mstage) >= 0 && !mv.act && !mv.approval });
          if (mfrom.some(function (m) { return flow.moves[m].by })) e.appendChild(refPress(doc, LABELS_().ask_agent || MARK(), mkey, "update", "shell-ref-ask"));   // a move only its tool makes (by): the agent's, asked by ref
          mfrom.filter(function (m) { return !flow.moves[m].by }).forEach(function (m, i) {
            var b = e.appendChild(el("button", i ? "shell-ref-move" : "shell-ref-move shell-ref-move-main")); b.type = "button";
            b.textContent = mlab[m] || (m.charAt(0).toUpperCase() + m.slice(1));
            b.addEventListener("click", function () {
              Array.prototype.slice.call(e.querySelectorAll("button")).forEach(function (x) { x.disabled = true });
              brain.move(mkey, m, flow).then(function () {   // moved: the page read again, its stage and history as they now are
                if (typeof brain.fresh === "function") brain.fresh();
                var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
                function (err) { Array.prototype.slice.call(e.querySelectorAll("button")).forEach(function (x) { x.disabled = false }); put(e, "span", "shell-ref-said", notMoved(err)) });
            });
          });
        });
      } else if (n.c === "filing") {   // the quick filing: this record in the viewer's records of a kind, a tick each
        e = el("div", "shell-fileto");
        var fkind = String(val(p.kind) || ""), fitem = String(has(val(p.key)) ? val(p.key) : subject || ""), flk = /^\d{1,4}$/.test(String(val(p.link) || "")) ? Number(val(p.link)) : "in", fname = hasValue(val(p.name)) ? String(val(p.name)) : "";
        var fchips = e.appendChild(el("span", "shell-fileto-chips"));   // what it is filed in now, a chip each with ✕ (Example Ltd ✕ + Link company)
        var fbtn = e.appendChild(el("button", "shell-fileto-btn")); fbtn.type = "button"; fbtn.setAttribute("aria-expanded", "false");
        fbtn.appendChild(el("span", "shell-fileto-plus")).setAttribute("aria-hidden", "true"); put(fbtn, "span", "", val(p.label)); var fcount = fbtn.appendChild(el("span", "shell-count"));
        var fpop = e.appendChild(el("div", "shell-fileto-pop")); fpop.hidden = true;
        var fq = fpop.appendChild(el("input", "shell-fileto-q")); fq.type = "search"; if (hasValue(val(p.placeholder))) fq.setAttribute("placeholder", String(val(p.placeholder)));
        var flist = fpop.appendChild(el("ul", "shell-fileto-list")), fon = {}, fall = [], floaded = null;
        var fnewb = hasValue(val(p.new)) ? fpop.appendChild(el("button", "shell-fileto-new")) : null;
        if (fnewb) { fnewb.type = "button"; fnewb.textContent = String(val(p.new)) }
        if (hasValue(val(p.hint))) put(fpop, "p", "shell-fileto-hint", val(p.hint));
        if (has(val(p.shares_words)) && fpop.insertBefore) {   // what goes along, before the tick: how many lines from public sources, how many from private
          var fgoes = ["shares", "shares_calls", "shares_more", "shares_next", "shares_open", "shares_gaps"].reduce(function (o, k) { return o.concat(rows(p[k]) || []) }, []).filter(function (r) { return has(val(r.text)) });
          { var fsh = el("p", "shell-fileto-shares"); fpop.insertBefore(fsh, fq);
            Promise.all(fgoes.map(sourceOf)).then(function (os) { var pub = os.filter(function (o) { return o.tier === "public" }).length;
              fsh.textContent = String(val(p.shares_words)).split("{public}").join(String(pub)).split("{private}").join(String(os.length - pub)); if (pub < os.length || !os.length) fsh.className += " shell-fileto-shares-private" }) }
        }
        var fsaid = fpop.appendChild(el("p", "shell-fileto-said")); fsaid.hidden = true;
        var fcounted = function () {   // its own kind's only, not the collections it is kept in: drawn as chips, not a count
          fcount.textContent = "";
          while (fchips.firstChild) fchips.removeChild(fchips.firstChild);
          fall.filter(function (s) { return fon[s.id] }).forEach(function (s) {
            var ch = fchips.appendChild(el("span", "shell-chip shell-fileto-chip")), h0 = hrefOf(brain, s.id);
            var nm0 = ch.appendChild(el(h0 ? "a" : "span", "")); if (h0) nm0.setAttribute("href", h0); nm0.textContent = s.name;
            var x = ch.appendChild(el("button", "shell-fileto-x")); x.type = "button"; x.setAttribute("aria-label", (LABELS_().remove || "") + " " + s.name);
            x.addEventListener("click", function () { x.disabled = true; ftoggle(s, false, function (ok) { if (!ok) x.disabled = false; fdraw() }) });
          });
        };
        var ftoggle = function (s, want, then) {   // saved as the viewer; a refusal says so
          fsaid.hidden = true;
          var ops = want ? [{ op: "link", src: fitem, dst: s.id, kind: flk }] : [{ op: "unlink", src: fitem, dst: s.id, kind: flk }];
          if (flk === "in") ops.push(fact(s.id, want ? "added" : "removed", fname));   // a space says what was filed; a plain link says nothing
          brain.write(ops).then(function () { fon[s.id] = want; fcounted(); then(true) },
            function (err) { fsaid.textContent = notMoved(err); fsaid.hidden = false; then(false) });
        };
        var fact = function (id, what, nm) { return { op: "fact", node: id, body: { kind: "activity", what: what, item: fitem, name: nm }, source: "Shell" } };
        var fdraw = function () {
          while (flist.firstChild) flist.removeChild(flist.firstChild);
          var q = String(fq.value || "").toLowerCase();
          fall.filter(function (s) { return !q || s.name.toLowerCase().indexOf(q) >= 0 }).forEach(function (s) {
            var li = flist.appendChild(el("li", "")), lb = li.appendChild(el("label", "shell-fileto-row"));
            var cb = lb.appendChild(el("input", "")); cb.type = "checkbox"; cb.checked = !!fon[s.id];
            put(lb, "span", "", s.name);
            cb.addEventListener("change", function () {   // saved on the tick; a refusal unticks it again
              var want = cb.checked; cb.disabled = true;
              ftoggle(s, want, function (ok) { if (!ok) cb.checked = !want; cb.disabled = false });
            });
          });
        };
        var fload = function () {
          if (floaded) return floaded;
          floaded = Promise.all([brain.ofType(fkind), typeof brain.filedIn === "function" ? brain.filedIn(fitem, flk) : Promise.resolve([])]).then(function (y) {
            fall = ((y[0] && y[0].recs) || []).map(function (r) { var b = {}; try { b = typeof r.body === "string" ? JSON.parse(r.body) : r.body || {} } catch (x) {}
              return { id: String(r.id), name: hasValue(b.name) ? String(b.name) : String(r.id).slice(0, 8) } });
            (y[1] || []).forEach(function (id) { fon[String(id)] = true });
            fall = fall.filter(function (s) { return fon[s.id] }).concat(fall.filter(function (s) { return !fon[s.id] }));   // what it is in first, the rest as the brain lists them
            fcounted(); fdraw();
          }, function () { fsaid.textContent = MISSING; fsaid.hidden = false });
          return floaded;
        };
        if (fitem && brain && typeof brain.ofType === "function" && typeof brain.write === "function") {
          fload();
          fbtn.addEventListener("click", function () { fpop.hidden = !fpop.hidden; fbtn.setAttribute("aria-expanded", fpop.hidden ? "false" : "true"); if (!fpop.hidden && fq.focus) fq.focus() });
          fq.addEventListener("input", fdraw);
          if (fnewb) fnewb.addEventListener("click", function () {   // a new one by the search's text, this record filed in it at once
            var nm = String(fq.value || "").trim(); if (!nm) { if (fq.focus) fq.focus(); return }
            fnewb.disabled = true;
            brain.write([{ op: "node", as: "s", body: { kind: fkind, name: nm } }, { op: "link", src: fitem, dst: "s", kind: flk }].concat(flk === "in" ?
                         [{ op: "fact", node: "s", body: { kind: "activity", what: "created", name: nm }, source: "Shell" }, fact("s", "added", fname)] : []))
              .then(function (j) { var id = j && j.results && j.results[0] && j.results[0].id; if (id) { fall.unshift({ id: String(id), name: nm }); fon[String(id)] = true }
                fq.value = ""; fnewb.disabled = false; fcounted(); fdraw() },
                function (err) { fnewb.disabled = false; fsaid.textContent = notMoved(err); fsaid.hidden = false });
          });
        } else fbtn.disabled = true;
      } else if (n.c === "list") {   // a record's many-valued field, an item a line: numbered or bulleted, each with a box when box is on;
        // split: where an item's title ends and its note begins (split on |); source: the word after which it names where it was learned,
        // drawn as a small pill under it (a link when it is an address); limit: the first this many, the rest behind Show all
        var lv = val(p.items), lis = (Array.isArray(lv) ? lv : has(lv) ? [lv] : []).filter(has).map(String);
        // tags: an item may start “tag: ” (act, dont, know; room, after); only: this tag's items, its tag cut off, or none: the items
        // with no tag of tags; mark: tag|word, a pill on an item so tagged (you|You speak)
        var ltags = has(val(p.tags)) ? String(val(p.tags)).split("|").filter(has) : [], lonly = val(p.only), lmark = has(val(p.mark)) ? String(val(p.mark)).split("|") : null;
        var tagOf = function (s) { var m = /^\s*([a-z]{2,12}):\s*/i.exec(s); return m && (ltags.indexOf(m[1].toLowerCase()) >= 0 || (lmark && lmark[0] === m[1].toLowerCase())) ? [m[1].toLowerCase(), s.slice(m[0].length)] : [null, s] };
        if (has(lonly)) lis = lis.filter(function (s) { var g = tagOf(s)[0]; return lonly === "none" ? !g || (lmark && g === lmark[0]) : g === lonly });
        var lmarks = lis.map(function (s) { return lmark && tagOf(s)[0] === lmark[0] });
        lis = lis.map(function (s) { return tagOf(s)[1] });
        var llook = val(p.look) === "numbered" ? "numbered" : val(p.look) === "tiles" ? "tiles" : "bullets", lsplit = val(p.split), lsrc = val(p.source), llim = Number(val(p.limit)) || 0;
        e = el("div", "shell-list-wrap shell-list-wrap-" + llook);
        if (has(val(p.head))) put(e, "div", "shell-list-head", val(p.head));   // a tile's small heading
        var lol = e.appendChild(el(llook === "numbered" ? "ol" : "ul", "shell-list shell-list-" + llook + (val(p.box) === "on" ? " shell-list-boxed" : "")));
        if (!lis.length) put(e, "p", "shell-empty", val(p.empty));
        lis.forEach(function (s, i) {
          var text = s, note = null, from = null;
          if (has(lsrc)) { var k = text.lastIndexOf(String(lsrc)); if (k >= 0) { from = text.slice(k + String(lsrc).length).trim().replace(/[.,;]+$/, ""); text = text.slice(0, k).trim().replace(/[,;]+$/, "") } }
          if (has(lsplit)) String(lsplit).split("|").filter(has).some(function (sep) { var j = text.indexOf(sep); if (j > 0 && j <= 120) { note = text.slice(j + sep.length).trim(); text = text.slice(0, j).trim(); return true } return false });
          var li = lol.appendChild(el("li", "shell-list-item"));
          if (val(p.box) === "on") { var lb = li.appendChild(el("input", "shell-list-box")); lb.type = "checkbox"; lb.disabled = true; lb.setAttribute("aria-label", text) }
          var lbody = li.appendChild(el("div", "shell-list-body"));
          put(lbody, "span", "shell-list-title", text);
          if (lmarks[i]) put(lbody, "span", "shell-list-mark", lmark[1]);
          if (has(note)) put(lbody, "span", "shell-list-note", note);
          if (has(from)) {
            var lu = /^https?:\/\/\S+$/.test(from), la = lbody.appendChild(el(lu ? "a" : "span", "shell-list-source"));
            la.textContent = from; if (lu) { la.href = from; la.target = "_blank"; la.rel = "noopener noreferrer" }
          }
          li.title = s;   // the whole item on hover; a press opens it in place (the list reads one line an item until then)
          li.addEventListener("click", function (ev) { if (ev && ev.target && ev.target.tagName === "A") return; li.className = /shell-list-open/.test(li.className) ? "shell-list-item" : "shell-list-item shell-list-open" });
          if (llim && i >= llim) li.hidden = true;
        });
        if (llim && lis.length > llim) {
          var lmore = e.appendChild(el("button", "shell-list-more")); lmore.type = "button";
          lmore.textContent = (has(val(p.more)) ? String(val(p.more)) : LABELS_().show_all) + " " + lis.length;
          lmore.addEventListener("click", function () { Array.prototype.forEach.call(lol.children, function (c) { c.hidden = false }); lmore.remove() });
        }
      } else if (n.c === "timeline") {   // one row a lane over a window that holds now; jobs past its edges listed beside the lane
        var tlw = String(val(p.words) || "").split("|"), tlItems = (rows(p.items) || []).map(function (r) {
          return { key: val(r.key), lane: val(r.lane), label: val(r.label), starts: val(r.starts), ends: val(r.ends), crit: val(r.crit), done: val(r.done), off: val(r.off),
                   going: val(r.going), at: val(r.at), short: val(r.short) } });
        var tlUpd = (rows(p.updated) || []).concat(rows(p.also) || []).map(function (r) { return { at: val(r.at) } }), tlStale = val(p.stale), tlAhead = val(p.ahead), tlBehind = val(p.behind);
        var tlOpts = { fold: val(p.fold), top: val(p.top), rows: val(p.rows), slide: val(p.slide) === "on" };
        // zooms: “Next hour=15,75|Today=60,600|Whole plan=0,0”: each a button, its minutes behind and ahead of now; the first is the start
        var tlZooms = String(val(p.zooms) || "").split("|").map(function (z) { var q = z.split("="), mm = String(q[1] || "").split(",");
          return { name: q[0].trim(), behind: mm[0], ahead: mm[1] } }).filter(function (z) { return z.name && z.ahead != null && z.ahead !== "" });
        if (tlZooms.length) { tlBehind = tlZooms[0].behind; tlAhead = tlZooms[0].ahead }
        var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
        var hhmm = function (x) { var d = new Date(x); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2) };   // the reader's own time
        var L = LABELS_(), tlSay = { done: tlw[4] || L.timeline_done, running: tlw[5] || L.timeline_running, late: tlw[3] || L.timeline_late, planned: tlw[6] || L.timeline_planned, waiting: tlw[7] || L.timeline_waiting };
        var at = function (node, x) { node.setAttribute("style", "left:" + x + "%"); return node };
        e = el("div", "shell-timeline");
        var tlQuiet = function (m) { return String(tlw[2] || "Nobody has updated this for {n} min").replace("{n}", m.quiet) };
        var tlStaleEl = put(e, "p", "shell-timeline-stale", ""); tlStaleEl.hidden = true;
        var tlBar = e.appendChild(el("div", "shell-timeline-bartop")), tlZoomEls = [];
        if (tlZooms.length > 1) { var tlZ = tlBar.appendChild(el("div", "shell-timeline-zooms")); tlZ.setAttribute("role", "group");
          tlZooms.forEach(function (z, i) { var bt = put(tlZ, "button", "shell-timeline-zoom", z.name); bt.setAttribute("type", "button"); bt.setAttribute("aria-pressed", i ? "false" : "true"); tlZoomEls.push(bt);
            bt.addEventListener("click", function () { tlBehind = z.behind; tlAhead = z.ahead; tlZoomEls.forEach(function (o) { o.setAttribute("aria-pressed", o === bt ? "true" : "false") }); tlLay() }) }) }
        var tlLegend = tlBar.appendChild(el("ul", "shell-timeline-legend"));
        var tlGrid = e.appendChild(el("div", "shell-timeline-grid")), tlFoot = e.appendChild(el("p", "shell-timeline-untimed")); tlFoot.hidden = true;
        var tlCls = function (x) { return "shell-timeline-bar shell-timeline-" + x.state + (x.crit ? " shell-timeline-crit" : "") + (x.short ? " shell-timeline-dot" : "") + (x.cut ? " shell-timeline-cut" : "") };
        var tlRow = function (x) { return 3 + x.row * 26 };
        var tlWhen = function (x) { return hhmm(x.from) + "–" + (x.live && x.late ? L.timeline_now.toLowerCase() : hhmm(x.to)) };
        var tlTitle = function (x) { return (has(x.who) ? x.who + " · " : "") + x.label + " · " + tlWhen(x) + " · " + tlSay[x.state] + (x.crit ? " · " + L.timeline_crit : "") };
        var tlLine = function (ul, x) { var li = ul.appendChild(el("li", "shell-timeline-item shell-timeline-is-" + x.state + (x.crit ? " shell-timeline-crit-text" : "")));   // a listed job: its mark, when, its words; all on hover
          li.setAttribute("title", tlTitle(x)); put(li, "span", "shell-timeline-when", tlWhen(x)); put(li, "span", "", x.text) };
        var tlList = function (cls, head, xs, open) {   // a fold: its head says how many and the nearest; open, it lists them
          var d = el("details", cls); if (open[cls + head.key]) d.setAttribute("open", "");
          d.setAttribute("data-k", cls + head.key); var s = put(d, "summary", "", head.text); s.setAttribute("title", head.title || head.text);
          var ul = d.appendChild(el("ul", "shell-timeline-list")); xs.forEach(function (x) { tlLine(ul, x) }); return d };
        var tlPx = function () { var t0 = tlGrid.querySelector && tlGrid.querySelector(".shell-timeline-track"); return t0 && t0.clientWidth > 0 ? t0.clientWidth : null };
        var tm, tlNows = [];
        var tlLay = function () {   // the whole picture again: as the clock moves (late bars grow, the window follows now), on a zoom, once the width is known
          var open = {}; Array.prototype.forEach.call(tlGrid.querySelectorAll ? tlGrid.querySelectorAll("details[open]") : [], function (d) { open[d.getAttribute("data-k")] = true });
          tm = timelineModel(tlItems, Date.now(), tlUpd, tlStale, tlAhead, tlBehind, tlPx(), tlOpts);
          tlStaleEl.hidden = !tm.stale; tlStaleEl.textContent = tm.stale ? tlQuiet(tm) : "";
          tlLegend.textContent = ""; tm.used.concat(tm.crit ? ["crit"] : []).forEach(function (s) {   // what each look on the page means, from the bars' own classes
            var li = tlLegend.appendChild(el("li", "shell-timeline-key"));
            li.appendChild(el("span", "shell-timeline-bar shell-timeline-swatch " + (s === "crit" ? "shell-timeline-planned shell-timeline-crit" : "shell-timeline-" + s))).setAttribute("aria-hidden", "true");
            put(li, "span", "", s === "crit" ? L.timeline_crit : tlSay[s]) });
          tlGrid.textContent = ""; tlNows = []; tlGrid.className = "shell-timeline-grid" + (tm.anyLater ? " shell-timeline-has-later" : "");
          tlFoot.hidden = !(tm.untimed && has(tlw[1])); tlFoot.textContent = tm.untimed && has(tlw[1]) ? tm.untimed + " " + tlw[1] : "";
          if (!tm.bars.length) { put(tlGrid, "p", "shell-timeline-empty", has(val(p.empty)) ? val(p.empty) : MISSING); return }
          tlGrid.appendChild(el("span", "shell-timeline-name"));
          var ticks = tlGrid.appendChild(el("div", "shell-timeline-ticks"));   // the same column as the tracks: one frame for ticks, bars and now
          var tlNowIn = typeof tm.now === "number" && tm.now >= 0 && tm.now <= 100;   // the now line has its clock on top; a tick under it steps aside
          tm.ticks.forEach(function (k) { if (tlNowIn && Math.abs(k.left - tm.now) < 5) return; at(put(ticks, "span", "shell-timeline-tick" + (k.left < 5 ? " shell-timeline-tick-first" : k.left > 95 ? " shell-timeline-tick-last" : ""), k.label), k.left) });
          if (tlNowIn) at(put(ticks, "span", "shell-timeline-tick shell-timeline-tick-now" + (tm.now < 5 ? " shell-timeline-tick-first" : tm.now > 95 ? " shell-timeline-tick-last" : ""), L.timeline_now + " " + hhmm(Date.now())), tm.now);
          tlGrid.appendChild(el("span", "shell-timeline-side"));
          tm.lanes.forEach(function (lane) {
            var mine = tm.bars.filter(function (x) { return x.lane === lane && !x.later && !x.earlier && !x.folded }).concat(tm.spans.filter(function (c) { return c.lane === lane }));
            var waits = tm.top.indexOf(lane) >= 0 && tm.bars.some(function (x) { return x.lane === lane && x.state === "waiting" });
            var nm = tlGrid.appendChild(el("div", "shell-timeline-name" + (tm.top.indexOf(lane) >= 0 ? " shell-timeline-top" : "") + (waits ? " shell-timeline-waits" : "")));
            put(nm, "span", "shell-timeline-who", has(lane) ? lane : MISSING);
            if (waits) put(nm, "span", "shell-timeline-you", L.timeline_waiting);
            var ear = tm.earlier[lane];
            if (ear.length) nm.appendChild(tlList("shell-timeline-earlier", { key: lane, text: "← " + L.timeline_earlier.replace("{n}", ear.length) }, ear, open));
            // a lane is a band; the top lane's is amber while something waits on it
            var track = tlGrid.appendChild(el("div", "shell-timeline-track" + (waits ? " shell-timeline-waits" : ""))); track.setAttribute("style", "height:" + (2 + tm.rows[lane] * 26) + "px");
            mine.forEach(function (x) {
              if (x.span) {   // a run of overlapping jobs past the rows: one span, how many and when, open for each
                var sp = tlList("shell-timeline-span " + tlCls(x), { key: x.key, text: L.timeline_jobs.replace("{n}", x.items.length) + " " + tlWhen(x), title: x.text }, x.items, open);
                sp.setAttribute("style", "left:" + x.left + "%;width:" + x.width + "%;top:" + tlRow(x) + "px"); track.appendChild(sp); return }
              var bar = track.appendChild(el("span", tlCls(x))); if (!x.short) bar.textContent = x.text;   // a dot: its mark alone
              bar.setAttribute("style", "left:" + x.left + "%;width:" + x.width + "%;top:" + tlRow(x) + "px"); bar.setAttribute("data-state", x.state);
              bar.setAttribute("title", tlTitle(x)); bar.setAttribute("aria-label", tlTitle(x));
              if (x.short && x.room >= 24) {   // a dot: its words beside it, short of the next job in its row, or before it
                var side = put(track, "span", "shell-timeline-aside", x.text); side.setAttribute("title", tlTitle(x));
                side.setAttribute("style", "top:" + tlRow(x) + "px;" + (x.before ? "right:calc(" + (100 - x.left) + "% + 6px)" : "left:calc(" + x.left + "% + max(" + x.width + "%, 16px) + 6px)") + ";max-width:" + x.room + "px") }
            });
            tlNows.push(at(track.appendChild(el("span", "shell-timeline-now")), tm.now));
            var lat = tm.later[lane], side2 = tlGrid.appendChild(el("div", "shell-timeline-side"));
            if (lat.length) side2.appendChild(tlList("shell-timeline-later", { key: lane, text: L.timeline_later.replace("{n}", lat.length) + " · " + hhmm(lat[0].from) + " " + lat[0].text, title: tlTitle(lat[0]) }, lat, open));
          });
          tlNows.forEach(function (nw) { nw.setAttribute("aria-hidden", "true"); if (has(tlw[0])) nw.setAttribute("title", tlw[0]) });
        };
        tlLay();
        if (typeof setInterval === "function" && typeof e.isConnected === "boolean") {
          var tlRo = null, tlSeen = false, tlIv = setInterval(function () { if (e.isConnected) tlSeen = true; else if (tlSeen) { if (tlRo) tlRo.disconnect(); return clearInterval(tlIv) } tlLay() }, 30000);   // gone from the page: the clock and the resize watcher both stop
          if (typeof requestAnimationFrame === "function") { var tlTries = 0, tlFirst = function () { if (tlPx()) tlLay(); else if (++tlTries < 60) requestAnimationFrame(tlFirst) }; requestAnimationFrame(tlFirst) }
          if (typeof ResizeObserver === "function") { var tlW = 0; tlRo = new ResizeObserver(function () { var w = tlPx(); if (w && Math.abs(w - tlW) > 20) { tlW = w; tlLay() } }); tlRo.observe(e) }
        }
      } else if (n.c === "strip") {   // counts over a list, each a link to the rows it counts: 3 working · 1 stuck · 5 waiting
        e = el("div", "shell-strip");
        (rows(p.items) || []).forEach(function (r) {
          var h = hereOf(val(r.href)), c = val(r.count), bad = val(r.tone) === "bad" && /^[1-9]/.test(String(c));
          var it = e.appendChild(el(h ? "a" : "span", "shell-strip-item" + (bad ? " shell-tone shell-tone-bad" : "")));
          if (h) it.setAttribute("href", h);
          put(it, "span", "shell-strip-count", has(c) ? String(c) : MISSING);
          put(it, "span", "shell-strip-label", val(r.label));
        });
      } else if (n.c === "intake") {   // a file the viewer picks becomes records in this one, written as them (intake.js)
        var inMay = subject && brain && typeof brain.activityRead === "function" && typeof brain.write === "function" && typeof brain.freshWhoami === "function";
        e = !inMay ? el("span", "shell-empty") : INTAKE().draw({ el: el, brain: brain, id: String(subject), forms: rows(p.forms) || [], writes: rows(p.writes) || [], words: rows(p.words) || [],
          href: function (id) { return hrefOf(brain, id) }, day: function (v) { return WHEN.parse(String(v || "")) ? WHEN.day(String(v)) : String(v || "") } });
      } else if (n.c === "switches") {   // items each on or off; a press runs the page's declared tool as the viewer
        e = el("ul", "shell-switches");
        var swTool = has(val(p.tool)) ? String(val(p.tool)) : "", swOn = has(val(p.on)) ? String(val(p.on)) : "", swOff = has(val(p.off)) ? String(val(p.off)) : "", swArgs = {};
        var swNames = Object.keys(SWITCH_TOOLS).indexOf(swTool) >= 0 ? SWITCH_TOOLS[swTool] : null;   // a tool not on the engine's list: no press
        var swOk = function (k) { return !!swNames && swNames.indexOf(k) >= 0 };   // an arg the tool does not take is dropped
        (Array.isArray(p.args) ? p.args : []).forEach(function (a) { if (isObj(a) && has(a.name) && swOk(String(a.name))) { var v = val(a.value); if (has(v)) swArgs[String(a.name)] = v } });
        String(has(val(p.empty)) ? val(p.empty) : "").split(",").forEach(function (k) { k = k.trim(); if (swOk(k)) swArgs[k] = [] });
        var swMay = !!swNames && swOk(swOn) && swOk(swOff) && swOn !== swOff && !!brain && typeof brain.tool === "function";
        (rows(p.items) || []).forEach(function (r) {
          var key = val(r.key); if (!has(key)) return;
          var lab = has(val(r.label)) ? String(val(r.label)) : String(key), li = e.appendChild(el("li", "shell-switches-item"));
          put(li, "span", "shell-switches-label", lab);
          var sw = li.appendChild(el("button", "shell-switch")), state = false, fixed = val(r.fixed) === "on";
          var paint = function (v) { state = v; sw.className = "shell-switch" + (v ? " shell-switch-on" : ""); sw.setAttribute("aria-checked", v ? "true" : "false") };
          sw.type = "button"; sw.setAttribute("role", "switch"); sw.setAttribute("aria-label", lab); sw.appendChild(el("span", "shell-switch-knob")); paint(val(r.on) === "on");
          if (fixed || !swMay) { sw.disabled = true; if (fixed && has(val(p.note))) sw.setAttribute("title", String(val(p.note))); return }
          sw.addEventListener("click", function (ev) {
            if (ev && ev.stopPropagation) ev.stopPropagation();
            if (sw.disabled) return;
            var to = !state, a = Object.assign({}, swArgs); a[swOn] = to ? [String(key)] : []; a[swOff] = to ? [] : [String(key)];
            paint(to); sw.disabled = true;
            Promise.resolve().then(function () { return brain.tool(swTool, a) }).then(function () { sw.disabled = false }, function () { paint(!to); sw.disabled = false });   // refused: back as it was
          });
        });
      } else if (n.c === "steps") {   // a part ticked once it holds something; a list or a number says how many
        e = el("ul", "shell-steps");
        (rows(p.items) || []).forEach(function (r) {
          var v = val(r.value), n0 = Array.isArray(v) ? v.length : typeof v === "number" ? v : (typeof v === "string" && /^\d+$/.test(v) ? Number(v) : null);
          var done = n0 != null ? n0 > 0 : hasValue(v), li = e.appendChild(el("li", "shell-step" + (done ? " shell-step-done" : "")));
          li.appendChild(el("span", "shell-step-mark")).setAttribute("aria-hidden", "true");
          put(li, "span", "shell-step-label", val(r.label));
          if (done && n0 != null) put(li, "span", "shell-step-count", String(n0));
        });
      } else if (n.c === "figures") {   // a row of big numbers, each over its label
        e = el("div", "shell-figures");
      } else if (n.c === "figure") {
        e = el("div", "shell-figure");
        var fv = put(e, "b", "shell-figure-v", MISSING); put(e, "span", "shell-figure-l", val(p.label));
        var frs = rows(p.rows), ftake = String(val(p.take)), ff = has(val(p.field)) ? String(val(p.field)) : null;
        var fdraw = function () {
          if (!Array.isArray(frs)) { fv.textContent = MISSING; return }
          if (ftake === "newest") { var r0 = ff ? frs.filter(function (r) { return isObj(r) && has(val(r[ff])) })[0] : null, v0 = r0 ? val(r0[ff]) : null;   // the newest row that holds a value
            fv.textContent = !has(v0) ? MISSING : val(p.format) !== "date" ? String(v0) : typeof v0 === "string" && WHEN.parse(v0) ? WHEN.day(v0) : MISSING; return }   // no date: the missing mark, never the raw string
          var fpast = has(val(p.past)) ? String(val(p.past)) : null, fo = String(val(p.out) || ""), fk = fo.indexOf("="), ofield = fk > 0 ? fo.slice(0, fk) : null, ovals = fk > 0 ? fo.slice(fk + 1).split("|") : [];
          var now = Date.now();
          fv.textContent = String(frs.filter(function (r) { if (!isObj(r)) return false;
            if (ofield && ovals.indexOf(String(val(r[ofield]))) >= 0) return false;
            if (!fpast) return true; var t = Date.parse(String(val(r[fpast]) || "")); return isFinite(t) && t < now }).length);   // against the clock: it can't go stale
        };
        fdraw();
        if (ftake === "count" && typeof setInterval === "function" && typeof e.isConnected === "boolean") { var fiv = setInterval(function () { if (e.isConnected === false) { clearInterval(fiv); return } fdraw() }, 60000) }
      } else if (n.c === "sourced") {   // numbers read from elsewhere: each with its source and age, and the newest check's state
        e = el("div", "shell-sourced");
        var SW = WORDS().SENTENCES || {}, SL = WORDS().LABELS || {}, sfill = function (t, o) { return String(t || "").replace(/\{(\w+)\}/g, function (_, k) { return o[k] == null ? "" : String(o[k]) }) };
        var scant = SL.cant_check || "Can't check", sunit = has(val(p.unit)) ? String(val(p.unit)) : "";
        var scents = function (c) { var n = Number(c); if (!isFinite(n)) return null; var a = Math.abs(Math.round(n));
          return (n < 0 ? "\u2212" : "") + sunit + Math.floor(a / 100).toLocaleString("en-US") + "." + String(a % 100).padStart(2, "0") };
        var sreadAt = function (r) { var t = Date.parse(String(val(r.at) || "")); return isFinite(t) ? t : -Infinity };   // a read with no time sorts last
        var sread = (rows(p.rows) || []).filter(isObj).map(function (r, i) { return { r: r, i: i } })   // only the newest read counts, by its at
          .sort(function (a, b) { return sreadAt(b.r) - sreadAt(a.r) || a.i - b.i }).map(function (x) { return x.r })[0] || null;
        var sat = sread ? Date.parse(String(val(sread.at) || "")) : NaN;
        var sbad = !sread ? null : has(val(sread.error)) ? String(val(sread.error)) : !has(val(sread.source)) || !isFinite(sat) ? "" : null;
        var swhen = function (t) { var d = Math.max(0, Date.now() - t), DAY = 864e5;
          return d < 6e4 ? SW.box_ago_now : d < 36e5 ? sfill(SW.box_ago_m, { n: Math.floor(d / 6e4) }) : d < DAY ? sfill(SW.box_ago_h, { n: Math.floor(d / 36e5) }) : sfill(SW.box_ago_d, { n: Math.floor(d / DAY) }) };
        var sfroms = [];
        (rows(p.items) || []).filter(isObj).forEach(function (it) {
          var row = e.appendChild(el("div", "shell-sourced-row"));
          put(row, "span", "shell-sourced-k", val(it.label));
          var f = String(val(it.field) || ""), raw = sread && sbad === null ? val(sread[f]) : null;
          var shown = !has(raw) ? null : String(val(it.as)) === "cents" ? scents(raw) : String(raw);
          if (shown === null) {   // no read, a failed one, or none of this field: Can't check, and why when the read says
            put(row, "b", "shell-sourced-v shell-sourced-cant", scant);
            put(row, "span", "shell-sourced-src", !sread ? SW.sourced_unread : has(sbad) ? sbad : sbad === "" ? SW.sourced_nosource : sfill(SW.sourced_from, { source: String(val(sread.source)), r: swhen(sat) }));
            if (sread && sbad === null) sfroms.push(row.lastChild);
            return;
          }
          put(row, "b", "shell-sourced-v", shown);
          sfroms.push(put(row, "span", "shell-sourced-src", sfill(SW.sourced_from, { source: String(val(sread.source)), r: swhen(sat) })));
        });
        // the check, worked out here: the newest read's compare field (cents) against ledger (ledger_per of its units a cent)
        var scmp = has(val(p.compare)) ? String(val(p.compare)) : null, sline = null;
        if (scmp) {
          var sper = Number(val(p.ledger_per)), sstale = Number(val(p.stale)), smir = sread && sbad === null ? Number(val(sread[scmp])) : NaN;
          // the ledger: a number, or adds minus takes, each a sum read {sum, counted, skipped} (or a list of them)
          var ssums = function (v) { v = val(v); return v == null ? [] : (Array.isArray(v) ? v : [v]).filter(isObj) };
          var sadd = ssums(p.adds), stake = ssums(p.takes), sskip = sadd.concat(stake).reduce(function (n, x) { var k = Number(val(x.skipped)); return n + (isFinite(k) && k > 0 ? k : 0) }, 0);
          // a sum the host marks not whole (the viewer is not one of the group's members, so the core left out what they may not see)
          var spart = sadd.concat(stake).filter(function (x) { return String(val(x.whole)) === "false" })[0];   // false from the host, "false" written on a page
          spart = spart ? (has(val(spart.group_name)) ? String(val(spart.group_name)) : "the group") : null;
          var stot = function (xs) { return xs.reduce(function (n, x) { var v = Number(val(x.sum)); return n + v }, 0) };
          var sled = has(val(p.ledger)) ? Number(val(p.ledger)) : sadd.length || stake.length ? stot(sadd) - stot(stake) : NaN;
          sper = isFinite(sper) && sper > 0 ? sper : 1; sstale = isFinite(sstale) && sstale > 0 ? sstale : 24;
          var swhy = !sread ? SW.sourced_unread : has(sbad) ? sfill(SW.sourced_failed, { e: sbad }) : sbad === "" ? SW.sourced_nosource
            : Date.now() - sat > sstale * 36e5 ? sfill(SW.sourced_stale, { h: sstale }) : !has(val(sread[scmp])) || !isFinite(smir) ? SW.sourced_unread
            : spart ? sfill(SW.sourced_partial, { group: spart }) : sskip > 0 ? sfill(has(val(p.skipped)) ? String(val(p.skipped)) : SW.sourced_skipped, { n: sskip })
            : !isFinite(sled) ? SW.sourced_noledger : null;
          var sdiff = swhy === null ? Math.round(sled / sper - smir) : null, sst = swhy !== null ? "cant" : Math.abs(sdiff) <= 1 ? "agrees" : "differs";
          sline = e.appendChild(el("div", "shell-sourced-check shell-sourced-" + sst)); sline.setAttribute("role", "status");
          sline.textContent = sst === "agrees" ? SW.sourced_agrees || "" : sst === "differs"   // which way: the read against our ledger
            ? sfill(sdiff < 0 ? SW.sourced_higher : SW.sourced_lower, { source: String(val(sread.source)), d: scents(Math.abs(sdiff)) }) : scant + " \u00b7 " + swhy;
        }
        if (sfroms.length) ageTick(e, function () {   // the age keeps moving while the page is open: one clock for every part
          var t = sfill(SW.sourced_from, { source: String(val(sread.source)), r: swhen(sat) }); sfroms.forEach(function (x) { x.textContent = t }) });
      } else if (n.c === "checklist") {   // lines read in full: a dot, the title, a grey note, and on the right what is still owed
        var cshortLook = val(p.look) === "short";   // a phone's list: order, title, one grey line (who · what is owed)
        e = el("div", "shell-checklist" + (cshortLook ? " shell-checklist-short" : ""));
        var CW = WORDS().SENTENCES || {}, cmap = function (t) { var o = {}; String(t || "").split("|").forEach(function (kv) { var i = kv.indexOf("="); if (i > 0) o[kv.slice(0, i).trim()] = kv.slice(i + 1).trim() }); return o };
        var cwords = cmap(val(p.words)), ctones = cmap(val(p.tones)), cdone = has(val(p.done)) ? String(val(p.done)) : "done", cmore = String(val(p.more) || "").split("|");
        var cout = (has(val(p.out)) ? String(val(p.out)) : "dropped").split(",").map(function (x) { return x.trim() });
        var cord = function (r) { var o = Number(val(r.order)); return has(val(r.order)) && isFinite(o) ? o : 1e15 };
        var citems = (rows(p.items) || []).filter(function (r) { return cout.indexOf(String(val(r.stage))) < 0 }).map(function (r, i) { return { r: r, i: i } })
          .sort(function (a, b) { return cord(a.r) - cord(b.r) || a.i - b.i }).map(function (x) { return x.r });   // by order, else as they come
        var cfold = has(val(p.fold)) ? String(val(p.fold)) : "", cgof = function (r) { var t = String(val(r.title) || ""), k = cfold ? t.indexOf(cfold) : -1; return k > 0 && k <= 24 ? [t.slice(0, k), t.slice(k + cfold.length)] : [val(r.group), val(r.title)] };
        if (cfold) { var cfirst = {}; citems.forEach(function (r, i) { var g = String(cgof(r)[0] || ""); if (!(g in cfirst)) cfirst[g] = i });   // a group's lines together, groups as they first come
          citems = citems.map(function (r, i) { return { r: r, i: i } }).sort(function (a, b) { return cfirst[String(cgof(a.r)[0] || "")] - cfirst[String(cgof(b.r)[0] || "")] || a.i - b.i }).map(function (x) { return x.r }) }
        var cgroup = null, cfeed = citems.some(function (r) { return has(val(r.at)) });
        if (!citems.length) put(e, "p", "shell-checklist-empty", has(val(p.empty)) ? val(p.empty) : MISSING);
        var cdues = [], cshort = function (x) { var d = new Date(Date.parse(x)), n = new Date(); return d.toDateString() === n.toDateString() ? WHEN.full(x).replace(/^.*, /, "") : WHEN.full(x) };
        citems.forEach(function (r) {
          var cgt = cgof(r), g = cgt[0]; if (has(g) && String(g) !== cgroup) { cgroup = String(g); put(e, "div", "shell-checklist-group", cgroup) }
          var st = String(val(r.stage) || ""), tone = ctones[st] || "off", li = e.appendChild(el("div", "shell-checklist-item" + (cfeed ? " shell-checklist-feed" : "")));
          if (cfeed) { var at0 = val(r.at); put(li, "span", "shell-checklist-at", typeof at0 === "string" && WHEN.parse(at0) ? cshort(at0) : "").setAttribute("title", String(at0 || "")) }
          var cdot = li.appendChild(el("span", "shell-checklist-dot shell-tone-" + tone)); cdot.setAttribute("aria-hidden", "true");
          if (cshortLook && has(val(r.order))) { cdot.className += " shell-checklist-n"; cdot.textContent = String(val(r.order)) }   // its order where the dot was
          var body = li.appendChild(el("div", "shell-checklist-body"));
          if (cfeed && has(cwords[st])) put(body, "span", "shell-checklist-kind", cwords[st]);
          var ct = put(body, "div", "shell-checklist-title", cgt[1] || MISSING); if (cfold && cgt[1] !== val(r.title)) ct.setAttribute("title", String(val(r.title)));
          if (has(val(r.note)) && !cshortLook) put(body, "div", "shell-checklist-note", val(r.note));
          if (has(val(r.next)) && st !== cdone && !cshortLook) put(body, "div", "shell-checklist-next", String(has(val(p.next)) ? val(p.next) : "{v}").replace("{v}", val(r.next)));
          var csz = has(val(r.size)) && st !== cdone ? String(has(val(p.size)) ? val(p.size) : "{v}").replace("{v}", val(r.size)) + " \u00b7 " : "";   // the estimate, before when it is due
          if (!cfeed) {
            var cmeta = cshortLook ? body.appendChild(el("div", "shell-checklist-meta")) : li;   // short: who · what is owed, under the title
            if (cshortLook && has(val(r.who))) { put(cmeta, "span", "shell-checklist-who", val(r.who)); put(cmeta, "span", "shell-checklist-sep", " \u00b7 ") }
            var right = cmeta.appendChild(el("span", "shell-checklist-due")), due = val(r.due);
            if (st === cdone) { right.textContent = cwords[st] || st; right.className += " shell-checklist-met" }
            else if (typeof due === "string" && WHEN.parse(due)) { var cp = WHEN.parse(due); cdues.push({ e: right, at: cp.at.getTime() + (cp.time ? 0 : 864e5), t: cp.time ? cshort(due) : WHEN.full(due), sz: csz, dot: cdot, tone: tone }) }   // a day alone: late once that day is over
            else if (has(cmore[2]) || csz) { right.textContent = csz + (cmore[2] || ""); right.className += " shell-checklist-met" }
            if (st !== cdone && !cfeed) right.setAttribute("aria-label", (cwords[st] || st));
          }
        });
        var cdraw = function () { var now = Date.now(); cdues.forEach(function (d) { var late = isFinite(d.at) && now > d.at;   // against the clock: it can't go stale
          d.e.textContent = d.sz + String(late ? (cmore[1] || "{t} \u00b7 late") : (cmore[0] || "due {t}")).replace("{t}", d.t); d.e.className = "shell-checklist-due" + (late ? " shell-checklist-late" : "");
          d.dot.className = "shell-checklist-dot shell-tone-" + (late && d.tone === "off" ? "wait" : d.tone) + (/shell-checklist-n/.test(d.dot.className) ? " shell-checklist-n" : "") }) };   // a row not started and past due is amber, as the strip
        cdraw();
        if (cdues.length && typeof setInterval === "function" && typeof e.isConnected === "boolean") { var civ = setInterval(function () { if (e.isConnected === false) { clearInterval(civ); return } cdraw() }, 30000) }
      } else if (n.c === "progress") {   // one line: m of n done · the next open row by order · Updated <ago> · <local clock>, as a box says it
        e = el("div", "shell-progress"); e.setAttribute("role", "status");
        var psegs = e.appendChild(el("div", "shell-progress-segs")); psegs.setAttribute("aria-hidden", "true");   // one segment a row, in order: done, under way, not yet
        var PW = WORDS().SENTENCES || {}, pfill = function (t, o) { return String(t || "").replace(/\{(\w+)\}/g, function (_, k) { return o[k] == null ? "" : String(o[k]) }) };
        var pdone = has(val(p.done)) ? String(val(p.done)) : "done", pout = (has(val(p.out)) ? String(val(p.out)) : "dropped").split(",").map(function (x) { return x.trim() });
        var prs = (rows(p.rows) || []).filter(function (r) { return pout.indexOf(String(val(r.stage))) < 0 });
        var pm = prs.filter(function (r) { return String(val(r.stage)) === pdone }).length, pord = function (r) { var o = Number(val(r.order)); return has(val(r.order)) && isFinite(o) ? o : 1e15 };
        var pnext = prs.filter(function (r) { return String(val(r.stage)) !== pdone }).sort(function (a, b) {   // by order, then by name; a row with no order last
          return pord(a) - pord(b) || String(val(a.name) || "").localeCompare(String(val(b.name) || "")) })[0];
        var pl = e.appendChild(el("div", "shell-progress-main"));
        if (!prs.length) put(pl, "span", "shell-progress-count", PW.progress_none || MISSING);
        else {
          put(pl, "b", "shell-progress-count", pfill(PW.progress_done, { m: pm, n: prs.length }));   // all done: m of m, and no next
          if (pnext) { put(pl, "span", "shell-progress-dot", "\u00b7").setAttribute("aria-hidden", "true");
            var pn = put(pl, "span", "shell-progress-next", pfill(PW.progress_next, { name: String(val(pnext.name) || MISSING) })), pfb = val(pnext.finish_by);
            pn.setAttribute("title", pn.textContent);   // one line: the name is cut with …, the whole of it on hover
            if (typeof pfb === "string" && WHEN.parse(pfb)) {
              put(pl, "span", "shell-progress-by", pfill(PW.progress_by, { t: WHEN.full(pfb) }));
              // past its finish-by (a day alone: once that day is over): “· late” in plum, the timeline's late; the clock decides, each 30 s
              var pp = WHEN.parse(pfb), pdue = pp.at.getTime() + (pp.time ? 0 : 864e5), plate = put(pl, "span", "shell-progress-late", "\u00b7 " + PW.progress_late);
              var plateNow = function () { plate.hidden = !(Date.now() > pdue) }; plateNow();
              if (typeof setInterval === "function" && typeof e.isConnected === "boolean") { var plt = setInterval(function () { if (!e.isConnected) { clearInterval(plt); return } plateNow() }, 30000) }
            } }
          var plates = [];   // open rows past their finish-by: amber, as under way; the clock decides, each 30 s
          prs.slice().sort(function (a, b) { return pord(a) - pord(b) }).forEach(function (r) { var st = String(val(r.stage)), go = st === "working" || st === "running" || st === "partly";
            var sg = psegs.appendChild(el("i", "shell-progress-seg" + (st === pdone ? " shell-progress-seg-done" : go ? " shell-progress-seg-going" : ""))), fb = val(r.finish_by);
            if (st !== pdone && !go && typeof fb === "string" && WHEN.parse(fb)) { var fp = WHEN.parse(fb); plates.push({ e: sg, at: fp.at.getTime() + (fp.time ? 0 : 864e5) }) } });
          var psegNow = function () { var now = Date.now(); plates.forEach(function (x) { x.e.className = "shell-progress-seg" + (now > x.at ? " shell-progress-seg-going" : "") }) }; psegNow();
          if (plates.length && typeof setInterval === "function" && typeof e.isConnected === "boolean") { var pst = setInterval(function () { if (!e.isConnected) { clearInterval(pst); return } psegNow() }, 30000) }
        }
        var pup = (rows(p.updated) || []).map(function (r) { return Date.parse(String(val(r.at) || "")) }).filter(function (t) { return isFinite(t) }).sort(function (a, b) { return b - a })[0];
        var pu = e.appendChild(el("div", "shell-progress-updated"));
        var pago = function () { if (!pup) { pu.textContent = PW.progress_never || ""; return }   // the same words and clock as a box's Updated (boxes.js ago, clock)
          var d = Math.max(0, Date.now() - pup), DAY = 864e5;
          var r = d < 6e4 ? PW.box_ago_now : d < 36e5 ? pfill(PW.box_ago_m, { n: Math.floor(d / 6e4) }) : d < DAY ? pfill(PW.box_ago_h, { n: Math.floor(d / 36e5) }) : pfill(PW.box_ago_d, { n: Math.floor(d / DAY) });
          var t = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(pup));
          pu.textContent = pfill(PW.box_updated, { r: r, t: t }); pu.setAttribute("title", new Date(pup).toISOString()) };
        pago();
        if (pup && typeof setInterval === "function" && typeof e.isConnected === "boolean") { var ptick = setInterval(function () { if (!e.isConnected) { clearInterval(ptick); return } pago() }, 60000) }   // the ago keeps moving while the page is open
      } else if (n.c === "waits") {   // what waits on someone, its options as presses; an answer is a fact on the wait's record, as the viewer
        var ww = String(val(p.words) || "").split("|"), wword = function (i) { return has(ww[i]) ? ww[i] : MISSING };
        var WW = { say: ww[0] || "", ph: ww[1] || "", answered: wword(2), undo: wword(3), sent: ww[8] || "" };
        var wis = rows(p.items), wans = rows(p.answers) || [], wonly = val(p.only), wnot = val(p.not_on), wdone = {}, wnow = Date.now();
        wans.forEach(function (a) { var k = String(val(a.wait) || ""); if (k && !wdone[k]) wdone[k] = a });   // the newest answer to a wait counts
        var wrows = (wis || []).filter(function (r) { return has(val(r.id)) && (!has(wonly) || String(val(r.on)) === String(wonly)) && (!has(wnot) || String(val(r.on)) !== String(wnot)) });
        var wseen = {}; wrows = wrows.filter(function (r) { var k = String(val(r.key) || "") + "|" + String(val(r.id)); if (wseen[k]) return false; return (wseen[k] = true) });   // a wait said again: its newest
        if (val(p.answered) === "only") wrows = wrows.filter(function (r) { return !!wdone[String(val(r.id))] });
        if (val(p.answered) === "hide" || p.look === "band") wrows = wrows.filter(function (r) { return !wdone[String(val(r.id))] });
        var wt = function (r) { return sms(r.at) || 0 };
        wrows.sort(function (a, b) { var ad = wdone[String(val(a.id))] ? 1 : 0, bd = wdone[String(val(b.id))] ? 1 : 0;   // open ones first
          return ad - bd || (p.order === "given" ? 0 : p.order === "oldest" || p.look === "band" ? wt(a) - wt(b) : wt(b) - wt(a)) });
        var wkeyOf = function (r) { return has(val(r.key)) ? String(val(r.key)) : subject ? String(subject) : null };
        var wblockText = function (b) { var s = el("span", "shell-wait-blocks"); s.textContent = wword(7) + ": " + String(b.kind) + (has(b.ref) ? " · " + String(b.ref) : "");
          if (has(b.ref) && UUID.test(String(b.ref))) snamed(s, String(b.ref), wword(7) + ": " + String(b.kind) + " · "); return s };
        if (p.look === "band") {   // the bottleneck: the oldest wait that blocks work; older ones that block nothing named under it
          var bw0 = String(val(p.band) || "").split("|"), bword = function (i) { return has(bw0[i]) ? bw0[i] : MISSING };
          var bblock = wrows.filter(function (r) { return sblocks(r) }), bn = p.pick === "first" ? wrows[0] : bblock[0];   // first: the one given is the bottleneck (the wait clock's)
          if (!bn) e = emptyOr("div", "shell-band", wis ? [] : wis, p);
          else {
            e = el("section", "shell-band"); e.setAttribute("aria-label", bword(0));
            var bl = e.appendChild(el("div", "shell-band-text")), bact = e.appendChild(el("div", "shell-band-act"));
            put(bl, "p", "shell-band-label", bword(0));
            put(bl, "h2", "shell-band-what", val(bn.what));
            var bm = bl.appendChild(el("p", "shell-band-meta")), bon = String(val(bn.on) || ""), bat = sms(bn.at);
            var bonS = bm.appendChild(el("span", "")); bonS.textContent = bword(1) + " " + (has(val(p.you)) && bon === String(val(p.you)) ? bword(2) : bon);
            if (bon !== String(val(p.you))) snamed(bonS, bon, bword(1) + " ");
            if (bat != null) put(bm, "span", "", bword(3) + " " + slong(wnow - bat) + ", " + bword(4) + " " + (WHEN.day(String(val(bn.at))) + " " + (WHEN.time(String(val(bn.at))) || "")).trim());
            if (has(val(bn.name))) { var bk = wkeyOf(bn), bh = bk && hrefOf(brain, bk), ba = bm.appendChild(el("span", "")); ba.appendChild(doc.createTextNode(bword(5) + " ")); var bal = ba.appendChild(el(bh ? "a" : "span", "")); bal.textContent = String(val(bn.name)); if (bh) bal.setAttribute("href", bh) }
            if (sblocks(bn)) bl.appendChild(wblockText(sblocks(bn))).className = "shell-band-blocks";
            var bolder = p.pick === "first" ? (rows(p.older) || []) : wrows.filter(function (r) { return !sblocks(r) && bat != null && wt(r) && wt(r) < bat });
            if (bolder.length) put(bl, "p", "shell-band-older", bword(6) + ": " + bolder.slice(0, 2).map(function (r) { return String(val(r.what)) + " (" + (WHEN.day(String(val(r.at))) || "") + ")" }).join(" · "));
            var bo = sopts(bn);
            if (bo.length && p.presses !== "off") sanswer(e, bact, bo, wkeyOf(bn), String(val(bn.id)), { answered: WW.answered, undo: WW.undo, sent: WW.sent }, swkey(bn, wkeyOf(bn)));
          }
        } else if (!wrows.length) e = emptyOr("div", "shell-waits", wis, p);
        else {
          e = el("ol", "shell-waits");
          wrows.forEach(function (r) {
            var wid = String(val(r.id)), ans = wdone[wid], li = e.appendChild(el("li", "shell-wait" + (ans ? " shell-wait-done" : "")));
            var wkey = wkeyOf(r), wtxt = li.appendChild(el("div", "shell-wait-text")), wact = li.appendChild(el("div", "shell-wait-act"));
            var wm = wtxt.appendChild(el("p", "shell-wait-meta")), wat = val(r.at);
            if (has(val(r.name)) && wkey) {   // on a board: whose wait it is, a link to its page
              var wh = hrefOf(brain, wkey), wn = wm.appendChild(el(wh ? "a" : "span", "shell-wait-of")); wn.textContent = String(val(r.name)); if (wh) wn.setAttribute("href", wh);
            }
            if (has(wat)) put(wm, "span", "", wword(4) + " " + ((WHEN.day(String(wat)) || "") + " " + (WHEN.time(String(wat)) || "")).trim());
            if (has(val(r.mark))) put(wm, "span", "shell-wait-mark", val(r.mark));
            if (has(val(r.on)) && !has(wonly)) { var wo = wm.appendChild(el("span", "")); wo.textContent = wword(5) + " " + String(val(r.on)); snamed(wo, String(val(r.on)), wword(5) + " ") }
            put(wtxt, "p", "shell-wait-what", val(r.what));
            var wb0 = sblocks(r);   // one line under it: what it blocks when that is set, else why it was queued
            if (wb0) wtxt.appendChild(wblockText(wb0)); else if (has(val(r.why))) put(wtxt, "p", "shell-wait-why", val(r.why));
            if (ans) {   // answered: the option, the words, who and when
              var wa = wact.appendChild(el("p", "shell-wait-answer"));
              put(wa, "span", "shell-wait-picked", wword(2) + ": " + String(val(ans.option) || ("“" + String(val(ans.words) || "") + "”")));
              if (has(val(ans.words)) && has(val(ans.option)) && String(val(ans.words)) !== String(val(ans.option))) put(wa, "span", "shell-wait-words", "“" + String(val(ans.words)) + "”");
              var wby = wa.appendChild(el("span", "shell-wait-by")), wwhen = has(val(ans.at)) ? (WHEN.day(String(val(ans.at))) || "") + " " + (WHEN.time(String(val(ans.at))) || "") : "";
              wby.textContent = (has(val(ans.who)) ? wword(6) + " " + String(val(ans.who)) + " · " : "") + wwhen.trim();
              var wbid = val(ans.by);
              if (!has(val(ans.who)) && typeof wbid === "string" && UUID.test(wbid) && brain && typeof brain.ask === "function")   // who answered, by their record's name
                brain.ask("read", { key: wbid }).then(function (a) { if (a && typeof a.name === "string" && a.name.trim()) wby.textContent = wword(6) + " " + a.name + (wwhen.trim() ? " · " + wwhen.trim() : "") }, function () {});
              return;
            }
            var opts = sopts(r);
            if (p.presses === "off" || !opts.length) { if (!wact.firstChild) wact.remove(); return }
            sanswer(li, wact, opts, wkey, wid, WW, swkey(r, wkey));
          });
        }
      } else if (n.c === "checks") {   // definitions of done: the newest row per check counts
        var cw = String(val(p.words) || "").split("|"), cis = rows(p.items), cseen = {};
        var cts = function (r) { var t = Date.parse(String(val(r.at) || "")); return isFinite(t) ? t : null };
        if (cis && cis.every(function (r) { return cts(r) !== null })) cis = cis.slice().sort(function (a, b) { return cts(b) - cts(a) });   // measured: the newest counts
        var crows = (cis || []).filter(function (r) { var k = String(val(r.check) || "").trim(), ow = String(val(r.owner) || "").trim(); if (!k || cseen[k] || (ow && ow !== "[]")) return false; return (cseen[k] = true) });
        if (!crows.length) e = emptyOr("div", "shell-checks", cis, p);
        else {
          e = el("ul", "shell-checks");
          crows.forEach(function (r) {
            var mv = val(r.met), met = mv === true || mv === "true" || mv === "on" || mv === "yes";
            if (p.look === "links") {   // a page's outside links: the label, a link to its source
              var lli = e.appendChild(el("li", "shell-check shell-check-link")), lu = String(val(r.source) || ""), la = lli.appendChild(el(/^https?:\/\//.test(lu) ? "a" : "span", "shell-check-text"));
              la.textContent = String(val(r.check)); if (/^https?:\/\//.test(lu)) { la.setAttribute("href", lu); la.setAttribute("rel", "noopener"); la.setAttribute("title", lu) }
              return;
            }
            var li = e.appendChild(el("li", "shell-check" + (met ? " shell-check-met" : "")));
            var mk = li.appendChild(el("span", "shell-check-mark")); mk.setAttribute("role", "img"); mk.setAttribute("aria-label", met ? (cw[0] || "") : (cw[1] || ""));
            var cb = li.appendChild(el("div", "shell-check-body"));
            put(cb, "span", "shell-check-text", val(r.check));
            var cm = cb.appendChild(el("span", "shell-check-meta")), cs = val(r.source);
            if (has(cs)) { var ch = /^https?:\/\//.test(String(cs)) ? String(cs) : UUID.test(String(cs)) ? hrefOf(brain, cs) : null, cx = cm.appendChild(el(ch ? "a" : "span", ""));
              cx.textContent = String(cs).replace(/^https?:\/\/(www\.)?/, "").slice(0, 80); if (ch) { cx.setAttribute("href", ch); if (/^https?:/.test(ch)) cx.setAttribute("rel", "noopener") } }
            if (has(val(r.at))) put(cm, "span", "", (cw[2] ? cw[2] + " " : "") + (WHEN.day(String(val(r.at))) || String(val(r.at))));
          });
        }
      } else if (n.c === "opens") {   // open items: those no closed row names
        var ois = rows(p.items), oshut = {}, oseen = {};
        (rows(p.closed) || []).forEach(function (r) { if (has(val(r.id))) oshut[String(val(r.id))] = true });
        var orows0 = (ois || []).filter(function (r) { var k = String(val(r.id) || ""); if (!has(val(r.item)) || (k && (oshut[k] || oseen[k]))) return false; if (k) oseen[k] = true; return true });
        if (!orows0.length) e = emptyOr("div", "shell-opens", ois, p);
        else {
          e = el("ul", "shell-opens");
          orows0.forEach(function (r) {
            var li = e.appendChild(el("li", "shell-open")); put(li, "span", "shell-open-item", val(r.item));
            var om = [val(r.on), has(val(r.at)) ? WHEN.day(String(val(r.at))) : null].filter(has);
            if (om.length) put(li, "span", "shell-open-meta", om.join(" · "));
          });
        }
      } else if (n.c === "tree") {   // one line per record under its parent: its state, its own line, how long since it last changed; no parent: apart
        var tns = rows(p.nodes), tby = {}, tkids = {}, tnow = Date.now();
        (tns || []).forEach(function (r) { if (has(val(r.key))) tby[String(val(r.key))] = r });
        var troots = [], torph = [], tnone = [];
        Object.keys(tby).forEach(function (k) { var r = tby[k], pk = has(val(r.parent)) ? String(val(r.parent)) : "";
          if (pk && tby[pk] && pk !== k) (tkids[pk] = tkids[pk] || []).push(r); else if (pk) troots.push(r); else tnone.push(r) });
        // no parent: the top of the tree when records hang under it, else a record left apart, under orphans
        tnone.forEach(function (r) { var k = String(val(r.key)); (tkids[k] && tkids[k].length ? troots : torph).push(r) });
        var tname = function (r) { return String(val(r.name) || "") };
        var trank = String(val(p.order) || "").split("|"), trk = function (r) { var i = trank.indexOf(String(val(r.role) || "")); return i < 0 ? trank.length : i };
        var tsort = function (xs) { return xs.sort(function (a, b) { return trk(a) - trk(b) || tname(a).localeCompare(tname(b)) }) };
        if (!troots.length && !torph.length) e = emptyOr("div", "shell-tree", tns, p);
        else {
          e = el("div", "shell-tree");
          var drawn = {};
          var branch = function (xs, depth, ul) {
            tsort(xs).forEach(function (r) {
              var k = String(val(r.key)); if (drawn[k]) return; drawn[k] = true;   // a loop in the links is drawn once
              var th = hrefOf(brain, k), li = ul.appendChild(el("li", "shell-tree-node")), row = li.appendChild(el(th ? "a" : "div", "shell-tree-row"));
              if (th) row.setAttribute("href", th);
              row.style.setProperty("--depth", String(Math.min(depth, 6)));
              var last = sms(r.at), st = sstate(Number(val(r.open)) || 0, last, val(r.ended) === "on" || val(r.ended) === true, tnow);
              var lead = row.appendChild(el("span", "shell-tree-lead"));
              lead.appendChild(el("span", "shell-tree-dot shell-tree-dot-" + st)).setAttribute("aria-hidden", "true");
              put(lead, "span", "shell-tree-name" + (depth < 2 ? " shell-tree-name-top" : ""), tname(r) || MISSING);
              schip(row, st, val(p.states));
              put(row, "span", "shell-tree-sub", has(val(r.sub)) ? val(r.sub) : "");
              put(row, "span", "shell-tree-age", sago(last, tnow));
              if (tkids[k] && tkids[k].length) branch(tkids[k], depth + 1, ul);
            });
          };
          if (troots.length) branch(troots, 0, e.appendChild(el("ul", "shell-tree-top")));
          if (torph.length) { put(e, "h3", "shell-tree-orphans", val(p.orphans) || MISSING); branch(torph, 0, e.appendChild(el("ul", "shell-tree-top"))) }
        }
      } else if (n.c === "layer") {   // one block at the top of a record's page, in one of four generic shapes (checks, list, band, text).
        // The block (from the reader's ViewWords) names the fact kind behind each slot its shape reads; the host reads those facts
        // and gives them here as rows {slot, id, json, by, at}, newest first. The Shell knows no fact kind of its own.
        var lay = sjson(p.block); lay = isObj(lay) ? lay : {}; var lshape = String(lay.shape || ""), lfacts = isObj(lay.facts) ? lay.facts : {};
        var lw = String(lay.words || "").split("|"), lword = function (i) { return has(lw[i]) ? lw[i] : MISSING }, lnow = Date.now();
        var lslot = function (s) { return (rows(p.rows) || []).filter(function (r) { return val(r.slot) === s }).map(function (r) { var j = sjson(r.json); return isObj(j) ? { j: j, by: val(r.by), at: val(r.at) } : null }).filter(Boolean) };
        var lkind = function (s) { return String(lfacts[s] || "").split("|")[0].split(".")[0] };   // a slot's first fact kind
        var lcard = function (title) { var c = el("section", "shell-layer shell-layer-is-" + lshape); put(c, "p", "shell-layer-label", title); return c };
        var lline = function (box, mark, text, note, right, cls) {
          var r = box.appendChild(el("div", "shell-layer-row" + (cls ? " " + cls : "")));
          put(r, "span", "shell-layer-mark", mark); var t = r.appendChild(el("span", "shell-layer-item")); t.textContent = text;
          if (has(note)) put(t, "span", "shell-layer-note", " " + note);
          if (has(right)) put(r, "span", "shell-layer-right", right); return r;
        };
        var ltext = function (j) { return String(has(j.what) ? j.what : has(j.text) ? j.text : has(j.label) ? j.label : has(j.check) ? j.check : MISSING) };
        e = null;
        if (lshape === "band") {   // words: title|On|you|Blocks|Next. The top one (what, on whom, since when, what it blocks); then the rest, oldest first
          var ltop = lslot("top").map(function (r) { return r.j }).filter(function (j) { return has(j.what) })[0];
          if (ltop) {
            e = lcard(lword(0)); put(e, "h2", "shell-layer-title", String(ltop.what));
            var lsn = Date.parse(String(ltop.since || ""));
            var lbs = isObj(ltop.blocks) && has(ltop.blocks.kind) ? lword(3) + " " + ltop.blocks.kind + (has(ltop.blocks.ref) ? " · " + ltop.blocks.ref : "") : "";
            put(e, "p", "shell-layer-lede", [has(ltop.on) ? lword(1) + " " + (ltop.on === val(p.you) ? lword(2) : ltop.on) : "", isFinite(lsn) ? slong(lnow - lsn) : "", lbs].filter(has).join(" · "));
            var lnext = lslot("rest").map(function (r) { return r.j }).filter(function (w) { return has(w.what) && (!has(w.wait) || w.wait !== ltop.wait) })
              .sort(function (a, b) { return (Date.parse(a.since) || 0) - (Date.parse(b.since) || 0) }).slice(0, 4);
            if (lnext.length) { put(e, "p", "shell-layer-sub", lword(4)); lnext.forEach(function (w, i) { var ws = Date.parse(String(w.since || ""));
              lline(e, String(i + 2), String(w.what), has(w.on) ? (w.on === val(p.you) ? lword(2) : String(w.on)) : "", isFinite(ws) ? slong(lnow - ws) : "") }) }
          }
        } else if (lshape === "checks") {   // words: title|Check|Per owner|You|press|needs every owner|pressed|Shared|met|not yet.
          // Each item, marked per owner (a marks row names the item by the items' kind, the owner by `by`), then the reader's press
          var lik = lkind("items"), lsk = lkind("seen"), lby = String(lay.by || "by"), lmk = {}, lsn2 = {};
          lslot("marks").forEach(function (r) { var d = String(r.j[lik] || ""); if (d) (lmk[d] = lmk[d] || {})[String(r.j[lby] || "")] = true });
          lslot("seen").forEach(function (r) { var d = String(r.j[lik] || ""); if (d && !lsn2[d]) lsn2[d] = r });
          var lseen = {}, lds = lslot("items").map(function (r) { return r.j }).filter(function (j) { var d = String(j.id || ""); if (!d || lseen[d] || !has(j.check)) return false; return (lseen[d] = true) });
          lds.sort(function (a, b) { return String(a.id).localeCompare(String(b.id), undefined, { numeric: true }) });
          var lsh = rows(p.shares) || [];
          if (lds.length || lsh.length) e = lcard(lword(0));
          var lst = lslot("state").map(function (r) { return r.j })[0];
          if (lds.length && (lst || has(lw[10]))) {   // words 10: “{n} of {m} … {k} …”: met by every owner, of all, witnessed
            var lmet = lds.filter(function (j) { var d = String(j.id), own = Array.isArray(j.owner) ? j.owner.map(String) : has(j.owner) ? [String(j.owner)] : [];
              return own.length > 0 && own.every(function (o) { return !!(lmk[d] && lmk[d][o]) }) }).length;
            var lwit = lds.filter(function (j) { return !!lsn2[String(j.id)] }).length;
            var lstx = lst ? String(has(lst.stage) ? lst.stage : has(lst.state) ? lst.state : has(lst.text) ? lst.text : "") : "";
            put(e, "p", "shell-layer-lede", [lstx, has(lw[10]) ? lw[10].split("{n}").join(String(lmet)).split("{m}").join(String(lds.length)).split("{k}").join(String(lwit)) : ""].filter(has).join(" · "));
          }
          if (lds.length) {
            var lg = e.appendChild(el("div", "shell-layer-grid"));
            [lword(1), lword(2), lsk ? lword(3) : ""].forEach(function (h) { put(lg, "span", "shell-layer-head", h) });
            lds.forEach(function (j) {
              var d = String(j.id), own = Array.isArray(j.owner) ? j.owner.map(String) : has(j.owner) ? [String(j.owner)] : [];
              put(lg, "span", "shell-layer-check", (has(j.num) ? j.num + " · " : "") + String(j.check));
              var oc = lg.appendChild(el("span", "shell-layer-owners")), all = own.length > 0;
              own.forEach(function (o) { var m = !!(lmk[d] && lmk[d][o]); if (!m) all = false;
                var os = oc.appendChild(el("span", "shell-layer-owner")); os.textContent = o.slice(0, 8);
                snamed(os, o, ""); put(oc, "b", m ? "shell-layer-yes" : "shell-layer-no", m ? " ✓" : " ○") });
              var yc = lg.appendChild(el("span", "shell-layer-you")), wi = lsn2[d];
              if (!lsk) yc.appendChild(el("span", "shell-layer-note shell-layer-nil"));
              else if (wi) put(yc, "span", "shell-layer-yes shell-layer-pressed", WHEN.day(String(wi.at)) || "");
              else if (all && brain && typeof brain.write === "function" && subject) {
                var wb = yc.appendChild(el("button", "shell-wait-option shell-wait-option-main")); wb.type = "button"; wb.textContent = lword(4);
                wb.addEventListener("click", function () { wb.disabled = true; var wbody = { note: "" }; wbody[lik] = d;
                  brain.write([{ op: "fact", node: String(subject), body: { kind: lsk, body: wbody }, source: "Shell" }]).then(function () {
                    if (typeof brain.fresh === "function") brain.fresh(); yc.textContent = ""; put(yc, "span", "shell-layer-yes shell-layer-pressed", lword(6)) }, function () { wb.disabled = false }) });
              } else if (own.length > 1) put(yc, "span", "shell-layer-note", lword(5)); else yc.appendChild(el("span", "shell-layer-note shell-layer-nil"));
            });
          }
          if (lsh.length) {   // shares: the items on other records that name this one an owner, each with the record it is on, met by this one or not
            if (lds.length) put(e, "p", "shell-layer-sub", lword(7));   // alone, the block's title says it
            var lcs = {}; lslot("state").forEach(function (r) { var k = String(r.j.on || "") + "|" + String(r.j[lik] || ""); if (!lcs[k] && has(r.j.state)) lcs[k] = String(r.j.state) });
            lsh.forEach(function (r) { var m = val(r.marked) === "yes", cs = lcs[String(val(r.key)) + "|" + String(val(r.id))];
              var row = lline(e, m ? "✓" : "○", "", "", m ? lword(8) : cs || lword(9), m ? "shell-layer-marked" : "");
              var kh = has(val(r.key)) ? hrefOf(brain, String(val(r.key))) : null, ri = row.children[1], nm = ri.appendChild(el(kh ? "a" : "span", "shell-layer-on"));   // its record first, then the check
              nm.textContent = has(val(r.name)) ? String(val(r.name)) + " · " : ""; if (kh) nm.setAttribute("href", kh); put(ri, "span", "", String(val(r.check) || MISSING)) });
          }
        } else if (lshape === "list" && has(lay.labels)) {   // labels: one row per label (label|label|label), its item's url; words: title|a|b|c|not yet
          var lrl = String(lay.labels).split("|").slice(0, 4), lr = {}, lnone = lw.length > lrl.length + 1 ? lrl.length + 1 : 4;
          lslot("items").forEach(function (r) { var l = String(r.j.label || r.j.check || r.j._kind || "").toLowerCase(); if (!l) return;
            if (!lr[l]) lr[l] = r.j; if (has(r.j.state)) { var ls = l + "." + String(r.j.state).toLowerCase(); (lr[ls] = lr[ls] || []).push(r.j) } });
          {   // every label draws, a label with none its “not yet”: the block shows even before its first item
            e = lcard(lword(0)); var kv = e.appendChild(el("dl", "shell-layer-kv"));
            lrl.forEach(function (l, i) {
              put(kv, "dt", "", lword(i + 1)); var dd = kv.appendChild(el("dd", i === 0 ? "shell-layer-mono" : "")), j = lr[l];
              if (!j || (Array.isArray(j) && !j.length)) { put(dd, "span", "shell-layer-note", lword(lnone)); return }
              (Array.isArray(j) ? j : [j]).forEach(function (jj) {   // a label.state: every item in that state, one after another
                var u = String(jj.url || jj.source || (l.indexOf(".") < 0 && !has(jj.label) ? jj.state || jj.text || "" : "")), lnk = /^https?:\/\//.test(u), a = dd.appendChild(el(lnk ? "a" : "span", "shell-layer-each"));
                a.textContent = lnk ? u.replace(/^https?:\/\/(www\.)?(github\.com\/)?/, "") : u; if (lnk) { a.setAttribute("href", u); a.setAttribute("rel", "noopener") } });
            });
          }
        } else if (lshape === "list") {   // words: title|since|closed. Its items, oldest first (only those blocking one of `blocks`, when said); one closed says how
          var lik2 = lkind("items"), lkinds = String(lay.blocks || "").split("|").filter(has), lcl = {};
          lslot("closed").forEach(function (r) { var k = String(has(r.j.id) ? r.j.id : has(r.j.wait) ? r.j.wait : r.j[lik2] || ""); if (k && !lcl[k]) lcl[k] = r.j });
          var lseen2 = {}, lq = lslot("items").filter(function (r) { var k = String(r.j.id || ""), b = r.j.blocks;
            if (lkinds.length && !(isObj(b) && lkinds.indexOf(String(b.kind)) >= 0)) return false; if (k && lseen2[k]) return false; if (k) lseen2[k] = true; return true });
          var llead = has(lay.lead) ? String(lay.lead) : "";
          if (llead) { var lsl = {}; lq = lq.filter(function (r) { var k = String(r.j[llead] || ""); if (!k || r.j.id) return true; if (lsl[k]) return false; return (lsl[k] = true) }) }   // keyed by its lead: the newest stands
          if (!lkinds.length && lay.closed_too !== "on") lq = lq.filter(function (r) { return !lcl[String(r.j.id || "")] });   // a plain list shows what is still open
          if (lq.length) {
            e = lcard(lword(0));
            // open ones oldest first; then what closed, the last three, each a ✓ row at the end
            var lopen = lq.filter(function (r) { return !lcl[String(r.j.id || "")] }).sort(function (a, b) { return (sms(a.at) || 0) - (sms(b.at) || 0) });
            var lshut = lq.filter(function (r) { return !!lcl[String(r.j.id || "")] }).sort(function (a, b) { return (sms(b.at) || 0) - (sms(a.at) || 0) }).slice(0, 3).reverse();
            lopen.concat(lshut).forEach(function (r) { var c = lcl[String(r.j.id || "")], b = r.j.blocks, st = has(r.j.state) ? String(r.j.state) : isObj(b) && has(b.state) ? String(b.state) : "";
              var tx = (llead && has(r.j[llead]) ? String(r.j[llead]) + " · " : "") + ltext(r.j), nt = isObj(b) && has(b.ref) ? String(b.ref) : has(r.j.note) ? String(r.j.note) : "";
              lline(e, c ? "✓" : "○", tx, nt, c ? lword(2) + (has(c.option) ? " · " + c.option : "") : [st, has(lw[1]) && !(llead && st) ? lword(1) + " " + (sago(sms(r.at), lnow) || "") : ""].filter(has).join(" · "), c ? "shell-layer-row-closed" : "") });
          }
        } else if (lshape === "queue") {
          // words: title|On|you|queued by|for|blocks|from|Or say it|in your own words…|Answered|Undo|Sent|answered
          // A queue on this record: its items (newest per record and fact, a closed one taking it out) name another record (follow's
          // first field) and one fact on it (the second); the host read those records (rows of slot follow). Each entry is that
          // fact, said from where it is, ranked (an item's rank, 1 first); pick first: the top one as the heading; rest: the others;
          // answered: those answered today. Its options are pressed in place: the answer is written on the record it is on.
          var lff = String(lay.follow || "").split("."), lnf = lff[0] || "node", lwf = lff[1] || "id", lfo = {}, lqs = {}, lqe = [];
          lslot("follow").forEach(function (r) { lfo[String(r.j.key).toLowerCase()] = r.j });
          var lqi = (rows(p.rows) || []).filter(function (r) { var sl = val(r.slot); return sl === "items" || sl === "closed" })
            .map(function (r) { var j = sjson(r.json); return isObj(j) ? { j: j, slot: val(r.slot), at: val(r.at) } : null }).filter(Boolean)
            .sort(function (a, b) { return (sms(b.at) || 0) - (sms(a.at) || 0) });
          lqi.forEach(function (r) {
            var nk = String(r.j[lnf] || "").toLowerCase(), wk = String(r.j[lwf] || ""), qk = nk + "|" + wk; if (!nk || !wk || lqs[qk]) return; lqs[qk] = true;
            if (r.slot === "closed") return;
            var fr = lfo[nk]; if (!fr) return;
            var fs = Array.isArray(fr.facts) ? fr.facts : [], src = fs.filter(function (f) { return String(f.id) === wk && has(f.what) })[0];   // the fact itself: an id and what it is
            if (!src) return;
            var ans = fs.filter(function (f) { return has(f.wait) && String(f.wait) === wk })[0], shut = fs.some(function (f) { return String(f.id) === wk && !has(f.what) && !has(f.wait) });   // its id alone: closed
            var rk = parseInt(r.j.rank, 10);
            lqe.push({ q: r.j, src: src, fr: fr, ans: ans, shut: shut, rank: isFinite(rk) ? rk : 1e6, at: r.at });
          });
          lqe.sort(function (a, b) { return a.rank - b.rank || (sms(a.at) || 0) - (sms(b.at) || 0) });
          var lpk = String(lay.pick || "rest"), lday = new Date(lnow).toISOString().slice(0, 10);
          var lopenq = lqe.filter(function (x) { return !x.ans && !x.shut });
          var lsel = lpk === "first" ? lopenq.slice(0, 1) : lpk === "answered" ? lqe.filter(function (x) { return x.ans && String(x.ans._at || "").slice(0, 10) === lday }) : lopenq.slice(1);
          var LW = { say: lw[7] || "", ph: lw[8] || "", answered: lword(9), undo: lword(10), sent: lw[11] || "" };
          var lpress = function (box, li, x) {
            var o = Array.isArray(x.src.options) ? x.src.options.map(function (v) { return typeof v === "string" ? { label: v } : isObj(v) ? v : null }).filter(function (v) { return v && has(v.label) }) : [];
            var own = has(x.src.wkey) ? String(x.src.wkey) : String(x.fr.key) + "/" + String(x.src.id);
            if (o.length || LW.say) sanswer(li, box, o, String(x.fr.key), String(x.src.id), LW, own);
          };
          var lfrom = function (x) { return has(x.fr.from) ? String(x.fr.from) : String(x.fr.name || "") };
          var lkd = function (x) { var b = x.src.blocks; return has(x.src.kind) ? String(x.src.kind) : isObj(b) && has(b.kind) ? String(b.kind) : "" };
          if (lsel.length && lpk === "first") {
            var x0 = lsel[0], b0 = x0.src.blocks; e = lcard(lword(0));
            var h0 = e.appendChild(el("h2", "shell-layer-title")), fh = hrefOf(brain, String(x0.fr.key));
            var ha = h0.appendChild(el(fh ? "a" : "span", "")); ha.textContent = String(x0.src.what || MISSING); if (fh) ha.setAttribute("href", fh);
            var lon = has(x0.src.on) ? lword(1) + " " + (String(x0.src.on) === String(val(p.you)) ? lword(2) : String(x0.src.on)) : "";
            put(e, "p", "shell-layer-lede", [lon, lword(3) + " " + lword(4) + " " + lfrom(x0), isObj(b0) && has(b0.kind) ? lword(5) + " " + b0.kind + (has(b0.ref) ? " · " + b0.ref : "") : ""].filter(has).join(" · "));
            if (has(x0.q.why)) put(e, "p", "shell-layer-text", String(x0.q.why));
            lpress(e.appendChild(el("div", "shell-layer-act")), e, x0);
          } else if (lsel.length) {
            e = lcard(lword(0));
            lsel.forEach(function (x) {
              var li = e.appendChild(el("div", "shell-layer-entry")), row = lline(li, x.rank < 1e6 ? String(x.rank) : "·", "", lword(6) + " " + lfrom(x), lkd(x), x.ans ? "shell-layer-row-closed" : "");
              var fh2 = hrefOf(brain, String(x.fr.key)), it = row.children[1], a2 = el(fh2 ? "a" : "span", "shell-layer-what"); if (fh2) a2.setAttribute("href", fh2);
              a2.textContent = String(x.src.what || MISSING); it.insertBefore(a2, it.firstChild);
              if (x.ans) put(li, "p", "shell-layer-note", lword(12) + ": " + String(has(x.ans.option) && x.ans.option ? x.ans.option : "“" + String(x.ans.words || "") + "”"));
              else lpress(li.appendChild(el("div", "shell-layer-act")), li, x);
            });
          }
        } else if (lshape === "owners") {   // words: title|its checks|co|reviews|none. One row per owner the items name (at most two each): its name, the
          // items it owns first, those it shares as the second, and its reviews (reviews rows whose who is the owner's `from`)
          var lok = lkind("items"), lob = String(lay.by || "by"), lmo = {}, lfw = {};
          lslot("follow").forEach(function (r) { lfw[String(r.j.key).toLowerCase()] = r.j });
          lslot("marks").forEach(function (r) { var d = String(r.j[lok] || ""); if (d) (lmo[d] = lmo[d] || {})[String(r.j[lob] || "").toLowerCase()] = true });
          var losn = {}, lowners = [], lby2 = {};
          lslot("items").map(function (r) { return r.j }).filter(function (j) { var d = String(j.id || ""); if (!d || losn[d]) return false; return (losn[d] = true) })
            .sort(function (a, b) { return String(a.id).localeCompare(String(b.id), undefined, { numeric: true }) })
            .forEach(function (j) { var own = (Array.isArray(j.owner) ? j.owner : has(j.owner) ? [j.owner] : []).slice(0, 2).map(function (o) { return String(o).toLowerCase() });
              own.forEach(function (o, i) { if (!lby2[o]) { lby2[o] = { main: [], co: [] }; lowners.push(o) } lby2[o][i ? "co" : "main"].push((has(j.num) ? j.num : j.id) + ((lmo[String(j.id)] || {})[o] ? " ✓" : "")) }) });
          if (lowners.length) {
            e = lcard(lword(0)); var og = e.appendChild(el("div", "shell-layer-grid shell-layer-owners-grid"));
            ["", lword(1), lword(2), lword(3)].forEach(function (h) { put(og, "span", "shell-layer-head", h) });
            var lrv = lslot("reviews").map(function (r) { return r.j });
            lowners.forEach(function (o) {
              var f = lfw[o] || {}, nm = og.appendChild(el(hrefOf(brain, o) ? "a" : "span", "shell-layer-owner")); nm.textContent = String(f.name || o.slice(0, 8)); if (hrefOf(brain, o)) nm.setAttribute("href", hrefOf(brain, o));
              if (!f.name) snamed(nm, o, "");
              put(og, "span", "shell-layer-check", lby2[o].main.join(", ") || lword(4));
              put(og, "span", "shell-layer-check", lby2[o].co.join(", ") || lword(4));
              var rs = {}, rv = lrv.filter(function (w) { var k = String(w.id || ""); if (!has(f.from) || String(w.who) !== String(f.from) || (has(w.step) && w.step !== "review") || rs[k]) return false; return (rs[k] = true) });
              put(og, "span", "shell-layer-check", rv.length ? rv.map(function (w) { return String(w.work || w.id) + (has(w.state) ? " " + w.state : "") }).join(", ") : lword(4));
            });
          }
        } else if (lshape === "text") {   // words: title. The newest one's text
          var ltx = lslot("text").map(function (r) { return r.j }).filter(function (j) { return has(j.text) || has(j.what) })[0];
          if (ltx) { e = lcard(lword(0)); put(e, "p", "shell-layer-text", String(has(ltx.text) ? ltx.text : ltx.what)) }
        }
        // nothing for it yet: the block still draws, its title and the empty word, so the page shows its layer;
        // never .shell-empty, which would hide the quiet section that holds the role's blocks
        if (!e) { e = lcard(lword(0)); put(e, "p", "shell-layer-empty", LABELS_().nothing_yet || MISSING) }
      } else if (n.c === "kv") {
        // a row naming a source, <Kind>:<source> (the kind is not read): when its automations last ran, all ok
        // (statements.js lastRead, from their run facts); none, or one not ok, stays missing, with the run's error on hover
        var readRow = function (r, p) {
          var d = el("div", "shell-row"), gone = has(val(p.missing)) ? val(p.missing) : MISSING; put(d, "dt", "", val(r.label));
          var dd = put(d, "dd", has(val(p.missing)) ? "shell-kv-missing" : "", gone), ks = /^(?:[A-Z][A-Za-z0-9]{0,63}:)?([a-z0-9][a-z0-9-]{0,63})$/.exec(String(val(r.read))), src = ks ? ks[1] : "";
          var S = (typeof globalThis !== "undefined" && globalThis.shellStatements) || (typeof require === "function" ? require("./statements.js") : null);
          if (!src || !S || !brain) return d;
          S.lastRead(brain, { source: src }).then(function (t) {
            if (t && t.at !== null) { var iso = new Date(t.at).toISOString(); dd.textContent = WHEN.full(iso) || dateLabel(iso); dd.className = "" }
            else if (t && t.error) dd.setAttribute("title", t.error);
          }, function () {});
          return d;
        };
        e = el("dl", "shell-kv");
        var rs = rows(p.rows);
        if (!rs) put(e, "div", "shell-row", undefined);
        var kvList = function (v) { return Array.isArray(v) && v.some(function (x) { return isObj(x) && has(val(x.name)) }) };   // a row whose value is records: chips
        if (rs && p.dense === "on") rs = rs.filter(function (r) { var v = val(r.value); return kvList(v) || (hasValue(v) && !Array.isArray(v)) || (Array.isArray(v) && v.length && !v.every(isObj)) });
        if (rs && !rs.length && p.dense === "on") e = el("span", "shell-empty-quiet");
        else if (rs && rs.length && !has(val(p.missing)) && rs.every(function (r) { return !hasValue(val(r.value)) && !kvList(val(r.value)) })) {
          // nothing to show: one muted line, the page's labels then the missing mark, a fact and no more
          e = el("p", "shell-kv shell-kv-none" + (p.dense === "on" ? " shell-empty" : ""));   // dense and all empty: empty, so a quiet section is not drawn
          put(e, "span", "shell-kv-labels", rs.map(function (r) { return val(r.label) }).filter(has).join(", "));
          put(e, "span", "", undefined);
        }
        else rs.forEach(function (r) {
          if (has(val(r.read))) { e.appendChild(readRow(r, p)); return }   // when a source was last read: asked, then said
          var v = val(r.value);
          if (kvList(v)) {   // a label, then its records as chips, one line
            var dl0 = el("div", "shell-row shell-row-chips"); put(dl0, "dt", "", val(r.label)); var dd0 = dl0.appendChild(el("dd", "shell-ref-chips"));
            v.filter(function (x) { return isObj(x) && has(val(x.name)) && ["dropped", "merged"].indexOf(String(val(x.tone) || "")) < 0 }).forEach(function (x) {
              var h0 = hrefOf(brain, val(x.key)), st1 = String(val(x.tone) || ""), w1 = dd0.appendChild(el("span", "shell-ref-chip" + (st1 === "proposed" || st1 === "new" ? " shell-ref-chip-new" : "")));
              var sr1 = String(val(x.sort) || ""); if (/^[a-z]{1,20}$/.test(sr1)) w1.appendChild(el("span", "shell-ref-chip-dot shell-kind-" + sr1));
              var a1 = w1.appendChild(el(h0 ? "a" : "span", "shell-ref-chip-name")); if (h0) a1.setAttribute("href", h0); a1.textContent = String(val(x.name)) });
            e.appendChild(dl0); return;
          }
          // a part of a whole, in the page's own words: share is the page's own template ({n}, {of} and {p} the part, the whole and the percent) over out_of; low: a line the page gives, said when the
          // whole is at least low_min and the part under low_pct percent of it. Computed here, written nowhere; a whole of 0 says nothing
          var lowSay = null;
          if (has(val(r.share))) {
            var sn = String(v), so = String(val(r.out_of));
            if (/^\d{1,12}$/.test(sn) && /^\d{1,12}$/.test(so) && Number(so) > 0) {
              var sN = Number(sn), sO = Number(so), sP = Math.round(100 * sN / sO);
              if (has(val(r.low)) && sO >= Number(val(r.low_min) || 0) && 100 * sN < sO * Number(val(r.low_pct) || 0)) lowSay = String(val(r.low));
              v = String(val(r.share)).replace(/\{(n|of|p)\}/g, function (_, k) { return k === "n" ? sN.toLocaleString("en-GB") : k === "of" ? sO.toLocaleString("en-GB") : String(sP) });
            } else v = undefined;
          }
          if (has(val(r.field))) v = worded(val(r.field), v);
          if (val(r.as) === "clock" && secs(v) != null) v = durClock(secs(v));
          if (val(r.as) === "date" && has(v)) v = dateLabel(v);   // a time read as a date: 10 Dec, its year when not this one
          if (val(r.as) === "count") { if (String(v) === "0") v = has(val(p.missing)) ? "0" : undefined; else if (/^\d{1,12}$/.test(String(v))) v = Number(v).toLocaleString("en-GB") }   // a number of things: 1,140; none known, no row
          if (p.dense === "on" && !hasValue(v)) return;   // dense: a row with no value is left out
          if (!hasValue(v) && has(val(r.none)) && String(val(r.none_if)) === "0") v = val(r.none);   // known to be none: says so
          var gone = !hasValue(v) && has(val(p.missing)); if (gone) v = val(p.missing);   // said in the page's words, never a bare mark
          var rat = secs(val(r.at));   // a call's row with its moment: the link opens the call there
          var d = el("div", "shell-row"); put(d, "dt", "", val(r.label));
          var asw = gone ? "" : val(r.as), dd = put(d, "dd", gone ? "shell-kv-missing" : "", asw === "link" || ((asw === "lines" || asw === "names") && Array.isArray(v)) ? "" : v); e.appendChild(d);
          if (hasValue(v) && has(val(r.note))) { dd.setAttribute("title", String(val(r.note))); dd.className = "shell-kv-noted"; dd.tabIndex = 0 }   // what the value leaves out, on hover
          if (lowSay) put(dd, "span", "shell-kv-low", lowSay);   // the share is low: the page's line, under the value
          if (asw === "link") { dd.textContent = ""; dd.appendChild(webLink(v)) }
          else if (!gone && hasValue(v) && typeof val(r.opens) === "string" && UUID.test(val(r.opens))) {   // opens: the record the value is of (the call they last met in), its page a link
            var oh = hrefOf(brain, val(r.opens)); if (oh) { var oa = el("a", "shell-ref-name"); oa.setAttribute("href", oh); oa.textContent = dd.textContent; dd.textContent = ""; dd.appendChild(oa) }
          }
          else if (!gone && hasValue(v) && (typeof v === "string" || typeof v === "number") && has(val(r.href))) {   // the row's own pattern: its value, encoded, in an https link
            // the pattern's own scheme and host come before its first slot: the record fills a path or a fragment, never the site
            var hp = String(val(r.href)), hu = /^https:\/\/[^\s\/{}]+\.[^\s\/{}]+\/[^\s]*\{value\}/.test(hp) ? hp.split("{value}").join(encodeURIComponent(String(v))) : "";
            if (/^https:\/\/[^\s\/]+\.[^\s]+$/.test(hu)) { dd.textContent = ""; var ha = dd.appendChild(el("a", "shell-web-link")); ha.setAttribute("href", hu); ha.setAttribute("target", "_blank"); ha.setAttribute("rel", "noopener noreferrer"); ha.textContent = String(v) }
          }
          else if (asw === "lines" && Array.isArray(v)) { dd.textContent = ""; v.filter(has).forEach(function (x) { put(dd, "div", "", x) }) }   // a list, a line each
          else if (asw === "names" && Array.isArray(v)) {   // “Name — role (source)”, a line each: the name bold, the role after it, the source on hover, never inline
            dd.textContent = ""; dd.className = (dd.className ? dd.className + " " : "") + "shell-kv-names";
            namedLines(v, val(r.references)).forEach(function (entry) {
              var line = dd.appendChild(el("div", "shell-kv-name-line"));   // not put(): an empty text there draws the missing mark
              var href = entry.id && recordHref(entry.id);
              var name = put(line, href ? "a" : "b", "shell-kv-name" + (href ? " shell-wl shell-wl-prose" : ""), entry.name);
              if (href) { name.setAttribute("href", href); lineRefs.set(line, entry) }
              if (entry.role) put(line, "span", "shell-kv-role", " " + entry.role);
              if (entry.source) line.setAttribute("title", entry.source);
            });
          }
          // a value that is a record's id draws as that record's name, linked: read as the viewer looking, never guessed
          if (typeof v === "string" && UUID.test(v) && brain && typeof brain.ask === "function") {
            brain.ask("read", { key: v }).then(function (a) {
              if (!a || typeof a.name !== "string" || !a.name.trim()) return;
              var h = hrefOf(brain, v), x = el(h ? "a" : "span", "shell-ref-name"); x.textContent = a.name + (rat != null ? " \u00b7 " + durClock(rat) : "");
              if (h && rat != null) h += (h.indexOf("?") >= 0 ? "&" : "?") + "at=" + rat;
              if (h) x.setAttribute("href", h);
              dd.textContent = ""; dd.appendChild(x);
            }, function () {});
          }
        });
      } else if (n.c === "thread" && p.look === "cards" && isParts(rows(p.items))) {
        // a page's own parts (each row an anchor, the rows Contents lists: an article's sections) are the page's body, read as
        // one page: in their declared order, each an h2 its Contents links to, its markdown drawn (lists, bold, links)
        e = articleBody({ items: p.items, empty: p.empty, order_by: p.order_by, cite: p.cite, cites: p.cites, uncited: p.uncited, create: p.create });
      } else if (n.c === "thread") {
        var ts = rows(p.items), tonesOf = {}, whoOf = {}, plainName = function (s) { return String(s || "").replace(/\s*\([^)]*\)\s*$/, "").trim().toLowerCase() };   // the records its turns link: their tone, by id (new or proposed draws dashed)
        (rows(p.tones) || []).concat(rows(p.more_tones) || []).forEach(function (r) { if (isObj(r) && has(val(r.key))) { tonesOf[String(val(r.key)).toLowerCase()] = String(val(r.tone) || ""); var wn = plainName(val(r.name)); if (wn) whoOf[wn] = wn in whoOf && whoOf[wn] !== String(val(r.key)) ? "" : String(val(r.key)) } });   // two records of one name: neither
        var kindsOf = {};
        var namesOf = {};   // the names its turns may say plainly: one record each, two of one name neither
        (rows(p.kinds) || []).concat(rows(p.tones) || [], rows(p.more_tones) || []).forEach(function (r) { if (!isObj(r) || !has(val(r.key))) return; var n9 = plainName(val(r.name)), k9 = String(val(r.key)).toLowerCase();
          if (!/^(?:dropped|merged)$/.test(String(val(r.tone) || "")) && n9.length > 2 && n9.length <= 80 && !/[\[\]|]/.test(n9)) namesOf[n9] = n9 in namesOf && (!namesOf[n9] || namesOf[n9].id !== k9) ? null : { id: k9, name: String(val(r.name)).replace(/\s*\([^)]*\)\s*$/, "").trim() }; });
        (rows(p.kinds) || []).concat(rows(p.tones) || [], rows(p.more_tones) || []).forEach(function (r) { if (!isObj(r) || !has(val(r.key))) return; var sk = String(val(r.sort) || ""); if (/^[a-z]{1,20}$/.test(sk)) kindsOf[String(val(r.key)).toLowerCase()] = sk });
        if (ts && has(val(p.first_text))) {   // how it began, as the first row: when the record was made, by whom, from which call at its moment
          var fm0 = String(val(p.first_made) || subject || "").replace(/-/g, ""), fms = fm0.length === 32 && fm0.charAt(12) === "7" ? parseInt(fm0.slice(0, 12), 16) : NaN;
          ts = ts.concat([{ who: isFinite(fms) && fms > 0 ? new Date(fms).toISOString() : null, text: val(p.first_text), source: val(p.first_source), src: val(p.first_src), at: val(p.first_at) }]);
        }
        if (ts && p.undated === "hide") ts = ts.filter(function (r) { return WHEN.parse(val(r.who)) });
        if (ts && has(val(p.tiers))) ts = ts.map(function (r) { return Object.assign({}, r, { shell_tiers: val(p.tiers) }) });
        if (ts && has(val(p.field))) ts = ts.map(function (r) { return has(val(r.field)) ? r : Object.assign({}, r, { field: val(p.field) }) });   // every row's text in the page's words
        if (ts && has(val(p.sources))) {   // who wrote each row, in page words: Shell=by you|=by your agent ("" for any other)
          var smap = {}; String(val(p.sources)).split("|").forEach(function (x) { var i = x.indexOf("="); if (i >= 0) smap[x.slice(0, i)] = x.slice(i + 1) });
          ts = ts.map(function (r) { var sv = String(val(r.source) || ""), w = sv in smap ? smap[sv] : smap[""]; return has(w) ? Object.assign({}, r, { source: w }) : r });
        }
        if (ts && has(val(p.acts))) {   // what each row did, in page words: added=Added|removed=Removed (a space's Activity)
          var amap = {}; String(val(p.acts)).split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0) amap[x.slice(0, i)] = x.slice(i + 1) });
          ts = ts.map(function (r) { var av0 = String(val(r.act) || ""); return av0 in amap ? Object.assign({}, r, { act: amap[av0], said_act: amap[av0] }) : r });
        }
        // lines offered for the viewer to take (a page's From calls): adds maps what a taken line writes,
        // body key=row field; a line taken or skipped (taken holds its keys) is not offered again
        var offerMap = null, okey = function (r) { return [val(r.src), val(r.at), val(r.text)].map(function (x) { return has(x) ? String(x) : "" }).join("|") };
        if (ts && has(val(p.adds))) {
          offerMap = {}; String(val(p.adds)).split("|").forEach(function (x) { var i = x.indexOf("="); if (i > 0) offerMap[x.slice(0, i)] = x.slice(i + 1) });
          var taken0 = {}; (rows(p.taken) || []).forEach(function (r) { if (has(val(r.key))) taken0[String(val(r.key))] = 1 });
          ts = ts.filter(function (r) { return !taken0[okey(r)] });
        }
        if (ts && rows(p.hides)) {   // a line the viewer hid (its newest hidden / shown fact says hidden) is not drawn
          var hid0 = {}; rows(p.hides).forEach(function (r) { var k = String(val(r.key) || ""); if (k && !(k in hid0)) hid0[k] = val(r.what) === "hidden" });
          ts = ts.filter(function (r) { return !hid0[okey(r)] });
        }
        if (!ts || !ts.length) {
          e = emptyOr("div", "shell-thread", ts, p);
          if (p.ghost === "on" && ts) {   // still listening: two shimmering cards under the empty word, as turns will come
            e.className += " shell-ghosts";
            for (var gi = 0; gi < 2; gi++) { var gc = e.appendChild(el("div", "shell-ghost")); gc.setAttribute("aria-hidden", "true"); gc.appendChild(el("span", "shell-ghost-line")); gc.appendChild(el("span", "shell-ghost-line shell-ghost-short")) }
            heardOr(e);
          }
        }
        else if (p.look === "table") e = changeTable(ts, p);
        else if (p.look === "prose") { e = el("div", "shell-prose"); linked(e.appendChild(el("p", "")), val(ts[0].text), tonesOf, kindsOf, namesOf) }   // the newest (facts come newest first) says it
        else if (p.look === "cards") {   // a card a turn: who and what they did, the second at the right
          var tops = val(p.topics); tops = Array.isArray(tops) ? tops : typeof tops === "string" && tops ? tops.split(/\s*,\s*/) : [];
          // a moment is on a topic when it says so, or when its words hold the topic's words by their stems
          // (plug-and-play ~ plug and play, collaboration ~ collaborate)
          var norm = function (x) { return " " + String(x || "").toLowerCase().replace(/[-_/]+/g, " ").replace(/[^a-z0-9\u00c0-\u024f ]+/g, " ").replace(/\s+/g, " ") + " " };
          var stems = function (t) { return norm(t).trim().split(" ").filter(function (w) { return w.length > 2 && ["and", "the", "for", "with"].indexOf(w) < 0 })
            .map(function (w) { return w.length > 6 ? w.slice(0, w.length - 3) : w.length > 4 ? w.slice(0, w.length - 1) : w }) };
          var onTopic = function (r, t) {
            if (norm(val(r.topic)) === norm(t)) return true;
            var tx = norm(val(r.text)), ss = stems(t);
            return ss.length > 0 && ss.every(function (w) { return tx.indexOf(" " + w) >= 0 });
          };
          var chipsBox = null;
          if (tops.length) {   // the topics they raise, each with how many moments, a press narrows the cards to it (collaboration · 2)
            var wrap = el("div", "shell-xturns-wrap"); chipsBox = wrap.appendChild(el("div", "shell-topic-chips"));
          }
          e = el("ol", p.dense === "on" ? "shell-xturns shell-xturns-dense" : "shell-xturns");
          // a moment said again (the same call, second and speaker) is one card: the newest, which facts give first (a note
          // restated with its topic; facts are never edited)
          var once0 = {}; ts = ts.filter(function (r) {
            var s0 = val(r.src), a0 = val(r.at); if (!has(s0) || !has(a0)) return true;
            var k0 = s0 + "|" + a0 + "|" + (val(r.who) || ""); if (once0[k0]) return false; return (once0[k0] = true) });
          var srcs0 = {}; ts.forEach(function (r) { if (has(val(r.src))) srcs0[val(r.src)] = 1 });
          var fromMany = Object.keys(srcs0).length > 1;   // cards from many calls: their seconds don't order them; from one call they do
          // from many calls (an item's page): grouped by call, the newest call first (facts come newest first, so a call's first
          // appearance is its rank), the call's name once over its group, its quotes in the call's order
          var grank = {}, gn = 0; if (fromMany) ts.forEach(function (r) { var g0 = String(val(r.src) || ""); if (!(g0 in grank)) grank[g0] = gn++ });
          var lastG = null;
          ts.map(function (r, i) { return { r: r, i: i, g: fromMany ? grank[String(val(r.src) || "")] : 0, k: secs(val(r.at)) } }).sort(function (a, b) {   // in the call's order; a turn with no second keeps the facts' order, oldest first
            if (a.g !== b.g) return a.g - b.g;
            if (a.k == null || b.k == null) return a.k == null && b.k == null ? b.i - a.i : a.k == null ? 1 : -1;
            return a.k - b.k || b.i - a.i }).map(function (x) { return x.r }).forEach(function (r) {
            if (fromMany && String(val(r.src) || "") !== lastG) {   // the group's head: the call, a link to it
              lastG = String(val(r.src) || ""); var gh = e.appendChild(el("li", "shell-xturn-group")), gref = hrefOf(brain, lastG);
              var ga = gh.appendChild(el(gref ? "a" : "span", "")); if (gref) ga.setAttribute("href", gref); ga.textContent = has(val(r.source)) ? String(val(r.source)) : MISSING;
            }
            var li = e.appendChild(el("li", "shell-xturn")), hd = li.appendChild(el("div", "shell-xturn-head"));
            if (has(val(r.who))) { var wid = whoOf[plainName(val(r.who))], wh = wid ? hrefOf(brain, wid) : null, w = hd.appendChild(el(wh ? "a" : "span", "shell-person")); if (wh) w.setAttribute("href", wh); put(w, "span", "shell-av shell-av-named " + hue(String(val(r.who))), initials(String(val(r.who)))).setAttribute("aria-hidden", "true"); put(w, "span", "", val(r.who)); w.setAttribute("title", String(val(r.who))); if (!wh) personLink(brain, w, String(val(r.who))) }
            if (has(val(r.act))) put(hd, "span", "shell-xturn-act", val(r.act));
            var sa = secs(val(r.at)), sh = has(val(r.src)) ? hrefOf(brain, val(r.src)) : null;
            if (sh) {   // said in another call: its name and second, a link to that call at that second
              var sl = (fromMany && sa != null ? hd : li).appendChild(el("a", fromMany && sa != null ? "shell-xturn-at shell-xturn-at-link" : "shell-xturn-src")); sl.setAttribute("href", sh + (sa != null ? (sh.indexOf("?") >= 0 ? "&" : "?") + "at=" + Math.floor(sa) : ""));
              sl.textContent = fromMany && sa != null ? clock(sa) : (has(val(r.source)) ? String(val(r.source)) : "") + (sa != null ? (has(val(r.source)) ? " \u00b7 " : "") + clock(sa) : "");   // grouped: the call is the head, the card its second
            }
            if (sa != null && !sh) {   // its moment: a press plays the call from there in the transcript drawer
              var mo = hd.appendChild(el("button", "shell-xturn-at")); mo.type = "button"; mo.textContent = clock(sa);
              mo.setAttribute("aria-label", LABELS_().play_from + " " + clock(sa));
              (function (li, mo, sa) { mo.addEventListener("click", function () { playAt(li, sa) }) })(li, mo, sa);
            }
            var play0 = sa != null && !sh ? (function (li, sa) { return function () { playAt(li, sa) } })(li, sa) : null;
            if (p.dense === "on") {   // a headline and its gist: the first sentence, then the rest (a [[link]]'s words never split)
              var hg = headGist(val(r.text));
              linked(li.appendChild(el("p", "shell-xturn-text shell-xturn-headline")), hg[0], tonesOf, kindsOf, namesOf, play0);
              if (hg[1]) linked(li.appendChild(el("p", "shell-xturn-gist")), hg[1], tonesOf, kindsOf, namesOf, play0);
            } else linked(li.appendChild(el("p", "shell-xturn-text")), val(r.text), tonesOf, kindsOf, namesOf, play0);   // [[Name|<id>]] in a turn is that record, a chip linking to it
            li.shellRow = r;
            if (!offerMap && p.check === "on" && has(val(p.hide)) && subject && brain && typeof brain.write === "function") {   // a check closes it (a gap closed), logged as the hide is
              (function (r, li) {
                var ck = li.insertBefore(el("input", "shell-xturn-check"), li.firstChild); ck.type = "checkbox"; ck.setAttribute("aria-label", String(val(p.hide)) + ": " + String(val(r.text) || ""));
                ck.addEventListener("change", function () { ck.disabled = true;
                  touched(brain, subject, val(p.touch), val(r.text), [{ op: "fact", node: String(subject), body: { kind: "hidden", of: okey(r), why: String(val(p.hid) || val(p.hide)) + ": " + String(val(r.text) || "") }, source: "Shell" }]).then(function () {
                    if (typeof brain.fresh === "function") brain.fresh();
                    var wv = li.ownerDocument && li.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
                    function (err) { ck.disabled = false; ck.checked = false; put(li, "span", "shell-ref-said", notMoved(err)) }) });
              })(r, li);
            } else if (!offerMap && has(val(p.hide)) && has(val(p.menu)) && subject && brain && typeof brain.write === "function") {   // ⋯ › Hide: a wrong line, as the viewer, logged in History
              (function (r, li) {
                var mb = li.appendChild(el("button", "shell-xturn-menu")); mb.type = "button"; mb.textContent = String(val(p.menu)); mb.setAttribute("aria-label", String(val(p.menu_label) || val(p.hide)));   // at the card's top right, never a row of its own
                var hb = el("button", "shell-ref-move shell-xturn-hide"); hb.type = "button"; hb.textContent = String(val(p.hide)); hb.hidden = true; li.appendChild(hb);
                mb.addEventListener("click", function () { hb.hidden = !hb.hidden; mb.setAttribute("aria-expanded", hb.hidden ? "false" : "true") });
                hb.addEventListener("click", function () {
                  hb.disabled = true;
                  touched(brain, subject, val(p.touch), val(r.text), [{ op: "fact", node: String(subject), body: { kind: "hidden", of: okey(r), why: String(val(p.hid) || val(p.hide)) + ": " + String(val(r.text) || "") }, source: "Shell" }]).then(function () {
                    if (typeof brain.fresh === "function") brain.fresh();
                    var wv = li.ownerDocument && li.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
                    function (err) { hb.disabled = false; put(li, "span", "shell-ref-said", notMoved(err)) });
                });
              })(r, li);
            }
            if (offerMap && subject && brain && typeof brain.write === "function") {   // Add to page / Skip, written as the viewer
              var olab = {}; String(val(p.labels) || "").split("|").forEach(function (x) { var kv = x.split("="); if (kv.length === 2) olab[kv[0]] = kv[1] });
              var orow = el("div", "shell-offer");
              (function (r, orow) {
                var take = function (what) {
                  Array.prototype.slice.call(orow.querySelectorAll("button")).forEach(function (x) { x.disabled = true });
                  var ops = [];
                  if (what === "added") { var body = {}; Object.keys(offerMap).forEach(function (k) { var v0 = val(r[offerMap[k]]); if (has(v0)) body[k] = String(v0) }); ops.push({ op: "fact", node: String(subject), body: body, source: "Shell" }) }
                  if (what === "added" && has(val(p.adds_link))) String(val(p.adds_link)).split("|").forEach(function (x) {   // and the record it names (the speaker's Person)
                    var i = x.indexOf("="), lf = i > 0 ? x.slice(0, i) : "", lk = i > 0 ? x.slice(i + 1) : "";
                    if (has(val(r[lf])) && /^\d{1,4}$/.test(lk)) ops.push({ op: "link", src: String(subject), dst: String(val(r[lf])), kind: Number(lk) }) });
                  ops.push({ op: "fact", node: String(subject), body: { kind: "taken", of: okey(r), what: what }, source: "Shell" });
                  (what === "added" ? touched(brain, subject, val(p.touch), val(r.text), ops) : brain.write(ops)).then(function () {
                    if (typeof brain.fresh === "function") brain.fresh();
                    var wv = orow.ownerDocument && orow.ownerDocument.defaultView; if (wv && wv.location && typeof wv.location.reload === "function") wv.location.reload() },
                    function (err) { Array.prototype.slice.call(orow.querySelectorAll("button")).forEach(function (x) { x.disabled = false }); put(orow, "span", "shell-ref-said", notMoved(err)) });
                };
                var ab = orow.appendChild(el("button", "shell-ref-move shell-ref-move-main")); ab.type = "button"; ab.textContent = olab.add || MISSING; ab.addEventListener("click", function () { take("added") });
                var sb = orow.appendChild(el("button", "shell-ref-move")); sb.type = "button"; sb.textContent = olab.skip || MISSING; sb.addEventListener("click", function () { take("skipped") });
              })(r, orow);
              li.appendChild(orow);
            }
            if (has(val(r.source)) && !sh) put(li, "span", "shell-xturn-src", val(r.source));   // where it was said: the call, when the cards come from many
            if (sh && li.querySelector("a.shell-xturn-src")) li.insertBefore(li.querySelector("a.shell-xturn-src"), li.querySelector(".shell-offer"));   // under the words, above Add / Skip
          });
          if (chipsBox) {
            var lis = Array.prototype.slice.call(e.children), cur0 = null, cbtns = [];
            tops.forEach(function (t) {
              var n0 = lis.filter(function (li) { return onTopic(li.shellRow, t) }).length;
              if (!n0) { put(chipsBox, "span", "shell-chip", t); return }   // no moment on it yet: a plain chip, nothing to narrow to
              var b = chipsBox.appendChild(el("button", "shell-chip shell-topic-chip")); b.type = "button"; b.setAttribute("aria-pressed", "false");
              put(b, "span", "", t); put(b, "span", "shell-topic-n", String(n0));
              cbtns.push(b);
              b.addEventListener("click", function () {
                cur0 = cur0 === t ? null : t;
                cbtns.forEach(function (x) { x.setAttribute("aria-pressed", x === b && cur0 ? "true" : "false") });
                lis.forEach(function (li) { li.hidden = !!cur0 && !onTopic(li.shellRow, cur0) });
              });
            });
            wrap.appendChild(e); e = wrap;
          }
        }
        else if (p.by === "day") e = byDay(ts, p.order === "oldest", p.limit);
        else {
          // no row has who: the column is not laid out at all; when some rows have it, the others show the missing mark
          var anyWho = ts.some(function (r) { return has(val(r.who)) });
          e = el("ol", anyWho ? "shell-thread" : "shell-thread shell-no-who");
          ts.forEach(function (r) {
            var li = el("li", "");
            if (anyWho) put(li, "span", "shell-who", val(r.who));
            li.appendChild(line(r)); e.appendChild(li);
          });
        }
      } else if (n.c === "refs") {
        var xs = rows(p.items); if (xs) xs = xs.filter(function (r) { return has(val(r.key)) || has(val(r.name)) });   // a ref to nothing (no source yet) is no row
        if (xs) { var seen1 = {}; xs = xs.filter(function (r) { var k1 = has(val(r.key)) ? "k" + val(r.key) : null; if (!k1) return true; if (seen1[k1]) return false; return (seen1[k1] = true) }) }   // a record listed once, however many lines name it
        // where: field=v1|v2 keeps the rows whose field is one of those words (a meeting's items, one kind a group); unless: field=v1|v2 drops them
        [["where", true], ["unless", false]].forEach(function (wq) { var w0 = val(p[wq[0]]); if (!xs || !has(w0)) return; var m0 = /^([a-z_]{1,40})(?:=(.+)| (exists))$/.exec(String(w0)); if (!m0) return;
          if (m0[3]) { xs = xs.filter(function (r) { return has(val(r[m0[1]])) === wq[1] }); return }   // field exists: the rows where it is set (a pinned article)
          var vs0 = m0[2].split("|"); xs = xs.filter(function (r) { return (vs0.indexOf(String(val(r[m0[1]]) == null ? "" : val(r[m0[1]]))) >= 0) === wq[1] }) });
        if (xs && p.group_by === "day" && xs.length) {   // grouped by day: a small label a day, newest first as given, then that day's rows drawn as the list draws them
          var dk = [], dg = {}, dlab = {};
          xs.forEach(function (r) { var at = String(val(r.day) || val(r.at) || ""), k = WHEN.dayKey(at) || "";   /* day: the row's own time (a home block's time field), else its at */ if (!dg[k]) { dg[k] = []; dk.push(k); dlab[k] = k ? WHEN.day(at) : null } dg[k].push(r) });
          e = el("div", "shell-ref-days");
          dk.forEach(function (k) {
            var g = e.appendChild(el("div", "shell-ref-day"));
            if (dlab[k]) put(g, "p", "shell-ref-day-label", dlab[k]);
            var p1 = {}; Object.keys(p).forEach(function (x) { if (x !== "group_by") p1[x] = p[x] }); p1.items = dg[k];
            g.appendChild(node({ c: "refs", p: p1 }));
          });
        } else if (xs && p.look === "groups" && xs.length) {   // a line a group, its label, then its records as inline links
          var gw = {}, gorder = [], gstar = null;   // groups: sort=Label|sort2=Label2|*=Label for the rest, in this order
          String(val(p.groups) || "").split("|").forEach(function (x) { var i = x.indexOf("="); if (i <= 0) return; var k = x.slice(0, i), w = x.slice(i + 1); if (k === "*") gstar = w; else { gw[k] = w; gorder.push(k) } });
          var gx = {}; xs.forEach(function (r) { var s0 = String(val(r.sort) || ""), k = gw[s0] ? s0 : gstar != null ? "*" : s0; (gx[k] = gx[k] || []).push(r) });
          e = el("div", "shell-ref-groups");
          gorder.concat(gstar != null ? ["*"] : [], Object.keys(gx).filter(function (k) { return k !== "*" && gorder.indexOf(k) < 0 })).forEach(function (k) {
            if (!gx[k]) return;
            var row = e.appendChild(el("div", "shell-ref-group"));
            put(row, "span", "shell-ref-group-label", k === "*" ? gstar : gw[k] || k);
            var ln = row.appendChild(el("span", "shell-ref-group-links"));
            gx[k].forEach(function (r) {
              var h = has(val(r.key)) ? hrefOf(brain, val(r.key)) : null, t0 = String(val(r.tone) || "");
              var a = ln.appendChild(el(h ? "a" : "span", "shell-wl shell-wl-prose" + (t0 === "new" || t0 === "proposed" ? " shell-wl-new" : "")));
              if (h) a.setAttribute("href", h); if (has(val(r.sort))) a.setAttribute("data-kind", String(val(r.sort))); a.textContent = String(val(r.name) || MARK());
            });
          });
        } else if (xs && p.look === "chips" && xs.length) {   // a chip a record, its name the link
          // counts: the call's mentions (a fact each, item + at): a chip's ×n is how often it came up, newest first, the newest ringed
          var men = rows(p.counts), cnt = {}, last = {};
          var nk = function (x) { return String(x == null ? "" : x).toLowerCase().trim() };
          if (men) men.forEach(function (m) { var k = has(val(m.item)) ? String(val(m.item)) : "n:" + nk(val(m.name)); if (k === "n:") return; cnt[k] = (cnt[k] || 0) + 1; var a = String(val(m.at) || ""); if (!last[k] || a > last[k]) last[k] = a });
          var ck = function (r) { var k = String(val(r.key)); return cnt[k] ? k : "n:" + nk(val(r.name)) };
          if (men && men.length) xs = xs.slice().sort(function (a, b) { var la = last[ck(a)] || "", lb = last[ck(b)] || ""; return la < lb ? 1 : la > lb ? -1 : 0 });
          e = el("div", "shell-ref-chips-wrap");
          var dropping = p.drop === "on" && brain && typeof brain.write === "function" && typeof brain.byId === "function";
          var setState = function (keys, state) {   // the viewer's own press: the item's state, edited in place, a fact saying so
            return Promise.resolve(typeof brain.fresh === "function" && brain.fresh()).then(function () { return Promise.all(keys.map(function (k) { return brain.byId(String(k)) })) })
              .then(function (recs) { var ops = []; keys.forEach(function (k, i) { ops.push({ op: "edit", id: String(k), rev: recs[i] && recs[i].rev, set: { state: state } }); ops.push({ op: "fact", node: String(k), body: { kind: state, by: "person" }, source: "Shell" }) }); return brain.write(ops) });
          };
          if (has(val(p.head)) || has(val(p.keep_all))) {   // the check, inline: how many are new, then Keep all
            var hd = e.appendChild(el("div", "shell-ref-chips-head"));
            if (has(val(p.head))) put(hd, "span", "shell-ref-chips-say", String(xs.length) + " " + String(val(p.head)));
            if (has(val(p.keep_all)) && dropping) { var ka = hd.appendChild(el("button", "shell-ref-move shell-ref-move-main")); ka.type = "button"; ka.textContent = String(val(p.keep_all));
              ka.addEventListener("click", function () { ka.disabled = true; setState(xs.map(function (r) { return val(r.key) }), "kept").then(function () { var wv = e.ownerDocument && e.ownerDocument.defaultView; if (wv && wv.location) wv.location.reload() }, function () { ka.disabled = false }) }) }
          }
          var box = e.appendChild(el("div", "shell-ref-chips"));
          xs.forEach(function (r, i) { var k = String(val(r.key)), h = hrefOf(brain, k), st0 = String(val(r.tone) || ""), prop = st0 === "new" || st0 === "proposed";
            var w0 = box.appendChild(el("span", "shell-ref-chip" + (prop ? " shell-ref-chip-new" : "") + (i === 0 && p.newest === "on" && men && men.length ? " shell-ref-chip-newest" : "")));
            var srt = String(val(r.sort) || ""); if (/^[a-z]{1,20}$/.test(srt)) w0.appendChild(el("span", "shell-ref-chip-dot shell-kind-" + srt));
            var c = w0.appendChild(el(h ? "a" : "span", "shell-ref-chip-name")); if (h) c.setAttribute("href", h); c.textContent = String(val(r.name));
            var n0 = cnt[ck(r)] || (isFinite(Number(val(r.pill))) ? Number(val(r.pill)) : 0); if (n0 > 1) put(w0, "span", "shell-ref-chip-pill", "×" + n0);
            if (prop && dropping) { var x0 = w0.appendChild(el("button", "shell-ref-chip-drop")); x0.type = "button"; x0.textContent = "×"; x0.setAttribute("aria-label", (LABELS_().drop || "Drop") + " " + String(val(r.name)));
              x0.addEventListener("click", function () { x0.disabled = true; setState([k], "dropped").then(function () { w0.parentNode && w0.parentNode.removeChild(w0) }, function () { x0.disabled = false }) }) }
          });
        }
        else if ((!xs || !xs.length) && p.quiet === "on") e = el("span", "shell-empty-quiet");   // a second list with none: nothing
        else if (!xs || !xs.length) e = emptyOr("div", "shell-refs", xs, p);
        else if (p.look === "people" || p.look === "rows") {   // who a call is with: a card each, its face, its name the link, its line, what it is, and how to reach it
          e = el("ul", p.look === "rows" ? "shell-ref-rows" : "shell-ref-cards");   // rows: a line each, for a column
          xs.forEach(function (r) {
            var h = hrefOf(brain, val(r.key)), c = e.appendChild(el("li", "")).appendChild(el("div", (p.look === "rows" ? "" : "shell-ref-card ") + "shell-ref-who"));
            c.appendChild(avatarEl(String(val(r.name) || ""), val(r.img), val(r.shape) === "square", p.look === "rows" ? 28 : 40));
            var tx = c.appendChild(el("div", "shell-ref-text")), nm = tx.appendChild(el(h ? "a" : "span", "shell-ref-name"));
            if (h) nm.setAttribute("href", h); nm.textContent = String(val(r.name));
            if (hasValue(val(r.sub))) put(tx, "span", "shell-ref-sub", val(r.sub));
            if (p.look === "rows") {   // a small row: what it is shows on hover or focus, beside the name; no email
              var bs = val(r.badges); bs = (Array.isArray(bs) ? bs : []).filter(has).slice(0, 6);   // what matters most, dense; else the line
              if (bs.length || hasValue(val(r.line))) { var tp = bs.length ? c.appendChild(el("div", "shell-ref-tip shell-ref-tip-badges")) : put(c, "p", "shell-ref-tip", val(r.line));
                bs.forEach(function (b) { var m = /^(power|past|topic|care):\s*(.+)$/.exec(String(b)); put(tp, "span", "shell-mini" + (m ? " shell-mini-" + m[1] : ""), m ? m[2] : b) }); tp.id = "tip-" + String(val(r.key)); tp.setAttribute("role", "tooltip"); nm.setAttribute("aria-describedby", tp.id); if (!h) nm.tabIndex = 0 }
              return;
            }
            if (hasValue(val(r.line))) put(tx, "p", "shell-ref-line", val(r.line)).setAttribute("title", String(val(r.line)));   // five lines at most; all of it on hover
            ["email", "link"].forEach(function (k) { if (hasValue(val(r[k]))) tx.appendChild(webLink(val(r[k]))) });
          });
        }
        else if (p.look === "cards" || p.look === "checks") {   // a card each, two to a row; checks: a line each
          var checks = p.look === "checks";
          e = el("ul", checks ? "shell-ref-cards shell-ref-checks" : "shell-ref-cards" + (p.cover === "tone" ? " shell-ref-cards-cover" : p.cover === "none" ? " shell-ref-cards-nocover" : ""));
          // clamp: slot=n|…: each named slot of a card shows at most n lines (1–5), the rest on hover
          var clampOf = {}; String(val(p.clamp) || "").split("|").forEach(function (x) { var m = /^([a-z_]{1,20})=([1-5])$/.exec(x); if (m) clampOf[m[1]] = m[2] });
          var clampIn = function (card) { Object.keys(clampOf).forEach(function (k) { Array.prototype.slice.call(card.childNodes || []).concat(Array.prototype.slice.call((card.querySelector && card.querySelector(".shell-ref-who-row") || { childNodes: [] }).childNodes)).forEach(function (x) {
            if (new RegExp("(^| )shell-ref-" + k + "( |$)").test(x.className || "")) { x.className += " shell-clamp shell-clamp-" + clampOf[k]; if (x.setAttribute && x.textContent) x.setAttribute("title", String(x.textContent)) } }) }) };
          var toneOf = function (k) { var s0 = String(k || ""), h0 = 0; for (var i0 = 0; i0 < s0.length; i0++) h0 = (h0 * 31 + s0.charCodeAt(i0)) % 9973; return 1 + h0 % 5 };
          var moving = p.moves === "on" && brain && typeof brain.flow === "function" && typeof brain.move === "function";
          if (checks) xs = sameThing(xs, function (r, k) { return val(r[k]) });
          xs.forEach(function (r) {
            var h = hrefOf(brain, val(r.key)), li = e.appendChild(el("li", "")), a;
            if (moving && has(val(r.kind)) && has(val(r.stage))) {   // buttons never sit inside a link: the card is a box, its name the link
              a = li.appendChild(el("div", "shell-ref-card shell-ref-movable"));
              if (checks && r.shell_also) a.setAttribute("title", String(r.shell_also));
              if (hasValue(val(r.over))) put(a, "span", "shell-ref-over", val(r.over));   // what it is with, bold over its name (a record's company)
              var nm = a.appendChild(el(h ? "a" : "span", "shell-ref-name")); if (h) nm.setAttribute("href", h); nm.textContent = val(r.name);
              if (has(val(p.move)) && has(val(p.stages)) && typeof brain.write === "function") cardMove(a, r); else cardMoves(a, r);
            } else {
              a = li.appendChild(el(h ? "a" : "span", "shell-ref-card"));
              if (h) a.setAttribute("href", h);
              if (p.cover === "tone" && !checks) a.appendChild(el("span", "shell-ref-cover shell-tone-" + toneOf(val(r.key)))).setAttribute("aria-hidden", "true");   // a band in the record's own tone (cover=tone; none: no band)
              // on the band: the record's icon, bottom left, and its badge, top right (an icon, a count with its label); an icon only by
              // a name of the Shell's own set, the badge as text; the css shows them only where a band is drawn
              var cvi = val(r.cover_icon), cvb = val(r.cover_badge);
              if (!checks && p.cover !== "none" && ((typeof cvi === "string" && Object.prototype.hasOwnProperty.call(ICONS, cvi)) || hasValue(cvb))) {
                var cm = a.appendChild(el("span", "shell-ref-cover-marks"));
                if (typeof cvi === "string" && Object.prototype.hasOwnProperty.call(ICONS, cvi) && doc) cm.appendChild(iconOf(doc, cvi, 40)).setAttribute("class", "shell-icon shell-icon-" + cvi + " shell-ref-cover-icon");
                if (hasValue(cvb)) put(cm, "span", "shell-ref-cover-badge", String(cvb).slice(0, 40));
              }
              put(a, "span", "shell-ref-name", val(r.name));
            }
            if (hasValue(val(r.pill))) put(a, "span", "shell-ref-pill" + (val(r.tone) === "warn" ? " shell-ref-pill-warn" : val(r.tone) === "ok" ? " shell-ref-pill-ok" : ""), val(r.pill));   // a short state beside the name (No call in 20 days)
            if (has(val(p.next_label))) { if (hasValue(val(r.next))) put(a, "span", "shell-ref-next", String(val(p.next_label)) + ": " + String(val(r.next))); else put(a, "span", "shell-ref-next shell-ref-next-none", val(p.next_none)) }
            if (hasValue(val(r.sub)) && checks) { var sw0 = a.appendChild(el("span", "shell-person shell-check-who")); put(sw0, "span", "", val(r.sub)); personLink(brain, sw0, String(val(r.sub))) }
            else if (hasValue(val(r.sub))) { var sw = a.appendChild(el("span", "shell-person")); put(sw, "span", "shell-av shell-av-named " + hue(String(val(r.sub))), initials(String(val(r.sub)))).setAttribute("aria-hidden", "true"); put(sw, "span", "", val(r.sub)); personLink(brain, sw, String(val(r.sub))) }
            if (!checks) {   // a card of any record (a space, a pinned page): its line, its linked records as words in a sentence, its foot
              if (hasValue(val(r.line))) put(a, "p", "shell-ref-line", val(r.line));
              var fc = Array.isArray(r.faces) ? r.faces.map(function (x) { return x && typeof x.name === "string" ? x.name : x }).filter(function (x) { return typeof x === "string" && x.trim() }).slice(0, 5) : [];
              var lv = val(r.links), wordy = typeof lv === "string" || (Array.isArray(lv) && lv.every(function (x) { return x && typeof x.name === "string" }));
              // names: plain draws its linked records as words, links as links; with neither, a card that is a link on a home holds no links (its linked records are words)
              var quiet = wordy && (p.names === "plain" || (p.names !== "links" && String(a.tagName).toUpperCase() === "A" && doc && doc.body && typeof doc.body.getAttribute === "function" && doc.body.getAttribute("data-shell-home") === "on"));
              var wr = (fc.length || quiet) && hasValue(lv) ? a.appendChild(el("span", "shell-ref-who-row")) : a;
              if (fc.length) { var fw = wr.appendChild(el("span", "shell-ref-faces")); fw.setAttribute("aria-hidden", "true");   // who is in it: their faces, then their names
                fc.forEach(function (x) { put(fw, "span", "shell-av shell-av-named " + hue(x), initials(x)) }) }
              if (hasValue(lv)) { if (quiet) put(wr, "span", "shell-ref-links shell-ref-links-quiet", typeof lv === "string" ? lv.replace(/\[\[([^\[\]|]{1,80})\|[^\]]{1,60}\]\]/g, "$1") : lv.map(function (x) { return x.name.trim() }).filter(Boolean).join(", ")); else linked(wr.appendChild(el("p", "shell-ref-links")), lv, null, null, null, null) }
              if (hasValue(val(r.foot))) put(a, "span", "shell-ref-foot", val(r.foot));
              clampIn(a);
            }
            var rs = secs(val(r.at));
            if (rs != null) {   // its moment: on its call's page it plays from there; elsewhere it links to the call at that second
              var sh = hasValue(val(r.src)) ? hrefOf(brain, val(r.src)) : null, mw = a.appendChild(el("span", "shell-ref-moment"));
              if (sh) { var ml = mw.appendChild(el("a", "")); ml.setAttribute("href", sh + (sh.indexOf("?") >= 0 ? "&" : "?") + "at=" + Math.floor(rs));
                ml.textContent = (hasValue(val(r.src_name)) ? String(val(r.src_name)) + " \u00B7 " : "") + clock(rs);
                if (!hasValue(val(r.src_name)) && UUID.test(String(val(r.src))) && brain && typeof brain.ask === "function") (function (ml, rs, k) {   // no name came with it: read it, as the viewer
                  brain.ask("read", { key: k }).then(function (a0) { if (a0 && typeof a0.name === "string" && a0.name.trim()) ml.textContent = a0.name + " \u00B7 " + clock(rs) }, function () {}) })(ml, rs, String(val(r.src))) }
              else { var mb = mw.appendChild(el("button", "shell-xturn-at")); mb.type = "button"; mb.textContent = clock(rs);
                mb.setAttribute("aria-label", LABELS_().play_from + " " + clock(rs));
                (function (a, rs) { mb.addEventListener("click", function () { playAt(a, rs) }) })(a, rs) }
            }
          });
          function cardMove(card, r) {   // one Move press on an open card; a final card is muted
            brain.flow(val(r.kind)).then(function (flow) {
              var st = flow && flow.stages && flow.stages[val(r.stage)];
              if (st && st.kind === "final") { card.className += " shell-ref-final"; return }
              card.appendChild(movePop(brain, String(val(r.key)), String(val(p.move)), String(val(p.stages)), String(val(r.stage)), String(val(p.calls) || "")));
            }, function () {});
          }
          function cardMoves(card, r) {   // the card's Flow, read once per Type; nothing drawn when the Type has none. No checkbox
            brain.flow(val(r.kind)).then(function (flow) {
              if (!flow || !flow.stages || !flow.moves) return;
              var stage = val(r.stage), st = flow.stages[stage] || {}, names = Object.keys(flow.moves);
              var from = names.filter(function (m) { var mv = flow.moves[m]; return (mv.from || []).indexOf(stage) >= 0 && !mv.act && !mv.approval });   // a move that needs an approval is not a press
              var cap = function (m) { return m.charAt(0).toUpperCase() + m.slice(1) };
              var controls = function () { return Array.prototype.slice.call(card.childNodes).reduce(function (o, x) { return /shell-ref-moves/.test(x.className || "") ? o.concat(Array.prototype.slice.call(x.childNodes)) : o }, []) };
              var why0 = {}; String(val(p.reasons) || "").split(/\|(?=[a-z_]+=)/).forEach(function (x) { var q = x.indexOf("="); if (q > 0) why0[x.slice(0, q)] = x.slice(q + 1).split("|").filter(Boolean) });
              var ask = function (m, b) {   // a move that asks why first (Dismiss: Too vague...): its reasons as chips, the one pressed goes on the moved fact
                if (!why0[m] || !why0[m].length) return go(m, b);
                Array.prototype.slice.call(card.childNodes).forEach(function (x) { if (/shell-ref-why/.test(x.className || "")) card.removeChild(x) });
                var row = card.appendChild(el("div", "shell-ref-moves shell-ref-why"));
                why0[m].forEach(function (w) { var c = row.appendChild(el("button", "shell-ref-move")); c.type = "button"; c.textContent = w;
                  c.addEventListener("click", function () { go(m, c, w) }) }) };
              var go = function (m, b, why) {   // one press at a time: every control waits; a refusal puts the card back as it was and says so
                if (/shell-ref-busy/.test(card.className)) return;
                controls().forEach(function (x) { x.disabled = true }); card.className += " shell-ref-busy";
                Array.prototype.slice.call(card.childNodes).forEach(function (x) { if (/shell-ref-said/.test(x.className || "")) card.removeChild(x) });
                brain.move(val(r.key), m, flow, why).then(function () {   // drawn again at once from the move's stage, not on the next read
                  if (typeof brain.fresh === "function") brain.fresh();
                  Array.prototype.slice.call(card.childNodes).forEach(function (x) { if (/shell-ref-moves/.test(x.className || "")) card.removeChild(x) });
                  card.className = "shell-ref-card shell-ref-movable"; r.stage = flow.moves[m].to; cardMoves(card, r) },
                  function (err) { controls().forEach(function (x) { x.disabled = false });
                    card.className = card.className.replace(/ shell-ref-busy\b/, ""); put(card, "span", "shell-ref-said", notMoved(err)) }) };
              if (st.kind === "final") {   // done or dismissed: muted; done (a move into it from a taken stage) struck through
                card.className += " shell-ref-final" + (names.some(function (m) { var mv = flow.moves[m]; return mv.to === stage && !(mv.from || []).some(function (f) { return flow.stages[f] && flow.stages[f].start }) }) ? " shell-ref-struck" : "");
                return;
              }
              if (!from.length) return; var own = from.filter(function (m) { return !flow.moves[m].by }), bar = card.appendChild(el("div", "shell-ref-moves"));   // its moves as presses, the first the main one
              if (checks) {   // a box before the name for the first move (Accept: ticked), a small × at the end for the second (Dismiss)
                own.slice(0, 2).forEach(function (m, i) {
                  var b = i ? bar.appendChild(el("button", "shell-ref-move shell-check-x")) : card.insertBefore(el("button", "shell-ref-move shell-check-box"), card.firstChild);
                  b.type = "button"; b.textContent = ""; b.setAttribute("aria-label", cap(m) + ": " + String(val(r.name))); b.setAttribute("title", cap(m));
                  b.addEventListener("click", function () { ask(m, b) }) });
              } else
              own.forEach(function (m, i) { var b = bar.appendChild(el("button", i ? "shell-ref-move" : "shell-ref-move shell-ref-move-main")); b.type = "button"; b.textContent = cap(m);
                b.addEventListener("click", function () { ask(m, b) }) });
              if (own.length < from.length) bar.appendChild(refPress(doc, LABELS_().ask_agent || MARK(), String(val(r.key)), "update", "shell-ref-ask"));   // a move only its tool makes (by): the agent's, asked by ref
            });
          }
        }
        else {
          e = el("ul", "shell-refs");
          xs.forEach(function (r) {
            var li = el("li", ""), h = hrefOf(brain, val(r.key)), a = el(h ? "a" : "span", "shell-ref");
            if (h) a.setAttribute("href", h);
            var mk = a.appendChild(el("span", "shell-ref-mark" + typeClass(val(r.kind))));   // an initial in the linked Type's colour
            var icset = has(val(p.icon)) && typeof dep("words.js").shellIcons === "function" ? (dep("words.js").shellIcons() || {})[String(val(p.icon))] : null;
            mk.setAttribute("aria-hidden", "true");
            if (icset) { mk.className += " shell-ref-mark-icon"; mk.appendChild(glyphEl(icset)) }   // a call's mark: its icon, as the sidebar's; letters are for people
            else if (hasValue(val(r.img)) && picUrl(val(r.img))) { mk.className += " shell-ref-mark-img"; mk.appendChild(avatarEl(String(val(r.name) || ""), val(r.img), val(r.shape) === "square", 32)) }   // their photo or logo
            else if (has(val(r.name))) mk.setAttribute("data-initial", String(val(r.name)).trim().charAt(0).toUpperCase());
            var tx = a.appendChild(el("span", "shell-ref-text"));
            put(tx, "span", "shell-ref-name", val(r.name));
            if (hasValue(val(r.sub))) put(tx, "span", "shell-ref-sub", val(r.sub));   // the linked record's own line, when it has one
            li.appendChild(a); e.appendChild(li);
          });
        }
      }
      else if (n.c === "table") e = table(p);
      else if (n.c === "drawer") { drawers[p.id] = n; e = el("span", "shell-drawer-anchor"); e.hidden = true; anchors[p.id] = e; return e }   // drawn over the page when opened; its anchor ties it to this page
      else if (n.c === "transcript") e = transcript(p);
      else if (n.c === "sources" && Array.isArray(rows(p.items)) && !rows(p.items).length) e = el("span", "shell-empty-quiet");   // no source: no part
      else if (n.c === "sources") { var sx = srcItems(p); e = el("section", "shell-sources-box"); e.appendChild(sourcesHead(doc, sx)); e.appendChild(sources(doc, sx, null, null, SRC_ANCH)) }
      else if (n.c === "prose") { (function () {
          var po = { text: val(p.text), title: val(p.title), cites: citesOf(p.cites) }, pto = { href: function (id) { return linkOf(id, recordHref) },
            cite: function (id) { return pageSources()[id] ? pageHref("#src-" + id) : linkOf(id, recordHref) } };
          e = prose(doc, po, {}, pto);   // drawn Private, its cites plain, until they are read back
          if (!e) return; var box0 = e;
          citeReads(po.cites).then(function (got) { var e1 = prose(doc, po, got, pto); if (!e1) return; box0.textContent = ""; box0.className = e1.className; while (e1.firstChild) box0.appendChild(e1.firstChild) }, function () {});
        })();
        if (!e) { e = el("span", "shell-rprose-none"); e.hidden = true; return e } }
      else if (n.c === "people" || n.c === "links") e = asideList(n.c, p);   // a record's aside: Also at, Part of / Wiki / Linked from
      else if (n.c === "note") e = noteOf(p);   // a record's private note
      else if (n.c === "actions") e = actions(doc, (rows(p.items) || []).map(function (r) { var o = {}; ["name", "to", "who", "at", "src", "src_to", "src_icon", "proof", "proof_to"].forEach(function (k) { o[k] = val(r[k]) }); return o }),
        { avatar: avatarEl, href: function (to) { return linkOf(to, recordHref) } });   // a record page's Open actions
      else if (n.c === "lastcall") e = lastcall(doc, { title: val(p.title), at: val(p.at), to: val(p.to), icon: val(p.icon), quotes: (rows(p.quotes) || []).map(function (r) { return { text: val(r.text), who: val(r.who), at: val(r.at) } }) },
        { href: function (to) { return linkOf(to, recordHref) } });   // a record page's Last call card
      else if (n.c === "page") {
        // a fact's value as kv's rows say it: date (10 Dec, its year when not this one; no date, left out), count (1,140)
        var factAs = function (v, as) { if (!has(v)) return v; if (as === "date") return dateLabel(v) || undefined;
          if (as === "count" && /^\d{1,12}$/.test(String(v))) return Number(v).toLocaleString("en-GB"); return v };   // the record head, one row (head.js), its facts as Fields under it; Update is the page bar's
        var fr = rows(p.facts), pf = fr ? fr.map(function (r) { return { label: val(r.label), value: factAs(val(r.value), val(r.as)), group: val(r.group), dot: val(r.dot), to: val(r.to), pill: val(r.pill), image: val(r.image), image_shape: val(r.image_shape), aside: val(r.aside) } }) : val(p.facts);   // a list of pairs, or the old line
        e = HEAD().head(doc, {
          shortcuts: subject && brain && brain.shortcuts && p.shortcuts ?
            brain.shortcuts(subject, rows(p.shortcuts) || [], val(p.title), val(p.sub)) : null,
          title: val(p.title), sub: val(p.sub), image: val(p.image), square: val(p.image_shape) === "square", facts: pf,
          chips: (rows(p.chips) || []).map(function (r) { return { label: val(r.label), ref: val(r.ref) } }) },   // a chip with no ref: a plain tag
          { avatar: avatarEl, href: function (to) { return linkOf(to, recordHref) }, refPress: refPress, words: LABELS_() }) }
      else if (n.c === "press") {   // a top-level navigation to the core's connect press; only a Connection's name builds its address
        var cn = val(p.connection), ok_ = /^[a-z][a-z0-9-]{0,40}$/.test(String(cn));
        e = el(ok_ ? "a" : "span", "shell-press");
        if (ok_) e.setAttribute("href", "/api/connections/" + cn + "/connect");
        fill(e, val(p.label));
      }
      else if (n.c === "command") {   // a call through the core's connection door, as the viewer: brain.ask("connection")
        var among = has(val(p.among)) ? String(val(p.among)).split("|") : null;
        if (among && among.indexOf(String(val(p.when))) < 0) { e = el("span", "shell-command-off"); e.hidden = true; return e }
        e = el("div", "shell-command");
        var cArgs = {}; (Array.isArray(p.args) ? p.args : []).forEach(function (a) { if (isObj(a) && has(a.name)) { var v = val(a.value); if (has(v)) cArgs[String(a.name)] = v } });
        var cName = String(val(p.connection)), cCall = String(val(p.call)), askName = has(val(p.ask)) ? String(val(p.ask)) : null, box = null;
        var tKey = [subject, cName, cCall, askName].join("|");
        if (askName) { box = e.appendChild(el("input", "shell-command-box")); box.type = "text"; box.autocomplete = "off"; if (has(val(p.placeholder))) box.placeholder = String(val(p.placeholder)); box.value = TYPED[tKey] || ""; box.addEventListener("input", function () { TYPED[tKey] = box.value }) }
        var go = e.appendChild(el("button", "shell-command-go")); go.type = "button"; fill(go, val(p.label));
        var said = e.appendChild(el("div", "shell-command-said")); said.setAttribute("role", "status");
        if (ASKING[tKey]) { go.disabled = true; ASKING[tKey].then(function () { go.disabled = false }, function () { go.disabled = false }) }   // ASKING: its ask (and link) still under way, whatever is drawn again
        var press = function () {
          var a = {}; Object.keys(cArgs).forEach(function (k) { a[k] = cArgs[k] });
          if (box) { var t = box.value.trim(); if (!t) { said.textContent = box.placeholder || ""; box.focus(); return } a[askName] = t }
          if (!brain || typeof brain.ask !== "function" || go.disabled || ASKING[tKey]) return;   // a send of this page's still under way (its bar says “Asking…”): never a second
          go.disabled = true; said.textContent = ""; said.className = "shell-command-said";
          var sj = String(subject || ""), on = val(p.link) === "about" && UUID.test(sj) && typeof brain.arrived === "function" && typeof brain.write === "function";   // link: what it made is About this page's record, as a plan's own send links what it sent
          var asked = Promise.resolve().then(function () { return brain.ask("connection", { connection: cName, call: cCall, args: a }) });
          if (on) {   // a plan's bar on this page says “Asking…” until what it made is linked, then reads it afresh; a refused link says so there
            var linked = asked.then(function (r) { var left = 4, look = function () { return brain.arrived(r.id).then(function (nid) { return nid || --left <= 0 ? nid : look() }) }; return r && r.id != null ? look() : null })
              .then(function (nid) { if (!nid) return; var mine = PLAN_AT[sj] != null; if (mine) { SENT[sj] = String(nid); SENT_AT[sj] = Date.now(); PLAN_AT[sj] = 0 }
                return brain.write([{ op: "link", src: String(nid), dst: sj, kind: 103 }]).then(null, function (err) { delete SENT[sj]; throw err }) });
            if (PLAN_AT[sj] != null && !SENDING[sj]) { SENDING[sj] = linked; var over2 = function () { delete SENDING[sj] }; linked.then(over2, over2) } else linked.then(null, function () {});
          }
          var all = ASKING[tKey] = on ? Promise.all([asked, linked]) : asked, over3 = function () { if (ASKING[tKey] === all) delete ASKING[tKey]; go.disabled = false }; all.then(over3, over3);
          asked.then(function () {
            delete TYPED[tKey]; if (box) box.value = ""; said.textContent = on && SENDING[sj] ? "" : LABELS_().sent || "";   // the plan's bar says how it goes
            if (typeof brain.onSent === "function") try { brain.onSent() } catch (e1) {}
          }, function (err) {
            go.disabled = false; said.className = "shell-command-said shell-command-bad";
            said.textContent = err && err.connect ? (WORDS().SENTENCES || {}).connect_first : (LABELS_().refused || "") + (err && err.message ? ": " + String(err.message).slice(0, 200) : "");
            connectOffer(e, err);
          });
        };
        go.addEventListener("click", press);
        if (box) box.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); press() } });
      }
      else if (n.c === "statebar") e = liveBar(p, null, n.kids);
      else if (n.c === "modelaccess") {
        const access = {};
        for (const key of Object.keys(p)) access[key] = val(p[key]);
        access.rates = (rows(p.rates) || []).map(r => ({model:val(r.model), text:val(r.text)}));
        e = modelAccess(doc, brain, access);
      }
      else if (n.c === "live") e = live(doc, { jobs: (rows(p.jobs) || []).map(function (r) { var j = {}; ["stage", "beat", "said", "summary", "ref", "intent", "title"].forEach(function (k) { if (has(val(r[k]))) j[k] = String(val(r[k])) }); return j }), intent: has(val(p.intent)) ? String(val(p.intent)) : "", look: val(p.look) === "listen" || val(p.look) === "watch" ? String(val(p.look)) : "", target: has(val(p.target)) ? String(val(p.target)) : "", record: subject ? String(subject) : "",
        says: (rows(p.says) || []).filter(isObj).map(function (r) { var y = {}; ["value", "text", "press", "label", "mark"].forEach(function (k) { if (has(val(r[k]))) y[k] = String(val(r[k])) }); return y }), skip: has(val(p.skip)) ? String(val(p.skip)) : "" });
      else if (n.c === "concerns" || n.c === "nextsteps") {   // a page's boxes: they read for themselves, as the viewer looking
        var bxId = String(val(p.of) || subject || "").toLowerCase(), wd = WORDS(), bxWith = n.c === "concerns" ? { title: val(p.job), how: val(p.how) } : n.c === "nextsteps" ? val(p.how) : undefined;
        e = !UUID.test(bxId) || !brain || typeof brain.about !== "function" ? el("div", "shell-box-none") : BOXES()[n.c]({
          doc: doc, brain: brain, W: wd.SENTENCES, L: wd.LABELS, MISSING: MISSING, now: function () { return typeof brain.now === "function" ? brain.now() : Date.now() },
          href: function (id) { return hrefOf(brain, id) }, full: function (t) { return WHEN.parse(t) ? WHEN.full(t) : null }, day: function (t) { return WHEN.day(t) },
          time: function (ms) { return WHEN.time(new Date(ms).toISOString()) } }, bxId, bxWith);
      }
      else if (n.c === "contents") {
        // a page's parts as a numbered list of in-page links, nested by depth: each to its Section's id
        var cS = WORDS().SENTENCES || {}, cits = contentsRows(p);
        e = el("nav", cits.length ? "shell-contents" : "shell-empty"); if (has(cS.contents)) e.setAttribute("aria-label", cS.contents); if (!cits.length) e.hidden = true;
        if (cits.length) {
          put(e, "p", "shell-contents-title", cS.contents);
          var cdep = function (r) { return Math.max(1, Math.min(6, parseInt(String(val(r.depth) || "1"), 10) || 1)) };
          var cstack = [{ d: Math.min.apply(null, cits.map(cdep)), l: e.appendChild(el("ol", "shell-contents-list")), li: null }];
          cits.forEach(function (r) {
            var d = cdep(r), top = cstack[cstack.length - 1];
            while (cstack.length > 1 && top.d > d) { cstack.pop(); top = cstack[cstack.length - 1] }
            if (d > top.d && top.li) { cstack.push({ d: d, l: top.li.appendChild(el("ol", "shell-contents-list")), li: null }); top = cstack[cstack.length - 1] }
            var li = top.l.appendChild(el("li", "")), anc = String(val(r.anchor) || ""), ok0 = ANCHOR.test(anc);
            var a = li.appendChild(el(ok0 ? "a" : "span", "shell-contents-item"));
            if (has(val(r.n))) put(a, "span", "shell-contents-n", String(val(r.n)));
            put(a, "span", "shell-contents-text", String(val(r.title)));
            if (ok0) { a.setAttribute("href", "#shell-s-" + anc);
              // a folded part opens where it is
              a.addEventListener("click", function (ev) { var d0 = a.ownerDocument, to = d0 && typeof d0.getElementById === "function" && d0.getElementById("shell-s-" + anc); if (!to) return;
                if (ev && ev.preventDefault) ev.preventDefault(); to.className = to.className.replace(/ shell-folded\b/, ""); if (to.scrollIntoView) to.scrollIntoView({ block: "start" }) }) }
            top.li = li;
          });
        } else put(e, "p", "", undefined);
      }
      else if (n.c === "infobox") e = infobox(p);
      else if (n.c === "citations") {
        // the sources a text's [n] name, numbered: each #r<n>, its kind, its title as a link, when, the words quoted
        var ciS = WORDS().SENTENCES || {}, cis = (rows(p.items) || []).filter(function (r) { return /^\d{1,3}$/.test(String(val(r.n) || "").replace(/\D/g, "")) });
        e = el("ol", cis.length ? "shell-citations" : "shell-empty");
        if (!cis.length) put(e, "li", "", "empty" in p ? val(p.empty) : undefined);
        cis.forEach(function (r) {
          var cn = String(val(r.n)).replace(/\D/g, ""), li = e.appendChild(el("li", "shell-citation" + (has(val(r.stale)) ? " shell-citation-stale" : ""))); li.id = "r" + cn; li.setAttribute("value", cn);
          put(li, "span", "shell-citation-n", cn + ".");
          var ck = String(val(r.kind_) || "").toLowerCase().replace(/[^a-z_]/g, "");
          if (ck) put(li, "span", "shell-citation-kind shell-citation-kind-" + ck, has(ciS["cite_" + ck]) ? ciS["cite_" + ck] : ck.charAt(0).toUpperCase() + ck.slice(1));
          var ch = pageHref(val(r.href)) || recordHref(val(r.src)), cat = val(r.at), cs = secs(cat);
          // a call's moment: its page opened at that second
          if (ch && !/^https:/.test(ch) && cs != null && !WHEN.parse(String(cat))) ch += (ch.indexOf("?") < 0 ? "?" : "&") + "at=" + cs;
          var ct = li.appendChild(el(ch ? "a" : "span", "shell-citation-title")); ct.textContent = has(val(r.title)) ? String(val(r.title)) : MARK();
          if (ch) { ct.setAttribute("href", ch); if (/^https:/.test(ch)) { ct.setAttribute("target", "_blank"); ct.setAttribute("rel", "noopener noreferrer") } }
          if (has(cat)) { var cw = WHEN.parse(String(cat)) ? ((WHEN.day(String(cat)) || "") + " " + (WHEN.time(String(cat)) || "")).trim() : cs != null ? clock(cs) : "";
            if (cw) { var ctm = put(li, "time", "shell-citation-at", cw); if (WHEN.parse(String(cat))) ctm.setAttribute("datetime", String(cat).trim()) } }
          if (has(val(r.words))) put(li, "q", "shell-citation-words", String(val(r.words)));
          var rtb = has(val(r.tier)) ? tierBadge(doc, val(r.tier), bw()) : null; if (rtb) { li.appendChild(doc.createTextNode(" ")); li.appendChild(rtb) }   // Sources tier badge
          if (has(val(r.stale))) { li.appendChild(doc.createTextNode(" ")); li.appendChild(staleBadge(doc, true, typeof val(r.stale) === "string" ? val(r.stale) : null, null, bw())) }
          // whether it still holds (holds, changed what the article says), in the package's words
          if (has(val(r.state))) put(li, "span", "shell-citation-state", String(val(r.state)));
        });
      }
      else if (n.c === "text" && !has(val(p.value)) && rows(p.items)) e = articleBody(p);
      else if (n.c === "text") {
        var tv = val(p.value);
        e = el("div", has(tv) ? "shell-text-long" : "shell-empty");   // nothing written: empty, so a quiet section is not drawn
        if (!has(tv)) e.hidden = true;   // and takes no room: never a “—” line over an article with no hatnote
        else { var twl = { create: val(p.create), link: val(p.create_link), dir: val(p.create_dir) }; mdBlocks(tv).forEach(function (b) { e.appendChild(block(b, twl)) }) }
        if (has(tv) && has(val(p.cite))) try {   // a doc from research: [n] links its source; a claim with none is marked
          var cmap = {}; (rows(p.cites) || []).forEach(function (c) { var n0 = String(val(c.n) || "").replace(/\D/g, ""); if (!n0) return;
            var u0 = String(val(c.url) || ""), h0 = /^https:\/\//.test(u0) ? u0 : (has(val(c.src)) ? hrefOf(brain, val(c.src)) : null);
            if (h0 && !/^https:/.test(h0) && secs(val(c.at)) != null) h0 += (h0.indexOf("?") < 0 ? "?" : "&") + "at=" + secs(val(c.at));
            cmap[n0] = { title: String(val(c.title) || ""), href: h0 } });
          Array.prototype.forEach.call(e.querySelectorAll("p, li"), function (pe) {
            var cited = false, walk = function (nd) {
              Array.prototype.slice.call(nd.childNodes || []).forEach(function (ch) {
                if (ch.nodeType === 1 && ch.tagName !== "A" && ch.tagName !== "CODE") return walk(ch);
                if (ch.nodeType !== 3 || !/\[\d{1,3}\]/.test(ch.nodeValue)) return;
                var frag = doc.createDocumentFragment(), parts = String(ch.nodeValue).split(/(\[\d{1,3}\])/);
                parts.forEach(function (pt) { var m = /^\[(\d{1,3})\]$/.exec(pt);
                  if (!m) { if (pt) frag.appendChild(doc.createTextNode(pt)); return }
                  cited = true; var c = cmap[m[1]], sup = el("sup", "shell-cite"), a = sup.appendChild(el("a", ""));
                  // a source with no page of its own (no url, no call): its line in this page's Citations, #r<n>
                  // cite_to list: every [n] to its line, as an encyclopedia's ([n] to #r<n>)
                  var clist = val(p.cite_to) === "list", cto = c && c.href && !clist ? c.href : "#r" + m[1];
                  if (clist) sup.className += " shell-cite-mark";
                  a.textContent = clist ? "[" + m[1] + "]" : m[1]; a.setAttribute("href", cto); if (/^https:/.test(cto)) { a.setAttribute("target", "_blank"); a.setAttribute("rel", "noopener noreferrer") }
                  if (c && c.title) a.setAttribute("title", c.title); frag.appendChild(sup) });
                nd.replaceChild(frag, ch);
              });
            };
            walk(pe);
            if (!cited && String(pe.textContent || "").trim().length > 40) { pe.className += " shell-uncited"; if (has(val(p.uncited))) pe.setAttribute("title", String(val(p.uncited))) }
          });
        } catch (x) {}
      }
      else if (n.c === "board" || n.c === "tally") {
        var props = { kind: p.kind, by: p.by, items: rows(p.items) || [], rows: rows(p.rows) || [], empty: "empty" in p ? val(p.empty) : undefined };
        if (n.c === "board") props.items = kept.get(n) || [];   // only what drawableItems kept: never substrate or unowned
        var flow = p.kind ? flows[p.kind] || null : null;
        e = n.c === "board" ? BOARD.drawBoard(doc, BOARD.boardModel(props, flow)) : TALLY.drawTally(doc, TALLY.tallyModel(props, flow));
      }
      (n.c === "statebar" ? [] : n.kids || []).forEach(function (k) { e.appendChild(node(k)) });   // a statebar reads its states itself
      if (n.c === "text" && p.look === "note" && has(val(p.value))) e.className += " shell-text-note";   // a hatnote: For X, see Y
      if (n.c === "text" && p.look === "quote" && has(val(p.value))) e.className += " shell-text-quote";   // words said: set off as a quote
      if (n.c === "column" && ![].slice.call(e.children).some(function (c) { return !c.hidden })) e.hidden = true;   // nothing drawn: its room is the others'
      if (n.c === "tabs") {   // the bar: one press a tab; the one open is remembered for this page, else the first whose first holds
        var panes = [].slice.call(e.children).filter(function (c) { return c.shellTab }), mem = TABS && TABS.get(comp) || {}, tid = String(val(p.id));
        var bar = el("div", "shell-tabs-bar"); bar.setAttribute("role", "tablist"); e.insertBefore(bar, e.firstChild);
        var at0 = tabsAt(doc), pick = mem[tid] || (at0 ? TABS_AT[at0 + "#" + tid] : undefined), btns = [];
        // a tab with nothing drawn in it says so, never a blank pane
        panes.forEach(function (c) { if (![].slice.call(c.children).some(function (k) { return !k.hidden })) put(c, "p", "shell-empty shell-tab-empty", LABELS_().nothing_yet) });
        if (!panes.some(function (c) { return c.shellTab.label === pick })) pick = (panes.filter(function (c) { return c.shellTab.first })[0] || panes[0] || {}).shellTab;
        if (pick && typeof pick === "object") pick = pick.label;
        var show = function (label) {
          if (TABS) { var m = TABS.get(comp) || {}; m[tid] = label; TABS.set(comp, m) }
          if (at0) TABS_AT[at0 + "#" + tid] = label;
          panes.forEach(function (c, i) { var on = c.shellTab.label === label; c.hidden = !on; btns[i].setAttribute("aria-selected", on ? "true" : "false"); btns[i].tabIndex = on ? 0 : -1;
            btns[i].className = "shell-tab" + (on ? " shell-tab-on" : "") });
          tabDrawers();
        };
        panes.forEach(function (c, i) {
          var b = bar.appendChild(el("button", "shell-tab")); b.type = "button"; b.setAttribute("role", "tab"); btns.push(b);
          put(b, "span", "shell-tab-label", c.shellTab.label);
          if (c.shellTab.badge) put(b, "span", "shell-tab-badge", c.shellTab.badge);
          else if (c.shellTab.count) put(b, "span", "shell-tab-count", c.shellTab.count);
          else if (c.shellTab.note) put(b, "span", "shell-tab-note", c.shellTab.note);
          b.addEventListener("click", function () { show(c.shellTab.label) });
          b.addEventListener("keydown", function (ev) { var d = ev.key === "ArrowRight" ? 1 : ev.key === "ArrowLeft" ? -1 : 0; if (!d) return; ev.preventDefault();
            var j = (i + d + panes.length) % panes.length; show(panes[j].shellTab.label); btns[j].focus() });
        });
        tabsShown.push(function () { var on = panes.filter(function (c) { return !c.hidden })[0]; return on ? on.shellTab.drawers : null });
        show(pick);
      }
      if (n.c === "section") {   // drawn only while its when is among its words, and until its unless list holds a row
        var amg = has(val(p.among)) ? String(val(p.among)).split("|") : null, held = function (v) { var x = val(v); return Array.isArray(x) ? x.filter(function (r) { return isObj(r) || hasValue(r) }) : null },   // a list of rows, or of lines (a brief's)
          ul0 = held(p.unless), on0 = "once" in p ? held(p.once) : null;
        var rc = "recent" in p ? Date.parse(String(val(p.recent))) : null;   // a section about what follows an end: three hours, then gone
        var ah = "ahead" in p ? Date.parse(String(val(p.ahead))) : null, bh = "behind" in p ? Date.parse(String(val(p.behind))) : null;   // a call's time: before it (and an hour into it), or after
        var but0 = has(val(p.but)) ? String(val(p.but)).split("|") : null;
        if ((amg && amg.indexOf(String(val(p.when))) < 0) || (but0 && but0.indexOf(String(val(p.when) == null ? "" : val(p.when))) >= 0) || (ul0 && ul0.length) || ("once" in p && !(on0 && on0.length)) || ("until" in p && hasValue(val(p.until))) || (rc !== null && !(Date.now() - rc < 3 * 3600e3))
            || (ah !== null && !isNaN(ah) && Date.now() > ah + 3600e3) || (bh !== null && !(Date.now() > bh + 3600e3))) e.hidden = true;
      }
      // Count only rendered rows, after each list has applied its tag filter.
      if (n.c === "section" && p.look === "compact") {
        [].forEach.call(e.children, function (section) {
          if (section.hidden || !section.querySelectorAll) return;
          var title = section.firstElementChild;
          if (!title || title.getAttribute("role") !== "button" || title.querySelector(".shell-count")) return;
          var count = section.querySelectorAll(":scope > .shell-list-wrap > .shell-list > .shell-list-item").length;
          if (count) put(title, "span", "shell-count", count);
        });
      }
      // a quiet section with nothing in it is not drawn; nor one whose sections all drew hidden, which would be a bordered empty card
      if (n.c === "section" && (n.kids || []).length && n.kids.every(function (k) { return isObj(k) && k.c === "section" }) && [].every.call(e.childNodes || [], function (c) { return c.hidden || /shell-title/.test(c.className || "") })) e.hidden = true;
      if (n.c === "citations" && e.className === "shell-citations") citeChecks(e, p);   // each source: holds, or changed what the article says
      if (n.c === "section" && p.quiet === "on" && e.querySelector(".shell-empty") && !e.querySelector("li, tr, dd, .shell-text-long")) e.hidden = true;
      if (n.phone === "out" || n.phone === "only" || n.phone === "fold") {   // under 640 px (shell.css): left out, there alone, or folded to its title
        e.className += " shell-phone-" + n.phone;
        var pt = n.phone === "fold" && e.querySelector && e.querySelector(".shell-title");
        if (pt && pt.parentNode === e) {   // a real button, drawn and pressable only under 640 px (shell.css); the title stands above it on a wider screen
          var pb = el("button", "shell-phone-press"); pb.type = "button"; pb.setAttribute("aria-expanded", "false");
          put(pb, "span", "shell-phone-press-t", (pt.firstChild && pt.firstChild.nodeType === 3 ? pt.firstChild.textContent : String(val(p.title) || "")));
          var pcount = pt.querySelector && pt.querySelector(".shell-count"); if (pcount) put(pb, "span", "shell-count", pcount.textContent);
          e.insertBefore(pb, pt);
          (function (sec, b) { b.addEventListener("click", function () { var on = !/shell-phone-open/.test(sec.className);
            sec.className = on ? sec.className.replace(/ shell-folded\b/, "") + " shell-phone-open" : sec.className.replace(/ shell-phone-open\b/, ""); b.setAttribute("aria-expanded", on ? "true" : "false") }) })(e, pb) }
      }
      return e;
    }
    var tabsShown = [];
    function tabDrawers() {   // a docked drawer is shown only while the tab that holds it is open (a meeting's transcript, on Call)
      var st0 = OPEN && OPEN.get(comp); if (!st0 || !st0.panel) return;
      var off = tabsShown.some(function (f) { var ids = f(); return ids && ids.indexOf(st0.id) < 0 && holdsIn(st0.id) });
      st0.panel.hidden = off || !!st0.empty;   // nor while it holds nothing heard: its layout made no room for it, and it would cover the page's right edge
    }
    function holdsIn(id) { var y = false; (function w(k) { if (!isObj(k) || y) return; if (k.c === "tabs") { (function v(q) { if (!isObj(q)) return; if (q.c === "drawer" && q.p && String(q.p.id) === id) y = true; (q.kids || []).forEach(v) })(k) } (k.kids || []).forEach(w) })(comp.page); return y }
    var pageEl = node(comp.page);
    var st = OPEN && OPEN.get(comp);
    var moved = null;   // the open drawer's row as this draw reads it: when its call went live or ended, it is read again (and fed while live)
    if (st && st.row) (function walk(n) {
      if (!isObj(n) || moved) return;
      if (n.c === "table" && n.p && n.p.opens === st.id) (rows(n.p.rows) || []).forEach(function (r) { if (isObj(r) && String(r.key) === String(st.row.key)) moved = r });
      (n.kids || []).forEach(walk);
    })(comp.page);
    if (!st && !(SHUT && SHUT.get(comp))) Object.keys(drawers).some(function (id) {
      if (!(drawers[id].p && drawers[id].p.open === "first")) return false;
      var first = null;
      (function walk(n) { if (!isObj(n) || first) return; if (n.c === "table" && n.p && n.p.opens === id) first = (rows(n.p.rows) || [])[0] || null; (n.kids || []).forEach(walk) })(comp.page);
      if (first) { st = openDrawer(id, first); return true } return false;
    });
    if (st && moved && rowIn(st.id, moved, "streams") !== rowIn(st.id, st.row, "streams")) openDrawer(st.id, moved);
    else if (st) { if (moved) st.row = moved; anchorTo(st, anchors[st.id]); st.render = renderDrawer; renderDrawer(st) }   // a redraw keeps the open drawer, drawn by this paint with its row as now read
    tabDrawers();
    pageEl.shellOpen = function (id, row) { return openDrawer(id, row) };   // the page's own press, for tests and keyboard hosts
    return pageEl;
  }

  // each board's items as board.js's drawableItems keeps them; with no way to read the records, a board draws none
  function keptOf(comp, data, brain) {
    var out = new Map(), jobs = [];
    (function walk(n) {
      if (!isObj(n)) return;
      if (n.c === "board" && n.p) {
        var v = isRef(n.p.items) ? at(data[n.p.items.read], n.p.items.of) : n.p.items, items = Array.isArray(v) ? v.filter(isObj) : [];
        out.set(n, []);
        if (brain && typeof brain.byId === "function" && typeof brain.operator === "function")
          jobs.push(Promise.resolve(brain.operator()).then(function (op) { return BOARD.drawableItems(brain, n.p.kind, items, new Set([op])) })
            .then(function (k) { out.set(n, k) }, function () { out.set(n, []) }));
      }
      (n.kids || []).forEach(walk);
    })(comp.page);
    return Promise.all(jobs).then(function () { return out });
  }

  // the Flows the page's boards and tallies name, read as board.js reads them; none when the brain cannot say
  function flowsOf(comp, brain) {
    var kinds = {}, out = {};
    (function walk(n) { if (!isObj(n)) return; if ((n.c === "board" || n.c === "tally") && n.p && typeof n.p.kind === "string") kinds[n.p.kind] = 1; (n.kids || []).forEach(walk) })(comp.page);
    if (!brain || typeof brain.operator !== "function" || typeof brain.byKey !== "function") return Promise.resolve(out);
    return Promise.all(Object.keys(kinds).map(function (k) {
      return Promise.resolve().then(function () { return BOARD.readFlow(brain, k) }).then(function (f) { out[k] = f }, function () { out[k] = null });
    })).then(function () { return out });
  }

  function blockAt(comp, refusal) {   // "page.frame[2].section[0].refs.items[0]: …" -> the kids list holding page>2>0 and its index
    var path = String(refusal).split(":")[0].split("."), n = comp && comp.page, hold = null, i = -1;
    if (path[0] !== "page" || !isObj(n)) return null;
    for (var k = 1; k < path.length; k++) {
      var m = /^([a-z_]+)\[(\d+)\]$/.exec(path[k]);
      if (!m || !isObj(n) || n.c !== m[1] || !Array.isArray(n.kids) || !(+m[2] < n.kids.length)) break;
      hold = n.kids; i = +m[2]; n = n.kids[i];
    }
    return hold ? { list: hold, i: i } : null;
  }

  function draw(doc, comp, contract, brain, subject) {
    useBrain(brain);   // a ref press on this page files its job through this brain
    var refusals = check(comp, contract), cut = [];
    // a bad block is cut and stands as one line, never a blank page:
    // the block a refusal names is replaced by the Shell's stand-in, and the page is checked again
    for (var tries = 0; refusals.length && tries < 40; tries++) {
      var at = blockAt(comp, refusals[0]);
      if (!at) break;   // the page itself is wrong: refused as before
      if (tries === 0) comp = JSON.parse(JSON.stringify(comp)), at = blockAt(comp, refusals[0]);
      cut.push(refusals[0]); at.list[at.i] = { c: "shell_cant" };
      refusals = check(comp, contract);
    }
    if (cut.length && typeof console !== "undefined" && console.warn) console.warn("shell: blocks cut", cut);
    if (refusals.length) return Promise.resolve({ el: null, refusals: refusals });
    return Promise.all([fetchAll(comp, brain, subject), flowsOf(comp, brain)])
      .then(function (r) { return keptOf(comp, r[0], brain).then(function (k) { return { el: paint(doc, comp, r[0], brain, r[1], k, subject), refusals: [] } }) });
  }

  var WATCH_GAP = 10000;
  // a call changing state: while the page holds an element
  // marked data-settling (the call bar: sent, joining, waiting to be let in), changes are drawn within SETTLE_GAP and the page is asked
  // again every SETTLE_GAP even when the stream names nothing; at most SETTLE_MAX in a row, then WATCH_GAP as before
  var SETTLE_GAP = 2000, SETTLE_MAX = 180000;
  function settleGap(ms, max) { if (typeof ms === "number" && ms >= 0) SETTLE_GAP = ms; if (typeof max === "number" && max >= 0) SETTLE_MAX = max; return [SETTLE_GAP, SETTLE_MAX] }   // tests
  function settling(n) {
    // Inactive sections can contain status controls for unrelated records.
    if (!n || n.hidden) return false;
    if (n.getAttribute && n.getAttribute("data-settling") === "on") return true;
    var k = n.childNodes || n.children || [];
    for (var i = 0; i < k.length; i++) if (settling(k[i])) return true;
    return false;
  }
  function watchGap(ms) { if (typeof ms === "number" && ms >= 0) WATCH_GAP = ms; return WATCH_GAP }   // tests: the gap between stream redraws
  function watch(doc, target, comp, contract, brain, subject) {
    var stops = [], live = true, turn = 0;
    function redraw() {
      var mine = ++turn;
      return draw(doc, comp, contract, brain, subject).then(function (r) {
        if (!live || mine !== turn) return r;
        var before = mine > 1 ? texts(target) : null, kept = mine > 1 ? choices(target) : null;
        var win = doc && doc.defaultView, y0 = win && typeof win.scrollY === "number" ? win.scrollY : null;
        while (target.firstChild) target.removeChild(target.firstChild);
        if (r.el) { target.appendChild(r.el); if (kept) keepChoices(r.el, kept); fit(r.el); flash(r.el, before) }
        if (y0 != null && win.scrollY !== y0 && typeof win.scrollTo === "function") win.scrollTo(win.scrollX || 0, y0);   // a live redraw never moves the page
        settle(r.el);
        return r;
      });
    }
    var settleSince = 0, settleT = null;
    function settle(el) {   // the page holds a call changing state: ask again in SETTLE_GAP, for at most SETTLE_MAX in a row
      if (settleT) { clearTimeout(settleT); settleT = null }
      if (!live || !settling(el)) { settleSince = 0; return }
      if (!settleSince) settleSince = Date.now();
      if (Date.now() - settleSince >= SETTLE_MAX) return;
      settleT = setTimeout(function () {
        settleT = null;
        if (!live) return;
        if (!settling(el)) { settleSince = 0; return }
        lastAt = Date.now(); redraw();
      }, SETTLE_GAP);
    }
    // a change the stream names: drawn at once after a quiet while, else once more WATCH_GAP after the last drawing, however many
    // changes came between
    var lastAt = 0, held = null;
    function changed() {
      if (!live) return;
      var wait = lastAt + (settleSince && Date.now() - settleSince < SETTLE_MAX ? SETTLE_GAP : WATCH_GAP) - Date.now();
      if (wait <= 0) { lastAt = Date.now(); return redraw() }
      if (!held) held = setTimeout(function () { held = null; if (!live) return; lastAt = Date.now(); redraw() }, wait);
      return Promise.resolve(null);
    }
    stops.push(function () { if (held) { clearTimeout(held); held = null } if (settleT) { clearTimeout(settleT); settleT = null } });
    // a bar asks for its call again (liveBar's shell-recheck): forget what was read of it, then draw again; one at a time
    var rechecking = false;
    function recheck(ev) {
      if (!live || rechecking) return;
      var id = ev && ev.detail && ev.detail.id;
      if (id && typeof brain.forget === "function") brain.forget(String(id));
      rechecking = true; redraw().then(function () { rechecking = false }, function () { rechecking = false });
    }
    if (target && typeof target.addEventListener === "function") { target.addEventListener("shell-recheck", recheck); stops.push(function () { if (typeof target.removeEventListener === "function") target.removeEventListener("shell-recheck", recheck) }) }
    return redraw().then(function (r) {
      if (!r.refusals.length && typeof brain.watch === "function")
        Object.keys(comp.reads).forEach(function (n) {
          var rd = comp.reads[n];
          if (rd.watch) stops.push(brain.watch(rd.call, argsOf(rd.args, subject), changed));
        });
      return function stop() { live = false; stops.forEach(function (s) { if (typeof s === "function") s() }) };
    });
  }

  // a timeline bar's states, declared once: the order they are told in, each one's words (words.json labels) and its look
  // (shell.css .shell-timeline-<state>); the legend draws a swatch of each from this, the bars take the same class
  var STATES = ["waiting", "late", "running", "planned", "done"];
  // a job's few words on its bar: its short when it has one, else its title after a who's “Name:” and its first four words;
  // the whole title is on hover
  var JOINING = /^(a|an|the|so|to|of|on|in|at|by|for|and|or|with|from|as|is|are|be|it|its|that|this|into|onto|than|then|when|while|if|but|not|no)$/i;
  function shortLabel(short, label) {
    if (short != null && String(short).trim()) return String(short).trim();
    var t = String(label == null ? "" : label).trim(), c = t.indexOf(": ");
    if (c > 0 && c < 40 && t.slice(0, c).split(/\s+/).length <= 4 && t.length > c + 2) t = t.slice(c + 2);
    var w = t.split(/\s+/).map(function (x) { var p = x.split("/").filter(Boolean); return x.indexOf("/") >= 0 && p.length ? p[p.length - 1] : x });   // a path: its last part
    if (w.length <= 4) return w.join(" ");
    w = w.slice(0, 4); while (w.length > 1 && JOINING.test(w[w.length - 1].replace(/[,;:.-]+$/, ""))) w.pop();   // never ends on “so”, “to”, “the”
    return w.join(" ").replace(/[,;:.-]+$/, "");
  }
  // timeline: one row a lane (a person or a group), over one window that always holds now; each bar's left and width in % of it (pure, for the test).
  // opts.fold: a lane's name is cut at it (“Planting · review” → “Planting”); opts.top: lanes drawn first, whose planned job past its start waits on them
  function timelineModel(items, now, updated, staleMin, aheadMin, behindMin, trackPx, opts) {
    opts = opts || {};
    var t = function (v) { var x = Date.parse(String(v == null ? "" : v)); return isFinite(x) ? x : null };
    var on = function (v) { return v === true || v === "on" || v === "Yes" || v === "yes" || v === "done" };   // a mark: on, Yes or done
    var goes = function (v) { return v === true || v === "on" || v === "Yes" || v === "yes" || v === "running" };   // under way: on, Yes or running
    var fold = opts.fold ? String(opts.fold) : "", top = String(opts.top || "").split("|").map(function (s) { return s.trim() }).filter(Boolean);
    var bars = [], lanes = [], seen = {}, untimed = 0, lo = now, hi = now, newest = null;
    var saw = function (x) { if (x != null && x <= now && (newest == null || x > newest)) newest = x };
    (updated || []).forEach(function (r) { saw(t(r && r.at)) });
    (items || []).forEach(function (r) {
      var w = t(r.at); saw(w);
      if (r.off === true || r.off === "on" || r.off === "dropped") return;   // left out: no longer part of it
      var a = t(r.starts), b = t(r.ends), done = on(r.done), going = !done && goes(r.going), late = false;
      if (done && w != null) { b = w; if (a == null || a > b) a = b }   // finished: it ended when it was written done
      else if (going) {   // under way: it began when it was written going, and past its planned end it runs on to now
        if (w != null) a = w;
        if (a != null && (b == null || b < now)) { late = b != null; b = Math.max(now, a) }
      } else if (opts.slide && !done && a != null && b != null && a < now) {   // slide: planned, its start passed with no begin, is never left in the past:
        b = now + Math.max(b - a, 60e3); a = now; late = true;     // it slides to now, keeps its length, and is late
      }
      if (a == null || b == null || b < a) { untimed++; return }
      var pa = t(r.starts), pb = t(r.ends);   // as planned, for the lane's chain below
      var who = String(r.lane == null ? "" : r.lane), cut = fold ? who.indexOf(fold) : -1, lane = cut > 0 ? who.slice(0, cut).trim() : who;
      if (!seen[lane]) { seen[lane] = true; lanes.push(lane) }
      lo = Math.min(lo, a); hi = Math.max(hi, b);
      bars.push({ key: r.key, lane: lane, who: who, label: String(r.label == null ? "" : r.label), text: shortLabel(r.short, r.label), from: a, to: b, crit: on(r.crit), done: done, late: late, live: going, pa: pa, pb: pb,
                  waits: !done && !going && top.indexOf(lane) >= 0 && a <= now });   // a top lane's job past its start, not begun: it waits on them
    });
    if (opts.slide) {   // slide: each who's jobs that follow one another as planned stay a chain. A job not begun starts when the one
      // before it ends as drawn: later when that one runs late or started late (late, then), sooner when it finished early (never before now)
      var byWho = {};
      bars.forEach(function (x) { if (x.pa != null && x.pb != null) (byWho[x.who] = byWho[x.who] || []).push(x) });
      Object.keys(byWho).forEach(function (w) {
        var xs = byWho[w].sort(function (x, y) { return x.pa - y.pa || x.pb - y.pb }), prev = null;
        xs.forEach(function (x) {
          if (prev && !x.done && !x.live && x.pa >= prev.pb - 60e3 && x.pa <= prev.pb + 60e3) {   // it was planned to start as that one ends
            var at = Math.max(prev.to, now), len = Math.max(x.pb - x.pa, 60e3);
            if (at !== x.from) { x.from = at; x.to = at + len; x.late = at > x.pa; x.moved = true }
          }
          if (!prev || x.pb >= prev.pb) prev = x;
        });
      });
      bars.forEach(function (x) { lo = Math.min(lo, x.from); hi = Math.max(hi, x.to) });
    }
    lanes = top.filter(function (l) { return seen[l] }).concat(lanes.filter(function (l) { return top.indexOf(l) < 0 }));
    var lim = Number(staleMin) > 0 ? Number(staleMin) : 20, quiet = newest == null ? null : Math.floor((now - newest) / 60e3);
    // the window: from behind (15) min before now to ahead (75) min after it (ahead 0: from the first start to the last end), so
    // far jobs never squeeze the hour; the jobs wholly outside it are listed beside the lane, one crossing an edge is cut there
    var ahead = aheadMin == null || aheadMin === "" ? 75 : Number(aheadMin), behind = behindMin == null || behindMin === "" ? 15 : Number(behindMin);
    var win = ahead > 0;
    if (win) { lo = now - Math.max(behind, 0) * 60e3; hi = now + ahead * 60e3 }
    var span = Math.max(hi - lo, 60e3), pct = function (x) { return Math.round((x - lo) / span * 10000) / 100 }, PX = Number(trackPx) > 0 ? Number(trackPx) : 560;
    var px = function (ms) { return Math.round(ms / span * PX) }, wide = !win || ahead > 120;   // wide: the whole plan, or more than two hours ahead
    bars.forEach(function (x) {   // past the window: listed beside the lane; a wide view keeps its rows for open work, so done ones join the earlier list
      x.later = x.from >= hi && x.from > now; x.earlier = !x.later && ((x.to <= lo && x.to < now) || (wide && x.done)); x.cut = !x.later && !x.earlier && (x.to > hi || x.from < lo);
      x.a = Math.max(x.from, lo); x.b = Math.min(Math.max(x.to, x.from), hi);   // where it is drawn
      x.left = pct(x.a); x.width = Math.max(pct(x.b) - x.left, 0.5);
      // too narrow for its mark and a few letters (about 7 px a letter): a dot, its words beside it, who and what on hover
      x.need = 7 * x.text.length + 26; x.short = !x.later && !x.earlier && x.width / 100 * PX < Math.min(x.need, 90);   // 90 px or more: its words in it, cut, whole on hover
      x.state = x.done ? "done" : x.waits ? "waiting" : x.late ? "late" : x.live ? "running" : "planned" });   // one state a bar, drawn apart by fill and mark
    var RANK = { late: 4, waiting: 3, running: 2, planned: 1, done: 0 }, worst = function (xs) { return xs.reduce(function (w, x) { return RANK[x.state] > RANK[w.state] ? x : w }, xs[0]) };
    var later = {}, earlier = {}, clusters = [], rowsOf = {}, ROOM = 110, MAXR = Number(opts.rows) > 0 ? Number(opts.rows) : 3;
    lanes.forEach(function (lane) {
      var mine = bars.filter(function (x) { return x.lane === lane });
      later[lane] = mine.filter(function (x) { return x.later }).sort(function (x, y) { return x.from - y.from });   // past the right edge: a list beside the lane
      earlier[lane] = mine.filter(function (x) { return x.earlier }).sort(function (x, y) { return y.to - x.to });  // before the left: under its name
      var inw = mine.filter(function (x) { return !x.later && !x.earlier }).sort(function (x, y) { return x.a - y.a || x.b - y.b });
      // where it is drawn, with a dot keeping room for its words: parallel jobs of one who never draw on top of each other
      var reach = function (x) { return Math.max(x.b, x.a + (x.short ? span * (Math.min(x.need, ROOM) + 22) / PX : span * 20 / PX)) };
      // open jobs take the rows first, the done ones fill what is left: each the first row free where it is drawn
      var taken = [], frees = function (r, x) { return taken[r].every(function (y) { return reach(y) <= x.a || reach(x) <= y.a }) };
      inw.filter(function (x) { return !x.done }).concat(inw.filter(function (x) { return x.done })).forEach(function (x) {
        var i = 0; while (i < taken.length && !frees(i, x)) i++; (taken[i] = taken[i] || []).push(x); x.row = i });
      var placed = inw;
      if (taken.length > MAXR) {   // more than MAXR rows: the jobs past the last row but one gather on the last row, each run whose bars overlap one span
        var keep = inw.filter(function (x) { return x.row < MAXR - 1 }), over = inw.filter(function (x) { return x.row >= MAXR - 1 }).sort(function (x, y) { return x.a - y.a }), groups = [];
        var drawn = function (x) { return Math.max(x.b, x.a + span * 18 / PX) };   // by the bar alone, not the room for its words: a span never chains far jobs
        over.forEach(function (x) { var g = groups[groups.length - 1]; if (g && x.a < g.end) { g.xs.push(x); g.end = Math.max(g.end, drawn(x)) } else groups.push({ xs: [x], end: Math.max(drawn(x), x.a + span * 150 / PX) }) });   // a span's words (“12 jobs 09:10–11:40”) take about 140 px: what starts inside that joins it
        placed = keep.slice();
        groups.forEach(function (g) {
          if (g.xs.length === 1) { g.xs[0].row = MAXR - 1; placed.push(g.xs[0]); return }
          var c = { key: "span:" + g.xs[0].key, lane: lane, span: true, row: MAXR - 1, items: g.xs, from: Math.min.apply(null, g.xs.map(function (x) { return x.from })),
                    to: Math.max.apply(null, g.xs.map(function (x) { return x.to })), a: g.xs[0].a, b: Math.max.apply(null, g.xs.map(function (x) { return x.b })),
                    crit: g.xs.some(function (x) { return x.crit }), state: worst(g.xs).state, text: worst(g.xs).text };
          c.left = pct(c.a); c.width = Math.max(pct(c.b) - c.left, 0.5); c.short = false;
          g.xs.forEach(function (x) { x.folded = true; x.inSpan = c.key }); clusters.push(c); placed.push(c);
        });
      }
      rowsOf[lane] = Math.max(Math.min(taken.length, MAXR), 1);
      for (var r = 0; r < rowsOf[lane]; r++) {   // a dot's words go after it, up to the next job in its row; with too little room there, before it
        var row = placed.filter(function (x) { return x.row === r }).sort(function (x, y) { return x.a - y.a });
        var free = lo;   // left to right: where the row is free again, past the last job and the words after it, so no two dots claim one gap
        row.forEach(function (x, i) { if (!x.short) { free = Math.max(free, x.b); return }
          var after = px((i + 1 < row.length ? row[i + 1].a : hi) - x.b) - 12, before = px(x.a - free) - 12;
          x.before = after < Math.min(x.need - 26, 80) && before > after; x.room = Math.max(x.before ? before : after, 0);
          free = Math.max(free, x.b + (x.before ? 0 : (x.room + 12) * span / PX));
          if (x.room < 24 && px(x.b - x.a) >= 40) x.short = false });   // no room beside it but a bar wide enough for a few letters: its words in it, cut
      }
    });
    var two = function (n) { return ("0" + n).slice(-2) }, DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    var ticks;
    if (span <= 864e5) {   // round times: quarter hours, half past three hours, hours past six, two hours past twelve
      var step = span > 12 * 3600e3 ? 7200e3 : span > 6 * 3600e3 ? 3600e3 : span > 3 * 3600e3 ? 1800e3 : 900e3; ticks = [];
      for (var k = Math.ceil(lo / step) * step; k <= hi; k += step) { var dk = new Date(k); if ((pct(k) >= 4 && pct(k) <= 96) || k === lo || k === hi) ticks.push({ at: k, left: pct(k), label: two(dk.getHours()) + ":" + two(dk.getMinutes()) }) }   // a window's tick hard by its edge would sit on its neighbour
    }
    else {   // past a day: the reader's local midnights, labelled with the day alone; past a week, every second or third
      var m = new Date(lo); m.setHours(24, 0, 0, 0); var mids = [];
      for (; m.getTime() <= lo + span; m.setDate(m.getDate() + 1)) mids.push(m.getTime());
      var every = Math.max(1, Math.ceil(mids.length / 7));
      ticks = mids.filter(function (x, i) { return i % every === 0 }).map(function (x) { var d = new Date(x);
        return { at: x, left: pct(x), label: DAYS[d.getDay()] + " " + d.getDate() } });
    }
    var used = STATES.filter(function (s) { return bars.some(function (x) { return x.state === s }) });
    return { states: STATES, used: used, crit: bars.some(function (x) { return x.crit }), lanes: lanes, top: top, rows: rowsOf, win: win, bars: bars, spans: clusters, later: later, earlier: earlier,
             anyLater: lanes.some(function (l) { return later[l].length }), from: lo, to: hi, now: pct(now), untimed: untimed, pct: pct, ticks: ticks, days: span > 864e5,
             quiet: quiet, stale: quiet != null && quiet >= lim };
  }

  // THE MEETING SERVICES: one table, the platforms package's Declaration “platforms”, read from the record its install
  // writes (installed:platforms, field declares), and only when the operator wrote it (vouched, by the operator: sidebar.js
  // readInstalled). No table (that package not installed, or not the operator's record): no list and no link recognised, never one of ours.
  function platformsOf(brain) {
    if (!brain || typeof brain.byKey !== "function" || typeof brain.operator !== "function") return Promise.resolve(null);
    return Promise.all([brain.byKey("installed:platforms"), brain.operator()]).then(function (x) {
      var r = x[0], b = r && r.vouched === true && String(r.by) === String(x[1]) ? r.body : null;
      if (typeof b === "string") try { b = JSON.parse(b) } catch (e) { b = null }
      var t = isObj(b) && b.kind === "Installed" && isObj(b.declares) ? b.declares.platforms : null;
      return isObj(t) && Array.isArray(t.platforms) ? t : null;
    }, function () { return null });
  }
  // the service a link names: its host, or any subdomain of it, then a path (meet.google.com/abc, us02web.zoom.us/j/1); else null
  function platformOf(table, u) {
    var ps = table && Array.isArray(table.platforms) ? table.platforms : [];
    for (var i = 0; i < ps.length; i++) {
      var hs = isObj(ps[i]) && Array.isArray(ps[i].hosts) ? ps[i].hosts : [];
      for (var j = 0; j < hs.length; j++) {
        if (typeof hs[j] !== "string" || !hs[j]) continue;
        if (new RegExp("(^|[^A-Za-z0-9-])" + hs[j].replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\/.", "i").test(String(u || ""))) return ps[i];
      }
    }
    return null;
  }
  // a service's word on screen: its short label when it has one, else its label
  function platformWord(p) { return isObj(p) ? String(p.short || p.label || "") : "" }
  // every service's word, as one list: “A, B, C or D” (or: the joining word); no table: ""
  function platformList(table, or) {
    var ws = (table && Array.isArray(table.platforms) ? table.platforms : []).map(platformWord).filter(Boolean);
    return ws.length < 2 ? ws.join("") : ws.slice(0, -1).join(", ") + " " + String(or || "") + " " + ws[ws.length - 1];
  }
  // a sentence with {platforms} filled from the table; no table: the slot goes, and the space it leaves
  function withPlatforms(sentence, table, or) {
    return String(sentence || "").replace("{platforms}", platformList(table, or)).replace(/ {2,}/g, " ").trim();
  }
  // ── copy: the one way any press puts text on the clipboard (refPress, a drawer's Copy, the sidebar's and settings' Copy presses).
  // 1. navigator.clipboard.writeText; 2. where it is missing or refuses (an embedded webview with no
  // clipboard-write permission), a hidden textarea, select(), document.execCommand("copy"); 3. both failed: resolves false, and copyOrShow
  // shows the text itself in the pill (.shell-cpt-hand: “Copy this:” from the words, the text selectable as one piece and already
  // selected) so the viewer copies it by hand. Never silent.
  var HAND_MS = 20000;
  function navOf(doc) { var w = doc && doc.defaultView; return (w && w.navigator) || (typeof navigator !== "undefined" ? navigator : null) }
  function execCopy(doc, text) {
    if (!doc || typeof doc.execCommand !== "function" || !doc.createElement) return false;
    var was = doc.activeElement, t = doc.createElement("textarea"), ok = false;
    t.value = String(text); t.setAttribute("readonly", ""); t.setAttribute("aria-hidden", "true"); t.className = "shell-copy-src";
    (doc.body || doc.documentElement).appendChild(t);
    try { if (t.focus) t.focus(); if (t.select) t.select(); if (t.setSelectionRange) t.setSelectionRange(0, t.value.length); ok = !!doc.execCommand("copy") } catch (e) { ok = false }
    if (t.parentNode) t.parentNode.removeChild(t);
    try { if (was && was.focus) was.focus() } catch (e) {}
    return ok;
  }
  function copyText(doc, text) {
    var nav = navOf(doc), fall = function () { return execCopy(doc, text) };
    try {
      if (nav && nav.clipboard && typeof nav.clipboard.writeText === "function")
        return Promise.resolve(nav.clipboard.writeText(String(text))).then(function () { return true }, fall);
    } catch (e) {}
    return Promise.resolve(fall());
  }
  function copyByHand(doc, text) {   // the pill with the text itself, selected, for a copy by hand; it stays HAND_MS
    var old = doc.querySelector && doc.querySelector(".shell-cpt"); if (old && old.parentNode) old.parentNode.removeChild(old);
    var p = doc.createElement("div"); p.className = "shell-cpt shell-cpt-hand"; p.setAttribute("role", "status"); p.setAttribute("aria-live", "polite"); p.setAttribute("aria-atomic", "true");
    var w = p.appendChild(doc.createElement("span")); w.className = "shell-cpt-say"; w.textContent = String((WORDS().SENTENCES || {}).copy_by_hand || "");
    var x = p.appendChild(doc.createElement("span")); x.className = "shell-cpt-text"; x.textContent = String(text); x.setAttribute("tabindex", "0");
    var cl = p.appendChild(doc.createElement("button")); cl.className = "shell-cpt-close"; cl.type = "button"; cl.textContent = String((WORDS().SENTENCES || {}).close_mark || "");   // it covers the rows under it: a press takes it away
    cl.setAttribute("aria-label", String((LABELS_() || {}).close || "")); cl.setAttribute("title", String((LABELS_() || {}).close || ""));
    cl.addEventListener("click", function () { if (p.parentNode) p.parentNode.removeChild(p) });
    (doc.body || doc.documentElement).appendChild(p);
    try {
      var win = doc.defaultView, sel = win && win.getSelection ? win.getSelection() : doc.getSelection ? doc.getSelection() : null;
      if (sel && sel.selectAllChildren) { if (sel.removeAllRanges) sel.removeAllRanges(); sel.selectAllChildren(x) }
    } catch (e) {}
    setTimeout(function () { if (p.parentNode) p.parentNode.removeChild(p) }, HAND_MS);
    return p;
  }
  function copyOrShow(doc, text) {   // copyText, and the text by hand when it could not
    return copyText(doc, text).then(function (ok) { if (!ok) copyByHand(doc, text); return ok });
  }
  // a list card's foot while its next rows are read: two skeleton rows shaped as the list's first row (its
  // face round or square, none without one), the dots and the Shell's words; host.js more() puts it under the rows and takes it away
  // once there is no next page. aria-busy, named by the same words
  function moreFoot(doc, sample) {
    var W = LABELS_().loading_more || "", end = doc.createElement("div"), av0 = sample && sample.querySelector ? sample.querySelector(".shell-avatar-x") : null;
    var pic = av0 ? (/shell-avatar-sq/.test(av0.className) ? "" : " shell-sk-round") : " shell-sk-none";
    end.className = "shell-list-end shell-list-more"; end.setAttribute("aria-busy", "true"); end.setAttribute("aria-label", W);
    [["38%", "62%"], ["30%", "48%"]].forEach(function (w) {
      var sk = end.appendChild(doc.createElement("div")); sk.className = "shell-sk"; sk.setAttribute("aria-hidden", "true");
      var pi = sk.appendChild(doc.createElement("i")); pi.className = "shell-sk-pic" + pic;
      var ln = sk.appendChild(doc.createElement("span"));
      w.forEach(function (x) { var b = ln.appendChild(doc.createElement("i")); b.style.width = x });
    });
    var ml = end.appendChild(doc.createElement("div")); ml.className = "shell-more-l";
    var dots = ml.appendChild(doc.createElement("span")); dots.className = "shell-dots"; dots.setAttribute("aria-hidden", "true");
    for (var di = 0; di < 3; di++) dots.appendChild(doc.createElement("i"));
    ml.appendChild(doc.createTextNode(W));
    return end;
  }
  // the ref press (one for every page): files the agent's job itself, then copies one self-explaining line carrying the job's id
  // (SENTENCES.ref_job), so the agent reads the job and its practice instead of guessing
  // what a bare <ref_at>/<record id>/<intent> means. The tool that files a ref's job is data, never a name here: SENTENCES.ref_tool
  // for a record's ref, SENTENCES.ref_tool_list for a list's (list:<name>); both take {ref, about, intent}, and the same ref again
  // answers the same job (keyed by caller and ref). No brain, no such tool, or it refused: the line says which tool to call with the
  // ref (SENTENCES.ref_call), never a bare ref. It says so in the
  // copied pill (.shell-cpt): a green check that draws itself, then "Copied. Paste it to {agent} …" with the agent's name cycling
  // (SENTENCES.ref_agents); it rises in, leaves at 4.2 s (shell.css) and is taken away after REF_MS. Its own class, shell-cpt:
  // never the list row's chip (shell-ref-pill). Its word (label) is the caller's, from the words; intent: update | view | write | space | listen | watch.
  // The pill's sentence is the intent's (SENTENCES.ref_copied_<intent>: New view says “to make a new view”, Update “to update this page”);
  // a press that only copies a reference (Copy ref, a chip) passes say "ref_copied_to", the plain “Copied. Paste it to {agent}”.
  // A screen reader hears it once: the drawn words (the cycling names) are aria-hidden, and one plain sentence (“… your agent …”, the last
  // name) goes into the live region a tick after the pill is on the page, so it is an addition the reader announces; when the pill leaves
  // (REF_OUT_MS, with the CSS) the whole pill turns aria-hidden. The press itself reads SENTENCES.ref_done (“Copied ✓”) for REF_DONE_MS, then its word again.
  var REF_MS = 4800, REF_OUT_MS = 4200, REF_SAY_MS = 50, REF_DONE_MS = 4000, REF_INTENTS = { update: true, view: true, write: true, space: true, listen: true, watch: true, new: true };
  function refText(id, intent) { return String((WORDS().SENTENCES || {}).ref_at || "") + "/" + String(id) + "/" + String(intent) }
  function refSentence(intent, say) {   // the pill's sentence with {agent}: the caller's key, else the intent's, else the plain one
    var SN = WORDS().SENTENCES || {};
    return String(SN[say || ""] || SN["ref_copied_" + String(intent || "")] || SN.ref_copied_to || "");
  }
  function refPill(doc, text, ref, intent, say) {
    var old = doc.querySelector && doc.querySelector(".shell-cpt"); if (old && old.parentNode) old.parentNode.removeChild(old);
    var p = doc.createElement("div"); p.className = "shell-cpt"; p.setAttribute("role", "status"); p.setAttribute("aria-live", "polite"); p.setAttribute("aria-atomic", "true");
    if (ref) p.setAttribute("title", String(ref));
    var NS = "http://www.w3.org/2000/svg", s = doc.createElementNS ? doc.createElementNS(NS, "svg") : null;
    if (s) [["class", "shell-cpt-ok"], ["width", "16"], ["height", "16"], ["viewBox", "0 0 24 24"], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "2.6"],
     ["stroke-linecap", "round"], ["stroke-linejoin", "round"], ["aria-hidden", "true"], ["focusable", "false"]].forEach(function (a) { s.setAttribute(a[0], a[1]) });
    if (s) { var d = doc.createElementNS(NS, "path"); d.setAttribute("d", "M5 12.5l4.5 4.5L19 7.5"); s.appendChild(d); p.appendChild(s) }
    var SN = WORDS().SENTENCES || {}, to = refSentence(intent, say), at = to.indexOf("{agent}");
    var names = String(SN.ref_agents || "").split(",").map(function (x) { return x.trim() }).filter(Boolean);
    var t = p.appendChild(doc.createElement("span")), words = function (x) { var w = doc.createElement("span"); w.textContent = x; return w };
    var plain = String(text || "");
    if (at >= 0 && names.length) {
      t.appendChild(words(to.slice(0, at)));
      var a = t.appendChild(doc.createElement("span")); a.className = "shell-cpt-a";
      names.forEach(function (n) { var i = a.appendChild(doc.createElement("i")); i.textContent = n });
      t.appendChild(words(to.slice(at + 7)));
      plain = to.slice(0, at) + names[names.length - 1] + to.slice(at + 7);
    } else t.textContent = plain;
    t.setAttribute("aria-hidden", "true");   // drawn for the eye; the reader gets the plain sentence below, once
    var sr = p.appendChild(doc.createElement("span")); sr.className = "shell-cpt-sr";
    (doc.body || doc.documentElement).appendChild(p);
    setTimeout(function () { if (p.parentNode) sr.textContent = plain }, REF_SAY_MS);
    setTimeout(function () { p.setAttribute("aria-hidden", "true") }, REF_OUT_MS);
    setTimeout(function () { if (p.parentNode) p.parentNode.removeChild(p) }, REF_MS);
    return p;
  }
  // the brain a press files its job through: the frame's (sidebar mount) or the last page's drawn (draw); none: the fallback line
  var REF_BRAIN = null, REF_TOOL = /^[a-z][a-z0-9_]{0,60}$/;
  function useBrain(brain) { if (brain && typeof brain.tool === "function") REF_BRAIN = brain; return REF_BRAIN }
  function refTool(id) { var S = WORDS().SENTENCES || {}, t = String((/^list:/.test(String(id)) ? S.ref_tool_list : S.ref_tool) || ""); return REF_TOOL.test(t) ? t : "" }
  // the job's id in a tool's answer (tools/call's: structuredContent, else its text): its first step's node, made or found again
  function refJobId(j) {
    var o = j && j.structuredContent;
    if (!isObj(o) && j && Array.isArray(j.content)) try { o = JSON.parse(String((j.content[0] || {}).text || "")) } catch (e) { o = null }
    var r = isObj(o) && Array.isArray(o.results) ? o.results[0] : null, id = isObj(r) ? String(r.id || "").toLowerCase() : "";
    return UUID.test(id) ? id : "";
  }
  // -> Promise<{ ref, tool, job: the filed job's id, or "" }>: never rejects; a tool that has not answered in REF_JOB_MS is let go
  // (the copy waits no longer: the line then says which tool to call)
  var REF_JOB_MS = 3000;
  function refJob(id, intent) {
    var ref = refText(id, intent), tool = refTool(id), b = REF_BRAIN, none = { ref: ref, tool: tool, job: "" };
    if (!b || !tool) return Promise.resolve(none);
    var asked = Promise.resolve().then(function () { return b.tool(tool, { ref: ref, about: String(id), intent: String(intent) }) })
      .then(function (j) { return { ref: ref, tool: tool, job: refJobId(j) } }, function () { return none });
    return Promise.race([asked, new Promise(function (res) { setTimeout(function () { res(none) }, REF_JOB_MS) })]);
  }
  // the one line copied: the job's id and what to do with it; no job: which tool to call with the ref
  function refLine(o) {
    var S = WORDS().SENTENCES || {}, v = { job: o.job, ref: o.ref, tool: o.tool || "" },
      fill = function (t) { return String(t || "").replace(/\{(job|ref|tool)\}/g, function (m, k) { return v[k] }) };   // a function: no $& in a value is read
    return o.job && S.ref_job ? fill(S.ref_job) : S.ref_call && o.tool ? fill(S.ref_call) : o.ref;
  }
  // a text still to come (the job being filed): one ClipboardItem written inside the press, so a browser that keeps the press's
  // permission only until the first await (Safari) still takes it; else (or refused) the one copy helper, copyText, once it is known
  function copyLater(doc, textP) {
    var nav = navOf(doc), cb = nav && nav.clipboard, w = doc.defaultView || (typeof window !== "undefined" ? window : null), CI = w && typeof w.ClipboardItem === "function" ? w.ClipboardItem : null;
    var then = function () { return Promise.resolve(textP).then(function (t) { return copyText(doc, t) }) };
    // a write that never settles (a webview that neither grants nor refuses) is let go after the job's own wait and a little more,
    // and copied the plain way: a press never stays silent
    if (cb && typeof cb.write === "function" && CI)
      try {
        var wrote = Promise.resolve(cb.write([new CI({ "text/plain": Promise.resolve(textP).then(function (t) { return new Blob([t], { type: "text/plain" }) }) })])).then(function () { return true }, function () { return null });
        var late = new Promise(function (res) { setTimeout(function () { res(null) }, REF_JOB_MS + 1500) });
        return Promise.race([wrote, late]).then(function (ok) { return ok === true ? true : then() });
      } catch (e) {}
    return then();
  }
  // from: the pressed element; a filed job redraws the page it is on (shell-recheck: compose.watch draws again), so Live shows it
  function refCopy(doc, id, intent, say, from) {
    if (!id || !REF_INTENTS[intent]) return Promise.resolve(false);
    var said = (WORDS().SENTENCES || {}).ref_copied || LABELS_().copied, filed = refJob(id, intent), line = filed.then(refLine);
    return copyLater(doc, line).then(function (ok) {
      return Promise.all([filed, line]).then(function (r) {
        if (r[0].job && from && typeof from.dispatchEvent === "function")
          try { from.dispatchEvent(new (doc.defaultView || window).CustomEvent("shell-recheck", { bubbles: true, detail: { id: /^list:/.test(String(id)) ? null : String(id) } })) } catch (x) {}
        if (ok) refPill(doc, said, r[1], intent, say); else copyByHand(doc, r[1]);
        return ok;
      });
    });
  }
  // the press's word: its own span (.shell-ref-word), or the page bar's (.shell-bar-word); an icon press has none and only takes the class
  function refWord(b) {
    var ks = b.childNodes || b.children || [];
    for (var i = 0; i < ks.length; i++) { var k = ks[i], c = k && k.classList; if (c && (c.contains("shell-ref-word") || c.contains("shell-bar-word"))) return k }
    return null;
  }
  function refDone(b) {   // “Copied ✓” for REF_DONE_MS, then the press's own word again; a second press restarts the time
    var w = refWord(b), done = String((WORDS().SENTENCES || {}).ref_done || "");
    if (b.shellRefTimer) clearTimeout(b.shellRefTimer); else if (w) b.shellRefWord = w.textContent;
    if (w && done) w.textContent = done;
    if (b.classList) b.classList.add("shell-ref-done");
    b.shellRefTimer = setTimeout(function () {
      b.shellRefTimer = null; if (w && b.shellRefWord != null) w.textContent = b.shellRefWord;
      if (b.classList && b.classList.remove) b.classList.remove("shell-ref-done");
    }, REF_DONE_MS);
  }
  function refPress(doc, label, id, intent, cls, say) {
    var b = doc.createElement("button"); b.type = "button"; b.className = "shell-ref-btn" + (cls ? " " + cls : "");
    if (String(label || "")) { var w = doc.createElement("span"); w.className = "shell-ref-word"; w.textContent = String(label); b.appendChild(w) }
    b.setAttribute("data-ref", refText(id, intent));
    b.addEventListener("click", function (e) {
      if (e && e.preventDefault) e.preventDefault(); if (e && e.stopPropagation) e.stopPropagation();
      if (b.shellBusy) return Promise.resolve(false);
      // at once: the press says it is preparing while the job is filed (up to REF_JOB_MS)
      var S0 = WORDS().SENTENCES || {}, w0 = refWord(b), was = w0 && !b.shellRefTimer ? w0.textContent : null;
      b.shellBusy = true; b.setAttribute("aria-busy", "true"); if (b.classList) b.classList.add("shell-ref-wait");
      if (w0 && S0.ref_wait) w0.textContent = String(S0.ref_wait);
      var end = function () { b.shellBusy = false; if (b.removeAttribute) b.removeAttribute("aria-busy"); if (b.classList && b.classList.remove) b.classList.remove("shell-ref-wait"); if (w0 && was !== null) w0.textContent = was };
      return refCopy(doc, id, intent, say, b).then(function (r) {
        end();
        if (r) refDone(b);
        else if (w0 && S0.ref_hand) {   // by hand: the press points at the pill a while, never “Copied”
          var back = w0.textContent; w0.textContent = String(S0.ref_hand);
          setTimeout(function () { if (w0.textContent === String(S0.ref_hand)) w0.textContent = back }, REF_DONE_MS);
        }
        return r;
      }, function (x0) { end(); throw x0 });
    });
    return b;
  }
  // ── Live: one strip from the page record's open agent job, read generically from its rows (stage, beat, said, summary, ref, intent).
  // It redraws when the record's stream does; the one local timer re-derives it at the moment a beat goes stale or a summary's
  // time is up, never a fetch. stage waiting | claimed | done | failed | closed; a claimed job whose beat is older than LIVE_STALE_MS has stopped.
  var LIVE_STALE_MS = 90000, LIVE_DONE_MS = 10000, LIVE_OPEN = { waiting: true, claimed: true }, liveSeen = {};
  function liveJob(rows, intent) {   // the open one (waiting or claimed) first, else the first given; only intent's, when one is named
    var xs = (Array.isArray(rows) ? rows : []).filter(function (r) { return r && typeof r === "object" && (!intent || String(r.intent || "") === String(intent)) });
    return xs.filter(function (r) { return LIVE_OPEN[r.stage] })[0] || xs[0] || null;
  }
  // -> { state: none | waiting | updating | stopped | done | failed, said, summary, ref, next: ms until it changes by itself, or 0 }
  function liveState(job, now) {
    now = typeof now === "number" ? now : Date.now();
    if (!job || !job.stage) return { state: "none", next: 0 };
    var o = { said: String(job.said || ""), summary: String(job.summary || ""), ref: String(job.ref || ""), intent: String(job.intent || ""), title: String(job.title || ""), beat: String(job.beat || ""), next: 0 };
    if (job.stage === "waiting") o.state = "waiting";
    else if (job.stage === "claimed") {
      var t = Date.parse(job.beat || ""), age = isNaN(t) ? Infinity : now - t;   // no beat yet: not fresh, so stopped
      if (age > LIVE_STALE_MS) o.state = "stopped"; else { o.state = "updating"; o.next = LIVE_STALE_MS - age + 1 }
    }
    else if (job.stage === "failed") o.state = "failed";
    else if (job.stage === "done" && o.summary) {
      var k = o.ref + "\u0000" + o.summary + "\u0000" + String(job.beat || ""), first = liveSeen[k] || (liveSeen[k] = now), left = LIVE_DONE_MS - (now - first);
      if (left > 0) { o.state = "done"; o.next = left } else o.state = "none";
    }
    else o.state = "none";
    return o;
  }
  // o: { jobs: rows, intent, look: "listen" | "watch" | "", target: the record whose ref every press copies, else record: the page's own } -> an element,
  // redrawn in place when its state turns. Resume, Retry and the ask copy <ref_at>/<this record>/<the job's intent>, never the job's stored ref;
  // an intent refCopy does not take draws no press. Its timer stops once the element has left the page.
  function live(doc, o) {
    o = o || {};
    var e = doc.createElement("div"), timer = null, rec = String(o.target || o.record || "");
    function put(tag, cls, text) { var x = doc.createElement(tag); if (cls) x.className = cls; x.textContent = String(text); e.appendChild(x); return x }
    function again(intent, label) {   // Resume, Retry: this record's ref for the job's intent, through refCopy
      if (!rec || !REF_INTENTS[intent]) return null;
      var b = refPress(doc, label, rec, intent, "shell-jl-again"); e.appendChild(b); return b;
    }
    function later() { timer = null; if (typeof e.isConnected === "boolean" && !e.isConnected) return; draw() }   // gone from the page: stop
    function draw() {
      while (e.firstChild) e.removeChild(e.firstChild);
      // its words are its says (the package's): the first row whose value holds the job's state and whose every slot has a value, so a job
      // with no title or no beat time falls to the next; press is again (the job's own intent ref) or ask (target's ref for this intent),
      // mark on its dot; no row, no strip. skip: the intents it leaves to their own rows. look is its layout only
      var skip = String(o.skip || "").split("|").filter(Boolean);
      var jobs0 = (Array.isArray(o.jobs) ? o.jobs : []).filter(function (j) { return !j || skip.indexOf(String(j.intent || "")) < 0 });
      var st = liveState(liveJob(jobs0, o.intent)), tt = String(st.title || "").trim().charAt(0) === "@" ? "" : String(st.title || "").trim(), at = st.beat ? WHEN.time(st.beat) || "" : "";
      var slot = { said: st.said, summary: st.summary, title: tt, t: at };
      var say = (Array.isArray(o.says) ? o.says : []).filter(function (r) {
        if (!r || String(r.value || "").split("|").indexOf(st.state) < 0 || !String(r.text || "")) return false;
        return (String(r.text).match(/\{(said|summary|title|t)\}/g) || []).every(function (m) { return !!slot[m.slice(1, -1)] });
      })[0];
      var look = o.look === "listen" || o.look === "watch" ? " shell-jl-" + o.look : "";
      e.className = "shell-jl shell-jl-" + st.state + look; e.setAttribute("data-state", st.state);
      if (!say || (say.press === "ask" && !(rec && REF_INTENTS[o.intent]))) e.hidden = true;   // a ref as its title is no title (its one rule of words)
      else {
        e.hidden = false;
        if (say.mark === "on") { put("span", "shell-jl-dot", "\u25cf").setAttribute("aria-hidden", "true"); e.className += " shell-jl-on" }
        put("span", "shell-jl-text", String(say.text).replace(/\{(said|summary|title|t)\}/g, function (m, k) { return slot[k] }));
        if (say.press === "again" && rec && REF_INTENTS[st.intent || o.intent]) { put("span", "shell-jl-sep", "\u00b7"); again(st.intent || o.intent, say.label || "") }
        else if (say.press === "ask") { put("span", "shell-jl-sep", "\u00b7"); e.appendChild(refPress(doc, say.label || "", rec, o.intent, "shell-jl-ask")) }
      }
      if (timer) clearTimeout(timer);
      timer = st.next ? setTimeout(later, st.next) : null;
    }
    draw();
    return e;
  }
  // ── the generic parts: Badge, Statement, Sources. Driven by fields on the read, never per page; text only (textContent) ──
  // Badge: a grey text badge (Private, Public) or a status dot; the one danger colour (amber, the palette warning) only when danger is true. Its detail
  // shows on hover; a tap (press) opens the same detail pinned, as a small sheet on touch. detail: words; update: { id, label } adds the
  // ref press (intent update) inside the detail.
  function badge(doc, o) {
    o = o || {};
    if (!o.dot && (o.text == null || String(o.text).trim() === "")) return null;   // no text and no dot: no badge at all (nor its detail); callers skip null
    var b = doc.createElement("span"); b.className = "shell-badge" + (o.dot ? " shell-badge-dot" : " shell-badge-text") + (o.danger ? " shell-badge-danger" : "");
    if (o.dot) { b.setAttribute("role", "img"); if (o.label) b.setAttribute("aria-label", String(o.label)) } else b.textContent = String(o.text || "");
    var has1 = o.detail != null && String(o.detail) !== "";
    if (!has1 && !o.update) return b;
    b.tabIndex = 0; b.setAttribute("aria-expanded", "false");
    var tip = null, pinned = false, open = function (on) {
      if (on && !tip) {
        tip = b.appendChild(doc.createElement("span")); tip.className = "shell-badge-detail"; tip.setAttribute("role", "dialog");
        if (has1) { var t = tip.appendChild(doc.createElement("span")); t.className = "shell-badge-words"; t.textContent = String(o.detail) }
        if (o.update && o.update.id) tip.appendChild(refPress(doc, o.update.label || "", o.update.id, "update", "shell-badge-update"));
      }
      if (tip) { tip.hidden = !on; tip.className = "shell-badge-detail" + (pinned ? " shell-badge-sheet" : "") }
      b.setAttribute("aria-expanded", on ? "true" : "false");
    };
    b.addEventListener("mouseenter", function () { open(true) }); b.addEventListener("mouseleave", function () { if (!pinned) open(false) });
    b.addEventListener("click", function (e) { if (e && e.stopPropagation) e.stopPropagation(); pinned = !(pinned && tip && !tip.hidden); open(pinned) });
    b._open = open;
    return b;
  }
  function bw(words) { var S = WORDS().SENTENCES || {}; return function (k) { return (words && words[k]) || S[k] || MARK() } }   // ShellWords; no English here
  function tierBadge(doc, tier, w) { return badge(doc, { text: w(tier === "public" ? "badge_public" : "badge_private") }) }   function staleBadge(doc, stale, detail, update, w) { return badge(doc, { dot: true, danger: !!stale, label: w(stale ? "badge_stale" : "badge_fresh"), detail: detail, update: update }) }
  // a source's freshness, worked out (never stored): with seen_at (an ISO date or time, when it was last read) and interval (seconds),
  // stale when now is past seen_at plus interval, overdue the whole days past it (at least 1); never stale with
  // seen_at and an interval of 0 or none. With no seen_at, as its stale and overdue say. read and due as every day reads (when.js)
  var DAY = 864e5;
  function srcState(s, now) {
    now = typeof now === "number" ? now : Date.now();
    var p = WHEN.parse(typeof s.seen_at === "string" ? s.seen_at.trim() : ""), iv = Number(s.interval), nd = new Date(now);
    if (p && has(String(s.interval)) && isFinite(iv) && iv > 0) {
      var due = p.at.getTime() + iv * 1000, late = now > due;
      return { stale: late, overdue: late ? Math.max(1, Math.floor((now - due) / DAY)) : 0, read: WHEN.day(s.seen_at, nd), due: WHEN.day(new Date(due).toISOString(), nd), timed: true };
    }
    if (p) return { stale: false, overdue: 0, read: WHEN.day(s.seen_at, nd), timed: false };
    return { stale: s.stale == null ? null : !!s.stale, overdue: Number(s.overdue), timed: false };
  }
  // its tier as drawn: public only when it says public; untiered is Private
  function srcPublic(s) { return String(s && s.tier || "").trim().toLowerCase() === "public" }
  // Sources: a numbered row each: its number, its title (a link when it has an address)
  // over “Kind · Public/Private”, and a freshness dot at the right, good when fresh, warn when stale, its tip when read and due again.
  // A row with a source id (s.id) is anchored #src-<id>, once a page: anchors (an object kept for the draw) holds the ids taken, so
  // two Sources parts never give two elements one id
  function sources(doc, items, words, now, anchors) {
    var w = bw(words), ol = doc.createElement("ol"); ol.className = "shell-sources shell-source-rows"; anchors = anchors || {};
    (items || []).forEach(function (s, i) {
      var st = srcState(s, now), sid = typeof s.id === "string" && UUID.test(s.id) ? s.id.toLowerCase() : null;
      var li = ol.appendChild(doc.createElement("li")); li.className = "shell-source" + (st.stale ? " shell-source-stale" : "");
      if (sid && !anchors[sid]) { anchors[sid] = true; li.setAttribute("id", "src-" + sid) }
      var nn = li.appendChild(doc.createElement("span")); nn.className = "shell-source-n"; nn.textContent = String(i + 1);
      var body = li.appendChild(doc.createElement("span")); body.className = "shell-source-body";
      var href = typeof s.href === "string" && s.href ? s.href : null;
      var l1 = body.appendChild(doc.createElement("span")); l1.className = "shell-source-s1";
      var n = l1.appendChild(doc.createElement(href ? "a" : "span")); n.className = "shell-source-name"; n.textContent = String(s.name || "");
      if (href) { n.setAttribute("href", href); if (/^https:/.test(href)) n.setAttribute("rel", "noopener noreferrer") }
      var bits = [];
      if (has(s.kind)) bits.push(String(s.kind));
      bits.push(w(srcPublic(s) ? "badge_public" : "badge_private"));   // untiered is Private
      var m = body.appendChild(doc.createElement("span")); m.className = "shell-source-meta"; m.textContent = bits.join(" · ");
      if (s.space) { var sp = body.appendChild(doc.createElement("span")); sp.className = "shell-source-space"; sp.textContent = String(s.space) }
      if (st.stale != null) {
        var d = li.appendChild(doc.createElement("span")); d.className = "shell-source-dot " + (st.stale ? "shell-source-due" : "shell-source-fresh");
        var days = st.overdue, sub = function (k) { return String(w(k)).replace("{n}", String(Math.round(days))).replace("{read}", st.read || "").replace("{due}", st.due || "") };
        var tip = st.timed ? sub(st.stale ? "source_due_tip" : "source_fresh_tip") : st.stale && isFinite(days) && days > 0 ? sub("source_overdue") : w(st.stale ? "badge_stale" : "badge_fresh");
        d.setAttribute("role", "img"); d.setAttribute("aria-label", tip); d.setAttribute("title", tip);
      }
    });
    return ol;
  }
  // the Sources heading: “Sources · n”, or “Sources · n stale” while any is stale
  function sourcesHead(doc, items, words, now) {
    var w = bw(words), xs = items || [], bad = xs.filter(function (s) { return srcState(s, now).stale === true }).length;
    var h = doc.createElement("span"); h.className = "shell-sources-head";
    h.textContent = String(WORDS().LABELS.sources_head || MARK()) + " · " + (bad ? String(w("sources_stale")).replace("{n}", String(bad)) : String(xs.length));
    return h;
  }
  // Prose (a lead or a titled section): text's [label](<record id>) a link through to.href (linkOf); ^n cites
  // o.cites[n-1], the n-th source id of the Statement body's cites, drawn [n] linking to to.cite(id), with an aria-label naming it.
  // got: what reading each cited id back as the reader gave, {id: {name, tier, kind, seen_at, interval}}; an id not in got is hidden,
  // missing or failed. A title adds a Public/Private chip, Public ONLY when cites is non-empty, every id is in got with tier public,
  // and there are as many cites as the highest ^n; anything else Private (fails closed). The lead (no title) has no chip.
  // A warn line names each cited source that is stale (seen_at + interval), by its id's name. Text only, never markup. No text: null.
  var PROSE_BITS = /(\[[^\]\n]{1,200}\]\([^)\s]{1,200}\)|\^\d{1,3})/;
  function prose(doc, o, got, to, words, now) {
    o = o || {}; to = to || {}; got = isObj(got) ? got : {};
    var w = bw(words), text = has(o.text) ? String(o.text) : "", titled = has(o.title);
    var cites = Array.isArray(o.cites) ? o.cites.map(function (x) { return typeof x === "string" ? x.trim().toLowerCase() : "" }) : [];
    if (!text) return null;
    var mk = function (tag, cls) { var e = doc.createElement(tag); if (cls) e.className = cls; return e };
    var box = mk(titled ? "section" : "div", "shell-rprose" + (titled ? " shell-rprose-sec" : " shell-rprose-lead"));
    var cited = [], seen = {}, top = 0;
    text.split(PROSE_BITS).forEach(function (x) { var m = /^\^(\d{1,3})$/.exec(x); if (m) { top = Math.max(top, +m[1]); if (!seen[m[1]]) { seen[m[1]] = true; cited.push(+m[1]) } } });
    var idOf = function (k) { return k >= 1 && k <= cites.length && cites[k - 1] ? cites[k - 1] : null };
    var at = function (k) { var id = idOf(k); return id && Object.prototype.hasOwnProperty.call(got, id) && isObj(got[id]) ? got[id] : null };
    var stOf = function (k) { return at(k) ? srcState(at(k), now) : { stale: null } };
    if (titled) {
      var hd = box.appendChild(mk("span", "shell-rprose-head"));
      hd.appendChild(mk("span", "shell-rprose-title")).textContent = String(o.title);
      var pub = cites.length > 0 && cites.length === top && cites.every(function (id, i) { return at(i + 1) && srcPublic(at(i + 1)) });
      hd.appendChild(doc.createTextNode(" "));
      hd.appendChild(mk("span", "shell-rprose-vis" + (pub ? "" : " shell-rprose-priv"))).textContent = w(pub ? "badge_public" : "badge_private");
    }
    var stale = cited.filter(function (k) { return stOf(k).stale === true });
    if (stale.length) {
      var ln = box.appendChild(mk("div", "shell-rprose-stale")); ln.setAttribute("role", "note");
      ln.appendChild(doc.createTextNode(String(w("prose_warn"))));
      stale.forEach(function (k) { var s = at(k), t = stOf(k); ln.appendChild(doc.createTextNode(" "));
        var one = ln.appendChild(mk("span", "shell-rprose-stale-one")); one.setAttribute("data-source", idOf(k));
        one.textContent = String(w(has(s.kind) ? "prose_stale" : "prose_stale_bare")).replace("{n}", String(k)).replace("{name}", String(s.name || "")).replace("{kind}", has(s.kind) ? String(s.kind) : "").replace("{due}", t.due || MARK()) });
    }
    var para = box.appendChild(mk("p", "shell-rprose-text"));
    text.split(PROSE_BITS).forEach(function (x) {
      if (!x) return;
      var m = /^\^(\d{1,3})$/.exec(x), k, h, a;
      if (m) {
        k = +m[1]; h = at(k) && typeof to.cite === "function" ? to.cite(idOf(k)) : null;
        a = para.appendChild(mk(h ? "a" : "span", "shell-cite" + (stOf(k).stale === true ? " shell-cite-stale" : "")));
        a.textContent = ["[", k, "]"].join(""); if (h) a.setAttribute("href", h);
        if (at(k)) { a.setAttribute("data-source", idOf(k)); a.setAttribute("aria-label", String(w("prose_cite_label")).replace("{n}", String(k)).replace("{name}", String(at(k).name || ""))) }
        return;
      }
      m = /^\[([^\]\n]{1,200})\]\(([^)\s]{1,200})\)$/.exec(x);
      if (m) {
        h = typeof to.href === "function" ? to.href(m[2]) : null;
        a = para.appendChild(mk(h ? "a" : "span", h ? "shell-rprose-link" : "shell-rprose-plain"));
        a.textContent = m[1]; if (h) { a.setAttribute("href", h); if (/^https:/.test(h)) a.setAttribute("rel", "noopener noreferrer") } return;
      }
      para.appendChild(doc.createTextNode(x));
    });
    return box;
  }
  // a list's ref target: always list:<name>, never doubled
  function listRef(name) { var n = String(name == null ? "" : name).trim(); return n ? (/^list:/.test(n) ? n : "list:" + n) : "" }
  // ── the record page's Open actions box and Last call card. Text only; every
  // address through tools.href (linkOf: a record id or an https page); the copy press is built from the action's record id alone ──
  var ICONS = { play: { fill: true, box: "0 0 24 24", d: ["M7 4v16l13-8z"] },
    stage: { box: "0 0 24 24", d: ["M2 3h20", "M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3", "m7 21 5-5 5 5"] },   /* a board on a stand */
    rocket: { box: "0 0 24 24", d: ["M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z", "m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z", "M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0", "M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"] },   /* a launch */
    chat: { box: "0 0 24 24", d: ["M14 9a2 2 0 0 1-2 2H6l-4 4V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z", "M18 9h2a2 2 0 0 1 2 2v11l-4-4h-6a2 2 0 0 1-2-2v-1"] },   /* a conversation */ mail: { box: "0 0 24 24", d: ["M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z", "m3 7 9 6 9-6"] },
    check: { box: "0 0 24 24", d: ["M5 12.5l4.5 4.5L19 7.5"] }, link: { box: "0 0 24 24", d: ["M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7", "M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"] },
    camera: { box: "0 0 24 24", d: ["M4 6h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z", "m16 10 6-3v10l-6-3"] } };
  function glyph(name, dflt) { var n = txt(name); return n && Object.prototype.hasOwnProperty.call(ICONS, n) ? n : dflt }   // a declared glyph of the set, else the default
  function iconOf(doc, name, size) {   // one of the Shell's few line icons, aria-hidden; no svg support (a test's DOM): a bare span
    var ic = ICONS[name], NS = "http://www.w3.org/2000/svg";
    if (!ic || typeof doc.createElementNS !== "function") { var s = doc.createElement("span"); s.className = "shell-icon shell-icon-" + name; s.setAttribute("aria-hidden", "true"); return s }
    var g = doc.createElementNS(NS, "svg"); g.setAttribute("class", "shell-icon shell-icon-" + name); g.setAttribute("viewBox", ic.box);
    g.setAttribute("width", String(size)); g.setAttribute("height", String(size)); g.setAttribute("aria-hidden", "true");
    g.setAttribute("fill", ic.fill ? "currentColor" : "none"); if (!ic.fill) { g.setAttribute("stroke", "currentColor"); g.setAttribute("stroke-width", "2"); g.setAttribute("stroke-linecap", "round"); g.setAttribute("stroke-linejoin", "round") }
    ic.d.forEach(function (d) { g.appendChild(doc.createElementNS(NS, "path")).setAttribute("d", d) });
    return g;
  }
  function txt(v) { return v == null ? "" : String(v).trim() }
  function linkEl(doc, href, cls) {   // an <a> when the address passed the filter, else a span: never an unchecked href
    var a = doc.createElement(href ? "a" : "span"); a.className = cls;
    if (href) { a.setAttribute("href", href); if (/^https:/.test(href)) a.setAttribute("rel", "noopener noreferrer") }
    return a;
  }
  function blockHead(doc, word, n) { var h = doc.createElement("h2"); h.className = "shell-blk-head"; h.textContent = String(word || MARK()) + (n == null ? "" : " \u00b7 " + n); return h }
  // a time said as every time is (when.js), else the words as given (in 1–2 weeks, open)
  function whenOf(v) { var t = txt(v); return (t && WHEN && WHEN.full && WHEN.full(t)) || t }
  // a second in a call, m:ss; words as given
  function clockOf(v) { var t = txt(v); if (!/^\d{1,6}(\.\d+)?$/.test(t)) return t; var x = Math.floor(Number(t)), h = Math.floor(x / 3600), m = Math.floor(x / 60) % 60, s = x % 60;
    return (h ? h + ":" + (m < 10 ? "0" : "") + m : String(m)) + ":" + (s < 10 ? "0" : "") + s }
  // Open actions · n: one bordered box, a row each: who's face, the action (a link to it), “who · at”, the copy press (its ref from
  // the action's id), then proof (done, struck) or where it came from (a call: play; an email: mail). No rows: nothing drawn
  function actions(doc, items, tools) {
    var t = tools || {}, L = LABELS_() || {}, href = typeof t.href === "function" ? t.href : function () { return null };
    var list = (items || []).filter(function (a) { return a && txt(a.name) });
    var sec = doc.createElement("section"); sec.className = "shell-blk shell-acts";
    if (!list.length) { sec.hidden = true; return sec }
    sec.appendChild(blockHead(doc, L.open_actions, list.length));
    var box = sec.appendChild(doc.createElement("div")); box.className = "shell-bx";
    list.forEach(function (a) {
      var done = !!txt(a.proof), row = box.appendChild(doc.createElement("div")); row.className = "shell-ar" + (done ? " shell-ar-done" : "");
      if (txt(a.who) && typeof t.avatar === "function") row.appendChild(t.avatar(txt(a.who), null, false, 22));
      var tx = row.appendChild(linkEl(doc, href(txt(a.to)), "shell-ar-tx")); tx.textContent = txt(a.name);
      var meta = [txt(a.who), txt(a.at) && whenOf(a.at)].filter(Boolean);
      if (meta.length) { var mu = row.appendChild(doc.createElement("span")); mu.className = "shell-ar-mu"; mu.textContent = meta.join(" \u00b7 ") }
      var id = txt(a.to);
      if (UUID.test(id)) {   // the ref is the action's own id, never a stored text
        var b = row.appendChild(doc.createElement("button")); b.type = "button"; b.className = "shell-cref";
        var lab = String(L.copy_ref || MARK()); b.setAttribute("aria-label", lab); b.setAttribute("title", lab); b.setAttribute("data-ref", refText(id.toLowerCase(), "view"));
        b.appendChild(iconOf(doc, "link", 13));
        b.addEventListener("click", function (e) { if (e && e.preventDefault) e.preventDefault(); if (e && e.stopPropagation) e.stopPropagation(); refCopy(doc, id.toLowerCase(), "view", "ref_copied_to", b) });
      }
      if (done) {
        var pf = row.appendChild(linkEl(doc, href(txt(a.proof_to)), "shell-proof")); pf.appendChild(iconOf(doc, "check", 12));
        pf.appendChild(doc.createTextNode(txt(a.proof)));
      } else if (txt(a.src)) {
        var g = glyph(a.src_icon, "play"), sc = row.appendChild(linkEl(doc, href(txt(a.src_to)), "shell-play shell-src-" + g));   // the glyph its package declares
        sc.appendChild(iconOf(doc, g, g === "play" ? 10 : 13)); sc.appendChild(doc.createTextNode(txt(a.src)));
      }
    });
    return sec;
  }
  // Last call: one card, the whole of it a link to the call: its declared icon (default camera), its title bold, when muted; then a quote a line (two at
  // most), “who, m:ss” muted after it. No title and no quotes: nothing drawn
  function lastcall(doc, last, tools) {
    var t = tools || {}, L = LABELS_() || {}, c = last || {}, href = typeof t.href === "function" ? t.href : function () { return null };
    var qs = (c.quotes || []).filter(function (q) { return q && txt(q.text) }).slice(0, 2);
    var sec = doc.createElement("section"); sec.className = "shell-blk shell-lastcall";
    if (!txt(c.title) && !qs.length) { sec.hidden = true; return sec }
    sec.appendChild(blockHead(doc, L.last_call));
    var card = sec.appendChild(linkEl(doc, href(txt(c.to)), "shell-bx shell-cc"));
    var top = card.appendChild(doc.createElement("span")); top.className = "shell-cc-top";
    top.appendChild(iconOf(doc, glyph(c.icon, "camera"), 18));
    var b = top.appendChild(doc.createElement("b")); b.className = "shell-cc-title"; b.textContent = txt(c.title);
    if (txt(c.at)) { var w = top.appendChild(doc.createElement("span")); w.className = "shell-cc-when"; w.textContent = whenOf(c.at) }
    qs.forEach(function (q) {
      var line = card.appendChild(doc.createElement("q")); line.className = "shell-cc-q"; line.appendChild(doc.createTextNode(txt(q.text)));
      var by = [txt(q.who), clockOf(q.at)].filter(Boolean);
      if (by.length) { line.appendChild(doc.createTextNode(" ")); var m = line.appendChild(doc.createElement("span")); m.className = "shell-cc-by"; m.textContent = by.join(", ") }
    });
    return sec;
  }
  // Match the worker's personal profile selection. An ambiguous override
  // must never silently select the default connection.
  async function personalProfile(brain, kind, role) {
    const who = await brain.freshWhoami(), owner = who?.caller;
    if (!owner || !kind) throw Error();
    const seen = new Set(), own = [];
    let cursor;
    do {
      if (seen.has(cursor)) throw Error();
      seen.add(cursor);
      const page = await brain.find({kind, withAuthor:true, fresh:true, lim:100, cursor});
      if (!page || page.left_out || !Array.isArray(page.results)) throw Error();
      for (const row of page.results) {
        const b = row.body;
        if (row.by !== owner || b?.kind !== kind || (b.role !== role && b.role !== "default")) continue;
        if (typeof b.connection !== "string" || !UUID.test(b.connection) || typeof b.model !== "string" || !b.model.trim()) throw Error();
        own.push(row);
      }
      cursor = page.cursor;
    } while (cursor);
    return personalModel(own, [role, "default"])?.body || null;
  }

  function modelAccess(doc, brain, p) {
    const win = doc.defaultView, kind = WORDS().SENTENCES.hub_profiles;
    const box = doc.createElement("details");
    box.className = "shell-model-access";
    function add(tag, text) {
      const node = box.appendChild(doc.createElement(tag));
      node.textContent = text;
      return node;
    }
    const summary = add("summary", p.title + " ");
    const state = summary.appendChild(doc.createElement("span"));
    state.setAttribute("role", "status");
    add("p", p.notice);
    const rate = add("p", "");
    add("p", p.timing);
    const settings = add("a", p.settings);
    settings.target = "_blank";
    settings.rel = "noopener";
    const refresh = add("button", p.refresh);
    refresh.type = "button";
    refresh.className = "shell-pin-btn";
    let turn = 0;
    async function check() {
      const mine = ++turn;
      refresh.disabled = true;
      state.textContent = p.checking;
      settings.hidden = true;
      settings.removeAttribute("href");
      rate.hidden = true;
      try {
        const selected = await personalProfile(brain, kind, p.role);
        if (mine !== turn) return;
        if (!selected) {
          state.textContent = p.missing;
          settings.textContent = p.profiles;
          settings.href = "?t=" + encodeURIComponent(kind);
          settings.hidden = false;
          return;
        }
        const cost = p.rates.find(r => r.model === selected.model);
        rate.textContent = [selected.model, cost?.text].filter(Boolean).join(" · ");
        rate.hidden = false;
        settings.textContent = p.settings;
        settings.href = "/panel/connect/" + selected.connection;
        settings.hidden = false;
        const result = await connectionScope(win, selected.connection, p.purpose);
        if (mine === turn) state.textContent = result === "enabled" ? p.enabled : result === "disabled" ? p.disabled : p.unavailable;
      } catch (_) {
        if (mine === turn) state.textContent = p.unavailable;
      } finally {
        if (mine === turn) refresh.disabled = false;
      }
    }
    refresh.onclick = check;
    let awaiting = false;
    settings.onclick = function () {
      if (awaiting) return;
      awaiting = true;
      // Embedded tabs may not dispatch a focus or visibility event. The
      // next interaction on the original page also counts as returning.
      const signals = [[win,"focus"],[win,"pageshow"],[doc,"visibilitychange"],
                       [doc,"pointerdown"],[doc,"keydown"]];
      function returned(event) {
        if (doc.hidden || event.target === settings) return;
        awaiting = false;
        for (const [target, name] of signals) target.removeEventListener(name, returned);
        if (box.isConnected && event.target !== refresh) check();
      }
      for (const [target, name] of signals) target.addEventListener(name, returned);
    };
    check();
    return box;
  }

  async function connectionScope(win, connectionId, purpose, receive) {
    if (!/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(connectionId)) return "unavailable";
    try {
      const response = await win.fetch("/panel/connect/"+connectionId+"?scope=1", {
        credentials:"same-origin", mode:"same-origin", cache:"no-store", redirect:"error",
        headers:{Accept:"application/json"}
      });
      if (!response.ok || response.headers.get("content-type")?.split(";")[0] !== "application/json") return "unavailable";
      const scope = await response.json();
      if (!Array.isArray(scope.purposes) || typeof scope.budget_configured !== "boolean") return "unavailable";
      if (receive) receive(scope);
      return scope.budget_configured && scope.purposes.includes(purpose) ? "enabled" : "disabled";
    } catch (_) { return "unavailable" }
  }
  function personalModel(profiles, roles) {
    for (const role of roles) {
      const matches = profiles.filter(r => r.body.role === role);
      if (matches.length) return matches.length === 1 ? matches[0] : null;
    }
    return null;
  }
  return { modelAccess, connectionScope, personalModel, pageRoles: pageRoles, namedLines: namedLines, blockAt: blockAt, orphaned: orphaned, orphanSweep: orphanSweep, moreFoot: moreFoot, live: live, liveState: liveState, liveJob: liveJob, listRef: listRef, badge: badge, sources: sources, refPress: refPress, refCopy: refCopy, refText: refText, refLine: refLine, useBrain: useBrain, copyText: copyText, copyByHand: copyByHand, copyOrShow: copyOrShow, platformsOf: platformsOf, platformOf: platformOf, platformWord: platformWord, platformList: platformList, withPlatforms: withPlatforms, timelineModel: timelineModel, texts: texts, flash: flash, choices: choices, keepChoices: keepChoices, proseClean: proseClean, sameThing: sameThing, headGist: headGist, wikiPlain: wikiPlain, foldMemory: function () { return FOLD_MEMORY }, mdBlocks: mdBlocks, mdInline: mdInline, liveValue: liveValue, liveBatch: liveBatch, check: check, beside: function () { return BESIDE }, draw: draw, watch: watch, watchGap: watchGap, settleGap: settleGap, settling: settling, fit: fit, chips: chips, railed: railed, notMoved: notMoved, get MISSING() { return MARK() }, hereOf: hereOf, linkOf: linkOf, sourcesHead: sourcesHead, prose: prose, srcState: srcState, actions: actions, lastcall: lastcall };
});
