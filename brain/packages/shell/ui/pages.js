/* Shell · pages.js: the page around the boxes. concerns(): an Objective's questions in their order, each with its boxes and the
   ideas for it, small and dashed; nextsteps(): what the agent suggests doing, each with its reasons. Nothing is written on a first
   press: an idea or a suggestion opens and shows what would happen; its second press does it, as the person. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./statements.js"), require("./sentences.js"), require("./boxes.js"));
  else root.shellPages = factory(root.shellStatements, root.shellSentences, root.shellBoxes);
})(typeof self !== "undefined" ? self : this, function (S, T, B) {
  "use strict";
  var JOIN = ", ", el = T.el, fill = T.fill, OPEN = {}, LAST = {};   // what the viewer opened, and what each part last drew from, by its record
  var UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  function ends(a, id, dir, kind) { return ((a && a[id] && a[id].ends) || []).filter(function (e) { return e.dir === dir && e.body.kind === kind }) }
  function inOrder(p, q) { return (+p.body.order || 0) - (+q.body.order || 0) || (p.id < q.id ? -1 : 1) }   // an id sorts by when it was made

  // a part that reads, draws, and reads again while it is looked at; drawn again only when what it read changed
  function part(x, tag, cls, key, read, paint) {
    var e = el(x, tag, cls), sig = null, turn = 0;
    function again() { if (LAST[key]) paint(e, LAST[key], again, go) }
    function go() {
      var mine = ++turn;
      return read().then(function (m) { if (mine !== turn) return e; var s = JSON.stringify(m); LAST[key] = m; if (s !== sig) { sig = s; again() } return e },
        function () { if (mine === turn && !LAST[key]) { while (e.firstChild) e.removeChild(e.firstChild); e.appendChild(T.cant(x, "refused")) } return e });
    }
    if (LAST[key]) { sig = JSON.stringify(LAST[key]); again() }
    e.shellReady = go();
    B.follow(x, e, go);
    return e;
  }

  // a record from one stage to another, as the viewer: its Flow's move between them when it has one, with a moved fact; and, in the
  // same batch, the job an agent takes to do what was pressed
  // the viewer's sign-ins group (its body says sign_ins: true), the one place the Shell finds it: a job pressed from any of their
  // sign-ins is filed in its key space, the sidebar keeps their Pins there and the panel its presence (sidebar.js, presence.js).
  // None, or no whoami: no group. Whoever writes a group's body can set the flag, so a flagged group counts only when it is the
  // caller's own: the caller made it, or every member is the caller or a Person with the caller's email. A team group with anyone
  // else in it never does. Anything that can't be read counts as not own.
  function parsed(b) { if (typeof b === "string") { try { return JSON.parse(b) } catch (e) { return null } } return b && typeof b === "object" ? b : null }
  function emailOf(b) { var e = (parsed(b) || {}).email; return typeof e === "string" && e.trim() ? e.trim().toLowerCase() : null }
  function ownGroup(brain, id, caller, mail) {
    if (!brain.byId) return Promise.resolve(false);
    return Promise.resolve(brain.byId(id)).then(function (g) {
      if (!g) return false;
      if (caller && String(g.by) === caller) return true;
      if (!mail || !brain.members) return false;
      return Promise.resolve(brain.members(id)).then(function (ids) {
        var others = (ids || []).map(String).filter(function (m) { return m !== caller });
        if (!others.length) return false;
        return Promise.all(others.map(function (m) { return Promise.resolve(brain.byId(m)).then(function (r) { return !!r && emailOf(r.body) === mail }) }))
          .then(function (ok) { return ok.every(Boolean) });
      });
    }).catch(function () { return false });
  }
  // who: whoami's answer when the caller has it already, else it is asked here; over MCP the caller is person
  function signIns(brain, who) {
    if (!brain) return Promise.resolve(null);
    var whoP = who !== undefined ? Promise.resolve(who) : brain.whoami ? Promise.resolve(brain.whoami()) : Promise.resolve(null);
    return whoP.then(function (w) {
      var c = w && (w.caller || w.person), caller = c ? String(c) : null, mail = emailOf(w && w.node && w.node.body);
      var flagged = ((w && w.groups) || []).filter(function (y) { var b = y && parsed(y.body); return b && b.sign_ins === true }).map(function (y) { return String(y.id) });
      return flagged.reduce(function (p, id) { return p.then(function (got) { return got || ownGroup(brain, id, caller, mail).then(function (ok) { return ok ? id : null }) }) }, Promise.resolve(null));
    }).catch(function () { return null });
  }
  function jobNode(x, rec, job, group) {
    var n = { op: "node", as: "j", body: { kind: "AgentJob", title: String(job.title).slice(0, 200), role: "any", how: job.how, about: rec.id, stage: "waiting" } };
    if (group) { n.space = group; n.key = "agentjob:" + rec.id + ":" + (x.brain.now ? +x.brain.now() : Date.now()).toString(36) + Math.random().toString(36).slice(2, 6) }
    return n;
  }
  function move(x, rec, to, more, job) {
    return Promise.all([x.brain.flow(rec.body.kind), job ? signIns(x.brain) : null]).then(function (both) {
      var f = both[0], group = both[1];
      var field = (f && f.field) || "stage", from = rec.body[field], name = null;
      if (f) {
        name = Object.keys(f.moves || {}).filter(function (n) { var m = f.moves[n]; return m.to === to && (m.from || []).indexOf(from) >= 0 && !m.act && !m.approval })[0];
        if (!name) throw new Error("no_move");
      }
      var fact = { kind: "moved", to: to, why: "pressed" }; if (name) fact.move = name;
      return x.brain.write([{ op: "edit", id: rec.id, rev: rec.rev, patch: [{ path: [field], old: from, "new": to }] }, { op: "fact", node: rec.id, body: fact, source: "Shell" }]
        .concat(more ? [{ op: "fact", node: rec.id, body: more, source: "Shell" }] : [])
        .concat(job ? [jobNode(x, rec, job, group), { op: "link", src: "j", dst: rec.id, kind: 103 }] : []));
    });
  }
  // a row of presses; while one writes none can be pressed, and a refusal is said beside them
  function presses(x, list, go) {
    var row = el(x, "div", "shell-presses"), said = el(x, "span", "shell-ref-said"); said.hidden = true;
    var bs = list.map(function (p) {
      var b = row.appendChild(el(x, "button", "shell-ref-move" + (p.main ? " shell-ref-move-main" : "") + (p.quiet ? " shell-ref-move-quiet" : ""), p.label)); b.type = "button";
      b.addEventListener("click", function () {
        if (!p.write) { p.f(); return }
        bs.forEach(function (o) { o.disabled = true }); said.hidden = true;
        Promise.resolve().then(p.write).then(go, function () { bs.forEach(function (o) { o.disabled = false }); said.textContent = x.L.not_moved; said.hidden = false });
      });
      return b;
    });
    row.appendChild(said);
    return row;
  }

  // ── concerns ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  // job: {title, how}, the job a built idea makes, from the View; with none nothing could build it, so there is no press to
  function concerns(x, of, job) {
    function read() {
      return x.brain.about([of], ["Concern"]).then(function (a) {
        if (!a[of]) throw new Error("gone");
        var cs = ends(a, of, "in", "Concern").sort(inOrder);
        return (cs.length ? x.brain.about(cs.map(function (c) { return c.id }), ["Box"]) : Promise.resolve({})).then(function (b) {
          return cs.map(function (c) { return { id: c.id, question: c.body.question, boxes: ends(b, c.id, "in", "Box").sort(inOrder).map(function (y) {
            return { id: y.id, rev: y.rev, at: y.at, body: { kind: "Box", name: y.body.name, why: y.body.why, stage: y.body.stage, shows: y.body.shows, graph: y.body.graph, order: y.body.order } } }) } });
        }).then(function (cs) {   // when no live box has been looked at for long, the page says so once
          var live = [].concat.apply([], cs.map(function (c) { return c.boxes })).filter(function (b) { return b.body.stage === "live" });
          var at = live.map(function (b) { return S.when(b.at) });   // the brain's time of its last write: when it was last looked at
          var idle = live.length && at.every(function (t) { return t !== null && x.now() - t > B.IDLE });
          return { cs: cs, idle: idle ? Math.max.apply(null, at) : null };
        });
      });
    }
    return part(x, "div", "shell-concerns", "concerns " + of, read, function (e, all, again, go) {
      var cs = all.cs;
      var had = {};   // a box already drawn keeps its element: only what is new is read and drawn
      Array.prototype.forEach.call(e.querySelectorAll ? e.querySelectorAll(".shell-box") : [], function (b) { had[b.getAttribute("data-box")] = b });
      while (e.firstChild) e.removeChild(e.firstChild);
      top(x, e, all.idle ? el(x, "p", "shell-box-unused shell-concerns-unused", fill(x.W.box_unused, { d: x.day(new Date(all.idle).toISOString()) })) : null);
      cs.forEach(function (c) {
        var s = e.appendChild(el(x, "section", "shell-concern")); s.appendChild(el(x, "h2", "shell-concern-title")).textContent = c.question || x.MISSING;
        var made = c.boxes.filter(function (b) { return ["proposed", "removed"].indexOf(b.body.stage) < 0 }), ideas = c.boxes.filter(function (b) { return b.body.stage === "proposed" });
        if (!made.length) s.appendChild(el(x, "p", "shell-concern-none", x.W.box_none));
        made.forEach(function (b) { s.appendChild(had[b.id] && had[b.id].shellQuiet === !!all.idle ? had[b.id] : quiet(B.box(x, b.id, { name: b.body.name, quiet: !!all.idle }), !!all.idle)) });
        if (ideas.length) { var g = s.appendChild(el(x, "div", "shell-ideas")); ideas.forEach(function (b) { g.appendChild(idea(x, b, again, go, job)) }) }
      });
    });
  }
  // the page's own line goes first, above what to do next when that is drawn before the concerns, so it reads as the page's
  function top(x, e, line) {
    if (e.shellTop && e.shellTop.parentNode) e.shellTop.parentNode.removeChild(e.shellTop);
    e.shellTop = line; if (!line) return;
    var p = e.parentNode, first = e;
    if (p) for (var k = e.previousSibling; k; k = k.previousSibling) if (k.className && /\bshell-next\b/.test(k.className)) first = k;
    if (first === e) e.insertBefore(line, e.firstChild); else p.insertBefore(line, first);
  }
  function quiet(e, q) { e.shellQuiet = q; return e }
  var LOOKS = { explanation: "M4 6h12M4 10h12M4 14h7", table: "M3.5 5h13v10h-13zM3.5 9h13M8.5 9v6", graph: "M5 15v-4M10 15V5M15 15V8" };
  function look(x, b) {   // what it would be: lines of text, a table, a graph
    var NS = "http://www.w3.org/2000/svg", g = x.doc.createElementNS(NS, "svg"), p = x.doc.createElementNS(NS, "path");
    g.setAttribute("class", "shell-icon"); g.setAttribute("viewBox", "0 0 20 20"); g.setAttribute("aria-hidden", "true"); g.setAttribute("fill", "none"); g.setAttribute("stroke", "currentColor"); g.setAttribute("stroke-width", "1.5"); g.setAttribute("stroke-linecap", "round");
    p.setAttribute("d", LOOKS[b.shows] || LOOKS.explanation); g.appendChild(p); return g;
  }
  function idea(x, b, again, go, job) {
    var on = !!OPEN[b.id], d = el(x, "div", "shell-idea" + (on ? " shell-idea-on" : "")), t = d.appendChild(el(x, "button", "shell-idea-press")); t.type = "button";
    t.setAttribute("aria-expanded", on ? "true" : "false");
    t.appendChild(look(x, b.body));
    var w = t.appendChild(el(x, "span", "shell-idea-words")); w.appendChild(el(x, "b", "", b.body.name || x.MISSING));
    if (b.body.why) w.appendChild(el(x, "span", "", b.body.why));
    t.addEventListener("click", function () { if (on) delete OPEN[b.id]; else OPEN[b.id] = true; again() });
    if (on) d.appendChild(presses(x, (job && job.title && job.how ? [{ label: x.W.idea_build, main: true, write: function () { return move(x, b, "building", null, job) } }] : []).concat([{ label: x.W.idea_no, write: function () { return move(x, b, "removed") } }]), go));
    return d;
  }

  // a Suggestion is drawn only when its writer is the operator or a member of the operator's group, as the core says (GET /v1/who:
  // is_operator, in_operator_group; an agent's writes carry its person): its press makes an AgentJob as the viewer, so anyone else's
  // words never reach one. Read once per writer while the page lives; anything unread counts as not trusted
  var TRUST = {};
  function trusted(x, by) {
    by = String(by || "").toLowerCase();
    if (!UUID.test(by) || typeof x.brain.who !== "function") return Promise.resolve(false);
    if (TRUST[by] === undefined) TRUST[by] = Promise.resolve(x.brain.who(by)).then(function (w) {
      return !!(w && (w.is_operator === true || w.in_operator_group === true));
    }, function () { return false });
    return TRUST[by];
  }

  // ── what to do next ──────────────────────────────────────────────────────────────────────────────────────────────────
  // a suggestion shows while every sentence it rests on still holds, or once it is running; one that can't be checked says so
  // how: what the job says to do, from the View, its {tool} and {inputs} filled; with none, and no brief of its own, nothing would do it, so there is no Do it
  function nextsteps(x, of, how) {
    function read() {
      return x.brain.about([of], ["Suggestion"]).then(function (a) {
        if (!a[of]) throw new Error("gone");
        var all0 = ends(a, of, "in", "Suggestion").filter(function (s) { return s.body.stage === "proposed" || s.body.stage === "running" }).sort(inOrder);
        return Promise.all(all0.map(function (s) { return trusted(x, s.by) })).then(function (ok) {
        var all = all0.filter(function (s, i) { return ok[i] === true });
        if (!all.length) return [];
        return x.brain.about(all.map(function (s) { return s.id }), ["Statement"]).then(function (b) {
          var says = []; all.forEach(function (s) { s.on = ends(b, s.id, "out", "Statement").map(function (e) { return e.id }); says = says.concat(s.on) });
          return (says.length ? x.brain.about(says, ["Box"]) : Promise.resolve({})).then(function (c) {
            var boxOf = {}, boxes = {}; says.forEach(function (id) { var y = ends(c, id, "out", "Box")[0]; if (y) { boxOf[id] = y.id; boxes[y.id] = y.body.name } });
            var ids = Object.keys(boxes);
            return (ids.length ? x.brain.about(ids, ["Statement"]) : Promise.resolve({})).then(function (d) {
              var put = B.asker(x.brain), state = {}, counted = {};
              return Promise.all(ids.map(function (id) {   // a box's sentences are checked together: one may rest on another
                var ss = ends(d, id, "in", "Statement").map(function (e) { return Object.assign({}, e.body, { id: e.id }) });
                return S.checkAll(function (f) { return x.brain.find(f) }, ss, x.now(), put).then(function (r) { ss.forEach(function (s) { state[s.id] = r[s.key].state; counted[s.id] = r[s.key].state === "cant" ? null : r[s.key].counts || {} }) });
              })).then(function () {
                return all.map(function (s) {
                  var st = s.on.map(function (id) { return state[id] || "cant" }), why = [];
                  s.on.forEach(function (id) { if (boxOf[id] && !why.some(function (w) { return w.id === boxOf[id] })) why.push({ id: boxOf[id], name: boxes[boxOf[id]] }) });
                  var n = s.on.map(function (id) { return counted[id] }).filter(function (c) { return c })[0] || null;   // its reason's counts, for {all} in its words
                  return { id: s.id, rev: s.rev, body: s.body, why: why, counts: n, fell: st.indexOf("false") >= 0, cant: !st.length || st.indexOf("cant") >= 0 };
                }).filter(function (s) { return s.body.stage === "running" || !s.fell });
              }).then(function (out) {   // a running one says what its job is doing
                var run = out.filter(function (s) { return s.body.stage === "running" }).map(function (s) { return s.id });
                if (!run.length) return out;
                return x.brain.about(run, ["AgentJob"]).then(function (j) { out.forEach(function (s) { if (run.indexOf(s.id) >= 0) s.job = B.newest(j, s.id) }); return out }, function () { out.forEach(function (s) { if (run.indexOf(s.id) >= 0) s.job = false }); return out });
              });
            });
          });
        });
        });
      });
    }
    // a figure's idea panel (boxes.js) presses through here: open shows it in this list, as its own press would; Not now puts it away
    var now = null;
    if (x.doc.addEventListener) x.doc.addEventListener("shell-idea", function (ev) {
      var d = ev && ev.detail, s = now && d && now.all.filter(function (y) { return y.id === d.id })[0];
      if (!s || (now.e.isConnected === false)) return;
      if (d.what === "not_now") { move(x, s, "withdrawn", { kind: "not_now" }).then(now.go, function () {}); return }
      OPEN[s.id] = true; now.again();
      var li = now.e.querySelector && now.e.querySelector('[data-idea="' + s.id + '"]'); if (li && li.scrollIntoView) li.scrollIntoView({ block: "center", behavior: "smooth" });
    });
    return part(x, "section", "shell-next", "next " + of, read, function (e, all, again, go) {
      now = { e: e, all: all, again: again, go: go };
      while (e.firstChild) e.removeChild(e.firstChild);
      e.hidden = !all.length; if (!all.length) return;
      e.appendChild(el(x, "h2", "shell-next-title", x.W.next_title)); e.appendChild(el(x, "p", "shell-next-lede", x.W.next_lede));
      var ul = e.appendChild(el(x, "ul", "shell-next-list"));
      all.forEach(function (s) { ul.appendChild(suggestion(x, s, again, go, how)) });
    });
  }
  function suggestion(x, s, again, go, how) {
    var on = !!OPEN[s.id], li = el(x, "li", "shell-todo" + (on ? " shell-todo-on" : "")), top = li.appendChild(el(x, "div", "shell-todo-top")), going = s.body.stage === "running";
    li.setAttribute("data-idea", s.id);
    var w = top.appendChild(el(x, "div", "shell-todo-words")), t = w.appendChild(el(x, "p", "shell-todo-title"));
    t.appendChild(el(x, "span", "", s.body.title || x.MISSING));
    if (s.body.sort) t.appendChild(el(x, "span", "shell-todo-sort", s.body.sort));
    if (going) w.appendChild(el(x, "p", "shell-todo-job", B.jobSay(x, s.job)));
    else if (s.cant) t.appendChild(el(x, "span", "shell-todo-sort", x.W.box_cant));
    if (!going && typeof s.body.next === "string" && s.body.next.trim()) w.appendChild(el(x, "p", "shell-todo-next", s.body.next.trim()));   // why it came back
    if (s.why.length) {
      var because = w.appendChild(el(x, "p", "shell-todo-why", x.W.next_because + " "));
      s.why.forEach(function (b, i) {
        if (i) because.appendChild(x.doc.createTextNode(JOIN));
        var a = because.appendChild(el(x, "a", "shell-todo-box", b.name || x.MISSING)); a.setAttribute("href", "#" + b.id);
        a.addEventListener("click", function (k) {   // on this page: there
          var to = x.doc.querySelector && x.doc.querySelector('[data-box="' + b.id + '"]');
          k.preventDefault(); if (to && to.scrollIntoView) to.scrollIntoView({ block: "start", behavior: "smooth" });
        });
      });
    }
    // its press says the Shell's own word (Look), never the suggestion's (its words could hide what it makes), and
    // opens what it would do; Not now puts it away. Open, the view's own presses are the only ones
    if (!going && !on) {
      var row = top.appendChild(presses(x, [{ label: x.W.next_look, f: function () { OPEN[s.id] = true; again() } },
        { label: x.W.next_not_now, quiet: true, write: function () { return move(x, s, "withdrawn", { kind: "not_now" }) } }], go));
      row.firstChild.setAttribute("aria-expanded", "false");
    }
    if (on && !going) li.appendChild(exactly(x, s, again, go, how));
    return li;
  }
  // the suggestion's own words (press: its button, plain: what will happen), their {all} and {<count>} filled from its reason
  // sentence's counts; a number that can't be counted is never typed in: the words fall back, as for a suggestion without them
  function words(x, s, f) {
    var a = s.body[f]; if (typeof a !== "string" || !a.trim()) return null;
    var c = s.counts || {}, gap = false;
    var out = a.trim().replace(/\{([a-z_][a-z0-9_]*)\}/gi, function (m, k) { var v = c[k]; if (typeof v === "number" && isFinite(v)) return String(v); gap = true; return m });
    return gap ? null : out;
  }
  // exactly what its second press would do: the tool, and every input as it would be sent
  function exactly(x, s, again, go, how) {
    var d = el(x, "div", "shell-todo-more"), b = s.body, inputs = b.inputs && typeof b.inputs === "object" ? b.inputs : {};
    // the plain summary first (what will happen, and where it lands); the tool and the agent's brief behind a quiet Details
    var why = b.why ? words(x, s, "why") || (/\{[a-z_]/i.test(String(b.why)) ? "" : String(b.why)) : "", sum = words(x, s, "plain") || why;
    if (sum) d.appendChild(el(x, "p", "shell-todo-reason", sum));
    var det = el(x, "details", "shell-todo-details"); det.appendChild(el(x, "summary", "", x.W.next_details));
    if (why && sum !== why) det.appendChild(el(x, "p", "shell-todo-reason", why));
    det.appendChild(el(x, "p", "shell-behind-label", x.W.next_will));
    var dl = det.appendChild(el(x, "dl", "shell-todo-inputs"));
    function row(k, v) {
      dl.appendChild(el(x, "dt", "", k)); var dd = dl.appendChild(el(x, "dd", ""));
      if (typeof v === "string" && UUID.test(v)) {
        var a = dd.appendChild(T.link(x, v, v, "shell-group-link"));
        if (typeof x.brain.byId === "function") x.brain.byId(v).then(function (r) { if (!r) return; var y = r.body; if (typeof y === "string") { try { y = JSON.parse(y) } catch (z) { return } } a.textContent = T.nameOf(x, { body: y || {} }) }, function () {});
      } else dd.textContent = v === null || v === undefined || v === "" ? x.MISSING : typeof v === "object" ? JSON.stringify(v, null, 1) : String(v);
    }
    if (b.tool) row(x.W.next_tool, T.plain(b.tool));
    Object.keys(inputs).forEach(function (k) { row(T.plain(k), inputs[k]) });
    // a tool: the View's words with it filled; none: the suggestion's own brief, which the viewer has just read, is what an agent is told
    var says = b.tool ? (how ? fill(how, { tool: b.tool, inputs: JSON.stringify(inputs) }) : "") : typeof inputs.brief === "string" ? inputs.brief.trim() : "";
    if (says && !b.tool) Object.keys(inputs).forEach(function (k) { var v = inputs[k]; if (k !== "brief" && v !== null && v !== "") says += "\n" + T.plain(k) + ": " + (typeof v === "string" ? v : JSON.stringify(v)) });   // all it showed
    d.appendChild(det);
    // the exact words the agent's job will be told, open right above Do it, never only behind Details
    if (says) { d.appendChild(el(x, "p", "shell-behind-label", x.W.next_will)); d.appendChild(el(x, "p", "shell-todo-says", says)) }
    d.appendChild(presses(x, (says ? [{ label: x.W.next_do, main: true, write: function () { return move(x, s, "running", { kind: "pressed", tool: b.tool || "", inputs: inputs }, { title: b.title || b.tool || says, how: says }) } }] : []).concat([
      { label: x.L.cancel, f: function () { delete OPEN[s.id]; again() } }]), function (r) { delete OPEN[s.id]; return go(r) }));
    return d;
  }

  return { concerns: concerns, nextsteps: nextsteps, move: move, signIns: signIns, forget: function () { OPEN = {}; LAST = {}; TRUST = {} } };
});
