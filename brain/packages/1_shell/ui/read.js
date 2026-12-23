// read.js: what a View's read answers for one record.
//
// A Type's projection holds a `shape`: an expression per field. read(shape, node, now) evaluates it over the record as the brain
// answered it and returns {field: value}; a field with no value is left out. The meaning is fixed by brain/installer/pkg/viewread.py,
// and packages-example/tests/read_cases.json holds both to the same answers. Nothing here runs text: an expression is data, and
// one this file does not know has no value.

const TIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})$/;
const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isNumber = (v) => typeof v === "number" && Number.isFinite(v);
const own = (o, k) => (Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined);
const missing = (v) => v === undefined || v === null;

// An ISO time with its zone as seconds since 1970 UTC; anything else is undefined.
export function seconds(v) {
  const m = typeof v === "string" ? TIME.exec(v) : null;
  if (!m) return undefined;
  const [y, mo, d, h, mi, s] = [m[1], m[2], m[3], m[4], m[5], m[6] || "0"].map(Number);
  const t = new Date(0);
  t.setUTCFullYear(y, mo - 1, d);
  t.setUTCHours(h, mi, s);
  const real = y > 0 && t.getUTCMonth() === mo - 1 && t.getUTCDate() === d && h < 24 && mi < 60 && s < 60;
  if (!real) return undefined;
  const zone = m[8] === "Z" ? 0 : (m[8][0] === "+" ? 1 : -1) * (Number(m[8].slice(1, 3)) * 3600 + Number(m[8].slice(4, 6)) * 60);
  return t.getTime() / 1000 - zone + (m[7] ? Number("0" + m[7]) : 0);
}

const isPath = (v) => typeof v === "string" && (v === "@" || v.startsWith("@/") || v.startsWith("/p"));

// "/p/0/body/name" points into the record, "@/text" into the current item, "@" is the item.
function at(path, scope) {
  if (path === "@") return scope.item;
  const inItem = path.startsWith("@/");
  const steps = (inItem ? path.slice(2) : path.slice(1)).split("/");
  let x = inItem ? scope.item : { p: scope.p };
  for (const step of path === "@/" ? [] : steps) {
    if (Array.isArray(x)) x = /^\d+$/.test(step) ? x[Number(step)] : undefined;
    else if (isObject(x)) x = own(x, step);
    else return undefined;
  }
  return x;
}

// What an $each goes over: a list in the record, its facts of some kinds, or its linked records.
function items(source, scope) {
  if (typeof source === "string") {
    const v = at(source, scope);
    return Array.isArray(v) ? v : [];
  }
  if ("$facts" in source) return (scope.p[0].facts || []).filter((f) => (source.kinds || []).includes((f.body || {}).kind));
  const owner = source.$ends === "/p" ? scope.p[0] : scope.item || {};
  return (owner.ends || []).filter((e) =>
    (!source.kind || (e.body || {}).kind === source.kind) &&
    (!source.dir || e.dir === source.dir) &&
    (missing(source.code) || (Array.isArray(source.code) ? source.code.includes(e.kind) : e.kind === source.code)));
}

// Numbers sort before times, times before text; anything else has no key and goes last.
function sortKey(v) {
  if (isNumber(v)) return [0, v];
  if (typeof v !== "string") return undefined;
  const t = seconds(v);
  return t === undefined ? [2, v] : [1, t];
}

// Text in code point order, as Python compares it: UTF-16 order differs beyond the basic plane.
function compareText(a, b) {
  const [x, y] = [Array.from(a), Array.from(b)];
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i].codePointAt(0) - y[i].codePointAt(0);
  return x.length - y.length;
}

function compareKeys(a, b) {
  if (a[0] !== b[0]) return a[0] - b[0];
  return a[0] === 2 ? compareText(a[1], b[1]) : a[1] - b[1];
}

function arrange(e, kept, scope) {
  const { order, lim } = e;
  const desc = "desc" in e ? e.desc : false;
  const badOrder = "order" in e && !(typeof order === "string" && (order === "@" || order.startsWith("@/")));
  if (badOrder || typeof desc !== "boolean" || ("lim" in e && !(Number.isInteger(lim) && lim >= 1))) return [];
  let out = kept;
  if ("order" in e) {
    const keyed = kept.map((x) => [sortKey(at(order, { ...scope, item: x })), x]);
    const sorted = keyed.filter(([k]) => k).sort((a, b) => (desc ? compareKeys(b[0], a[0]) : compareKeys(a[0], b[0])));
    out = [...sorted, ...keyed.filter(([k]) => !k)].map(([, x]) => x);
  }
  return "lim" in e ? out.slice(0, lim) : out;
}

function each(e, scope, now) {
  const kept = items(e.$each, scope).filter((x) => !("where" in e) || value(e.where, { ...scope, item: x }, now) === true);
  const rows = arrange(e, kept, scope);
  return "pick" in e ? rows.map((x) => fields(e.pick, { ...scope, item: x }, now)) : rows;
}

function first(e, scope) {
  let got = items(e.$first, scope);
  if (e.newest) {
    got = got.map((x) => [seconds(at("@" + e.newest, { item: x })), x]).filter(([t]) => t !== undefined)
      .sort((a, b) => b[0] - a[0]).map(([, x]) => x);
  }
  return got.length ? at("@" + e.of, { item: got[0] }) : undefined;
}

function older(e, scope, now) {
  const t = seconds(value(e.$older, scope, now));
  const span = value(e.than, scope, now);
  return t === undefined || !isNumber(span) || span < 0 ? e.default : now - t > span;
}

function text(v) {
  if (missing(v)) return undefined;
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

// Equal as JSON values. The order of an object's keys does not matter.
function same(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => same(x, b[i]));
  if (isObject(a) && isObject(b)) {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((k) => own(b, k) !== undefined && same(a[k], b[k]));
  }
  return a === b;
}

function equal(pair, scope, now) {
  const [a, b] = pair.map((x) => value(x, scope, now));
  return !missing(a) && !missing(b) && same(a, b);
}

function any(e, scope, now) {
  const rows = value(e.$any, scope, now);
  if (!Array.isArray(rows) || !rows.length) return e.default;
  return rows.some((x) => value(e.test, { ...scope, item: x }, now) === true);
}

function value(e, scope, now) {
  if (isPath(e)) return at(e, scope);
  if (!isObject(e)) return e;
  if ("$each" in e) return each(e, scope, now);
  if ("$str" in e) return text(at(e.$str, scope));
  if ("$first" in e) return first(e, scope);
  if ("$eq" in e) return equal(e.$eq, scope, now);
  if ("$ne" in e) return !equal(e.$ne, scope, now);
  if ("$all" in e) return Array.isArray(e.$all) && e.$all.length > 0 && e.$all.every((t) => value(t, scope, now) === true);
  if ("$older" in e) return older(e, scope, now);
  if ("$any" in e) return any(e, scope, now);
  return undefined;
}

function fields(shape, scope, now) {
  const out = Object.create(null);
  for (const [k, e] of Object.entries(shape)) {
    const v = value(e, scope, now);
    if (!missing(v)) out[k] = v;
  }
  return out;
}

// now: seconds since 1970 UTC.
export function read(shape, node, now) {
  return fields(shape, { p: [node], item: undefined }, now);
}
