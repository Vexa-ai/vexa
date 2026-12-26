/* node brain/packages/shell/tests/renew_test.js · a tab showing a page its browser kept loads again, once, and only when the scripts differ. */
const { renew, keepNew } = require("../ui/host.js");
let failed = 0; const ok = (n, g) => { console.log((g ? "ok   " : "FAIL ") + n); if (!g) failed++ };
const page = (v) => `<script src="/compose.js?v=${v}"></script><script src="/host.js?v=${v}"></script>`;
const A = "aaaaaaaaaaaaaaaa", B = "bbbbbbbbbbbbbbbb";
const tab = (v) => ({ querySelectorAll: () => ["compose", "host"].map((f) => ({ getAttribute: () => `/${f}.js?v=${v}` })) });
const win = (text, good) => { const kept = {}; return { n: 0, fetch: async () => ({ ok: good !== false, text: async () => text }), location: { reload() { w.n++ } },
  sessionStorage: { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = v } } } };
let w;
(async () => {
  w = win(page(B)); await renew(tab(A), w); await renew(tab(A), w); ok("an old page loads again, once", w.n === 1);
  w = win(page(A)); await renew(tab(A), w); ok("a current page stays", w.n === 0);
  w = win("Sign in"); await renew(tab(A), w); ok("a page naming no script changes nothing", w.n === 0);
  w = win(page(B), false); await renew(tab(A), w); ok("a failed read changes nothing", w.n === 0);
  // a tab never reloads over what someone is typing; it asks again when it is shown again
  const doc = (v, o) => { const on = {}; return Object.assign({ on, visibilityState: "visible", addEventListener: (k, f) => { on[k] = f },
    querySelector: () => null, querySelectorAll: (q) => (q === "script[src]" ? tab(v).querySelectorAll() : (o && o.fields) || []) }, o) };
  const field = { matches: () => true };
  w = win(page(B)); await renew(doc(A, { activeElement: field }), w); ok("a field has focus: no reload", w.n === 0);
  w = win(page(B)); await renew(doc(A, { fields: [{ type: "text", value: "half a note", defaultValue: "" }] }), w); ok("unsaved text: no reload", w.n === 0);
  w = win(page(B)); await renew(doc(A, { fields: [{ type: "text", value: "x", defaultValue: "x" }] }), w); ok("a field as it was drawn: reloads", w.n === 1);
  const wait = () => new Promise((r) => setTimeout(r, 5)), real = Date.now; let now = real(); Date.now = () => now;
  let text = page(A), reads = 0; w = win(""); w.fetch = async () => { reads++; return { ok: true, text: async () => text } }; w.on = {}; w.addEventListener = (k, f) => { w.on[k] = f };
  const d = doc(A); keepNew(d, w); await wait(); text = page(B);
  d.on.visibilitychange(); await wait(); ok("shown again within the minute: not asked", reads === 1 && w.n === 0);
  now += 3600000; d.visibilityState = "hidden"; d.on.visibilitychange(); await wait(); ok("hidden: not asked", reads === 1);
  d.visibilityState = "visible"; d.on.visibilitychange(); await wait(); ok("shown again an hour later: asked, and loads again", w.n === 1);
  w.on.pageshow({ persisted: true }); await wait(); ok("given back by Back: asked, and once a minute at most", reads === 3 && w.n === 1);
  Date.now = real;
  process.exit(failed ? 1 : 0);
})();
