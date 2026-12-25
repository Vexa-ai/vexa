// shell.js: the page of a brain.
//
//   /panel                 the first list of the sidebar
//   /panel/list/<Kind>     the records of one kind, 50 at a time
//   /panel/record/<id>     one record, drawn by its Type's page, or as a plain table when its Type has none
//
// Every read goes to this same brain as the person signed in, so the brain decides what is seen here. Nothing a record holds is
// ever run: it reaches the page as text only, and a link is made only for an https address or one on this site.

import { read, seconds } from "/read.js";

const PAGE = 50;
const LINKS = 200;
const SVG = "http://www.w3.org/2000/svg";
const main = document.getElementById("main");
const side = document.getElementById("side");
let turn = 0;            // the newest navigation; an answer to an older one is dropped

// ---- the brain ---------------------------------------------------------------------------------------------------------------

class Answer extends Error {
  constructor(status) { super(`The brain answered ${status}.`); this.status = status; }
}

async function get(path, query = {}) {
  const words = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) for (const x of [v].flat()) if (x !== undefined) words.append(k, x);
  const answer = await fetch(`${path}?${words}`, { credentials: "same-origin", redirect: "error" });
  if (!answer.ok) throw new Answer(answer.status);
  return answer.json();
}

// A record's body as an object: the brain answers it as text.
function bodyOf(record) {
  const { body } = record || {};
  if (body && typeof body === "object") return body;
  try {
    const parsed = JSON.parse(body);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch { return {}; }
}

// What the brain's operator installed: anyone may write a record that calls itself Installed or Type, so only the records the
// brain marks as the operator's own (vouched) are followed.
async function installedSections() {
  const ids = [];
  let cursor;
  do {
    const page = await get("/v1/find", { kind: "Installed", fields: "package", lim: PAGE, cursor });
    ids.push(...page.results.map((r) => r.id));
    cursor = page.cursor;
  } while (cursor);
  const records = [];
  while (ids.length) {
    const page = await get("/v1/nodes", { ids: ids.splice(0, PAGE).join(","), include: "body" });
    records.push(...page.nodes.filter((n) => n.vouched && !n.ended));
    if (page.nodes.length) ids.push(...(page.unread || []));
  }
  return records.map(bodyOf).filter((b) => b.kind === "Installed").flatMap((b) => b.sidebar || [])
    .filter((s) => (s.entries || []).length).sort((a, b) => String(a.section).localeCompare(String(b.section)));
}

const types = new Map();

async function typeOf(kind) {
  if (!types.has(kind)) {
    const page = await get("/v1/nodes", { key: `type:${kind}`, of: "operator", include: "body" });
    const found = page.nodes.find((n) => n.vouched && !n.ended);
    types.set(kind, found ? bodyOf(found) : null);
  }
  return types.get(kind);
}

// One record with the records linked to it, in the form read.js reads.
async function record(id, kinds) {
  const n = await get(`/v1/node/${encodeURIComponent(id)}`,
    { include: "body,facts,links", links_limit: LINKS, ends: 1, ends_kinds: kinds.length ? kinds.slice(0, 20).join(",") : undefined });
  return {
    id: n.id, rev: n.rev, by: n.by, at: n.at, body: bodyOf(n), whole: n.body !== undefined, more: Boolean(n.links_next),
    facts: (n.facts || []).map((f) => ({ ...f, body: bodyOf(f) })),
    ends: (n.links || []).filter((l) => l.node)
      .map((l) => ({ kind: l.kind, dir: l.dir, id: l.node.id, at: l.node.at, by: l.node.by, body: bodyOf(l.node) })),
  };
}

// ---- drawing -----------------------------------------------------------------------------------------------------------------

// An element with attributes and children. A string child becomes a text node, never markup.
function el(tag, attributes = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attributes)) if (v !== undefined) e.setAttribute(k, v);
  e.append(...children.flat().filter((c) => c !== undefined && c !== null));
  return e;
}

const shown = (v) => (v === undefined || v === null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
const address = (what, name) => `/panel/${what}/${encodeURIComponent(name)}`;

// The address of a link that may be followed: https, or this site. Anything else is only text.
export function safeAddress(text) {
  if (!/^(https:\/\/|\/(?![/\\]))\S+$/i.test(text)) return undefined;
  try {
    const u = new URL(text, location.origin);
    return u.protocol === "https:" || u.origin === location.origin ? u.href : undefined;
  } catch { return undefined; }
}

function textOrLink(v) {
  const text = shown(v);
  const href = safeAddress(text);
  return href ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text) : text;
}

function when(v) {
  const t = seconds(v);
  return t === undefined ? shown(v) : new Date(t * 1000).toLocaleString();
}

const soft = (text) => el("p", { class: "soft" }, text);
const itemsOf = (v) => (Array.isArray(v) ? v : []);

function table(rows) {
  const kept = rows.filter((r) => shown(r.value) !== "");
  return el("dl", {}, kept.flatMap((r) => [el("dt", {}, shown(r.label)), el("dd", {}, textOrLink(r.value))]));
}

// The five components a View may use. p holds the properties already read, kids the parts already drawn.
const components = {
  frame: (p, kids) => el("article", {}, p.eyebrow && el("p", { class: "eyebrow" }, shown(p.eyebrow)),
    el("h1", {}, shown(p.title) || "Untitled"), kids),
  section: (p, kids) => el("section", {}, el("h2", {}, shown(p.title)), kids),
  kv: (p) => table(itemsOf(p.rows)),
  thread: (p) => (itemsOf(p.items).length
    ? el("ol", { class: "thread" }, itemsOf(p.items).map((x) => el("li", {},
      el("span", { class: "who" }, shown(x.who)), x.at ? el("time", {}, when(x.at)) : undefined, el("p", {}, shown(x.text)))))
    : soft(shown(p.empty) || "Nothing yet")),
  refs: (p) => (itemsOf(p.items).length
    ? el("ul", { class: "refs" }, itemsOf(p.items).map((x) => el("li", {},
      el("a", { href: address("record", shown(x.key)) }, shown(x.name) || "Untitled"), x.sub ? el("span", { class: "soft" }, shown(x.sub)) : undefined)))
    : soft(shown(p.empty) || "Nothing yet")),
};

// {"read": "it", "of": "/fields/name"} is a value of one of the page's reads; anything else is itself.
function property(v, reads) {
  if (Array.isArray(v)) return v.map((x) => property(x, reads));
  if (!v || typeof v !== "object") return v;
  if (!("read" in v)) return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, property(x, reads)]));
  return String(v.of || "").split("/").slice(1).reduce(
    (x, step) => (x && typeof x === "object" && Object.hasOwn(x, step) ? x[step] : undefined), reads[v.read]);
}

function draw(node, reads) {
  const component = Object.hasOwn(components, node.c) ? components[node.c] : undefined;
  if (!component) return soft("This part needs a newer page.");
  const drawn = component(property(node.p || {}, reads), itemsOf(node.kids).map((k) => draw(k, reads)));
  if (node.phone === "out" || node.phone === "only") drawn.classList.add(`phone-${node.phone}`);
  return drawn;
}

function icon(paths) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("aria-hidden", "true");
  for (const d of paths || []) svg.appendChild(document.createElementNS(SVG, "path")).setAttribute("d", d);
  return svg;
}

// ---- the pages ---------------------------------------------------------------------------------------------------------------

async function signInPage() {
  side.hidden = true;
  // A brain with no sign-in set up has no providers path: it answers 404, which here means no providers.
  const providers = Object.values(await get("/api/auth/providers")
    .catch((e) => { if (e instanceof Answer && e.status === 404) return {}; throw e; }));
  const back = location.pathname.startsWith("/panel") ? location.pathname : "/panel";
  const buttons = providers.map((p) => {
    const u = new URL(p.signinUrl, location.origin);
    if (u.origin !== location.origin) return undefined;
    u.searchParams.set("callbackUrl", back);
    return el("a", { class: "button", href: u.href, "data-leave": "" }, `Sign in with ${shown(p.name)}`);
  });
  document.title = "Sign in";
  return el("article", { class: "signin" }, el("h1", {}, "Sign in"),
    providers.length ? buttons : soft("No sign-in is set up on this brain. Its operator sets the providers."));
}

async function listPage(kind, after) {
  const entry = sections.flatMap((s) => s.entries).find((e) => e.kind === kind);
  const found = await get("/v1/find", { kind, fields: "name,about", lim: PAGE, cursor: after });
  document.title = entry ? entry.label : kind;
  const rows = found.results.map((r) => {
    const body = bodyOf(r);
    return el("li", {}, el("a", { href: address("record", r.id) }, shown(body.name) || "Untitled"),
      body.about ? el("span", { class: "soft" }, shown(body.about)) : undefined, el("time", {}, when(r.at)));
  });
  return el("article", {}, el("h1", {}, document.title),
    rows.length ? el("ul", { class: "list" }, rows) : soft(after ? "No more records." : "Nothing here yet."),
    found.cursor ? el("a", { class: "button", href: `${address("list", kind)}?after=${encodeURIComponent(found.cursor)}` }, "Next") : undefined);
}

async function recordPage(id) {
  const head = await get(`/v1/node/${encodeURIComponent(id)}`, { include: "body", fields: "kind,name" });
  const { kind, name } = bodyOf(head);
  const type = kind ? await typeOf(kind) : null;
  const composition = type && type.composition;
  const projections = Object.values((type && type.projections) || {});
  const node = await record(id, [...new Set(projections.flatMap((p) => p.reads.flatMap((r) => r.read.ends || [])))]);
  document.title = shown(name) || shown(kind) || "Record";
  if (!node.whole) return el("article", {}, el("h1", {}, document.title), soft("This record is too large to show here."));
  const { kind: _, ...fields } = node.body;
  if (!composition) {
    return el("article", {}, el("p", { class: "eyebrow" }, shown(kind)), el("h1", {}, document.title),
      table(Object.entries(fields).map(([label, value]) => ({ label, value }))));
  }
  const reads = {};
  for (const [as, r] of Object.entries(composition.reads)) {
    if (r.call === "read") reads[as] = { name: fields.name, written_at: node.at, fields };
    if (r.call === "projection") reads[as] = [read(type.projections[r.args.name].shape, node, Date.now() / 1000)];
  }
  const drawn = draw(composition.page, reads);
  if (node.more) drawn.append(soft(`Only the first ${LINKS} links of this record are shown.`));
  return drawn;
}

function route() {
  const [, , what, name] = location.pathname.split("/");
  if (what === "list" && name) return listPage(decodeURIComponent(name), new URLSearchParams(location.search).get("after") || undefined);
  if (what === "record" && name) return recordPage(decodeURIComponent(name));
  const first = sections.flatMap((s) => s.entries).find((e) => e.kind);
  return first ? listPage(first.kind) : el("article", {}, el("h1", {}, "Nothing installed yet"), soft("Install a package to see its lists here."));
}

function failed(e) {
  const missing = e instanceof Answer && [400, 403, 404].includes(e.status);
  document.title = "Brain";
  return el("article", {}, el("h1", {}, missing ? "Not found" : "Something went wrong"),
    soft(missing ? "There is no such record, or you may not see it." : "The brain did not answer. Try again in a moment."));
}

async function show() {
  const mine = ++turn;
  let drawn;
  try { drawn = await route(); }
  catch (e) { drawn = e instanceof Answer && e.status === 401 ? await signInPage() : failed(e); }
  if (mine !== turn) return;
  main.replaceChildren(drawn);
  for (const a of side.querySelectorAll("a")) {
    if (a.pathname === location.pathname) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  window.scrollTo(0, 0);
}

function drawSide(me, icons) {
  const lists = sections.map((s) => el("section", {}, el("h2", {}, shown(s.section)),
    s.entries.filter((e) => e.kind).map((e) => el("a", { href: address("list", e.kind) },
      icon(Object.hasOwn(icons, e.icon) ? icons[e.icon] : icons.default), shown(e.label)))));
  const out = el("button", { type: "button" }, "Sign out");
  out.addEventListener("click", async () => {
    await fetch("/api/auth/signout", { method: "POST", credentials: "same-origin", redirect: "error" });
    location.assign("/panel");
  });
  side.replaceChildren(...lists, el("footer", {}, el("span", { class: "soft" }, shown(bodyOf(me.node).name)), out));
  side.hidden = false;
}

// A click on a link to another page of this one changes the page in place.
document.addEventListener("click", (e) => {
  const a = e.target.closest("a");
  const plain = e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
  if (!a || !plain || a.target || a.origin !== location.origin || !a.pathname.startsWith("/panel/") || "leave" in a.dataset) return;
  e.preventDefault();
  history.pushState(null, "", a.href);
  main.focus();
  show();
});
window.addEventListener("popstate", show);

let sections = [];

async function start() {
  try {
    const me = await get("/v1/whoami", { space: 0 });
    const [found, icons] = await Promise.all([installedSections(), get("/icons.json")]);
    sections = found;
    drawSide(me, icons);
  } catch (e) {
    main.replaceChildren(e instanceof Answer && e.status === 401 ? await signInPage().catch(failed) : failed(e));
    return;
  }
  await show();
}

start();
