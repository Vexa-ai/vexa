const assert = require("node:assert/strict");
const compose = require("../ui/compose.js");
const words = require("../ui/words.js");
words.setWords(require("./compiled.js").WORDS);
const primary = "00000000-0000-4000-8000-000000000001";
const fallback = "00000000-0000-4000-8000-000000000002";
const profile = (role, connection, by = "me") =>
  ({by, body:{kind:"ModelProfile", role, connection, model:"test"}});
const p = {role:"meetings", purpose:"live_notes", rates:[{model:"test", text:"cost"}],
  checking:"checking", enabled:"enabled", disabled:"disabled", unavailable:"unknown", missing:"missing"};
function el() {
  return {children:[], appendChild(x){this.children.push(x);return x}, setAttribute(){},
    removeAttribute(k){delete this[k]}, isConnected:true};
}
const win = new EventTarget();
const doc = Object.assign(new EventTarget(),{defaultView:win, createElement:el});
let pages, scope, calls = [];
win.fetch = async (url, opts) => {
  calls.push(url);
  assert.equal(opts.cache, "no-store");
  assert.equal(opts.method || "GET", "GET");
  return {ok:true,headers:new Map([["content-type","application/json"]]), json:async()=>scope};
};
const brain = {freshWhoami:async()=>({caller:"me"}), find:async({cursor,withAuthor})=>{
  assert.ok(withAuthor);
  return pages[cursor || 0];
}};
const settle = () => new Promise(resolve=>setImmediate(resolve));
(async()=>{
  pages = [{results:[profile("default",fallback),profile("meetings",fallback,"other")],cursor:1},
    {results:[profile("meetings",primary)]}];
  scope = {purposes:["chat"],budget_configured:true};
  const box = compose.modelAccess(doc, brain, p);
  const [summary,,rate,,link,refresh] = box.children;
  const state = () => summary.children[0].textContent;
  await settle();
  assert.equal(state(),"disabled");
  assert.equal(rate.textContent,"test · cost");
  assert.equal(link.href,"/panel/connect/"+primary);
  assert.deepEqual(calls,[link.href+"?scope=1"]);
  link.onclick();
  scope = {purposes:["live_notes"],budget_configured:true};
  win.dispatchEvent(new Event("focus"));
  doc.dispatchEvent(new Event("visibilitychange"));
  await settle();
  assert.equal(state(),"enabled");
  assert.equal(calls.length,2);
  // An embedded tab can return without a focus or visibility event.
  link.onclick();
  scope.budget_configured = false;
  pages.pop(); delete pages[0].cursor;
  doc.dispatchEvent(new Event("pointerdown"));
  doc.dispatchEvent(new Event("keydown"));
  await settle();
  assert.equal(calls.length,3);
  assert.equal(state(),"disabled");
  assert.equal(link.href,"/panel/connect/"+fallback);
  scope = {};
  await refresh.onclick();
  assert.equal(state(),"unknown");
  const checked = calls.length;
  pages[0].results.push(profile("meetings",primary),profile("meetings",fallback));
  await refresh.onclick();
  assert.equal(state(),"missing");
  assert.equal(link.href,"?t=ModelProfile");
  pages[0].results = [profile("meetings","../other")];
  await refresh.onclick();
  assert.equal(state(),"unknown");
  assert.equal(link.hidden,true);
  assert.equal(calls.length,checked);
  console.log("model access passed");
})().catch(err=>{console.error(err);process.exitCode=1});
