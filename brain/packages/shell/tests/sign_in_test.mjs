// The page on a brain that asks for a sign-in: what it shows when the brain has a sign-in set up, none, or does not answer.
// node --test sign_in_test.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";

const readJs = new URL("../ui/read.js", import.meta.url).href;
register("data:text/javascript," + encodeURIComponent(
  `export async function resolve(s, c, next) { return s === "/read.js" ? { url: ${JSON.stringify(readJs)}, shortCircuit: true } : next(s, c); }`));

class Element {
  constructor(tag) { this.tag = tag; this.kids = []; this.attributes = {}; this.hidden = false; this.dataset = {}; this.classList = { add() {} }; }
  setAttribute(k, v) { this.attributes[k] = v; }
  removeAttribute(k) { delete this.attributes[k]; }
  append(...kids) { this.kids.push(...kids); }
  appendChild(kid) { this.kids.push(kid); return kid; }
  replaceChildren(...kids) { this.kids = kids; }
  addEventListener() {}
  querySelectorAll() { return []; }
  focus() {}
  get text() { return this.kids.map((k) => (typeof k === "string" ? k : k.text)).join(" "); }
}

// The page as the brain answers: whoami asks for a sign-in, and the providers path answers as given.
async function page(providers, name) {
  const main = new Element("main");
  globalThis.document = {
    title: "", getElementById: (id) => (id === "main" ? main : new Element(id)), createElement: (t) => new Element(t),
    createElementNS: (_, t) => new Element(t), addEventListener() {},
  };
  globalThis.window = { addEventListener() {}, scrollTo() {} };
  globalThis.location = { pathname: "/panel", search: "", origin: "https://brain.example.test", assign() {} };
  globalThis.history = { pushState() {} };
  globalThis.fetch = async (url) => {
    const path = url.split("?")[0];
    if (path === "/api/auth/providers") return providers;
    return { ok: false, status: 401, json: async () => ({}) };
  };
  await import(`../ui/shell.js?${name}`);
  for (let i = 0; i < 20 && !main.kids.length; i += 1) await new Promise((r) => setTimeout(r, 10));
  return main.text;
}

test("a brain with no sign-in set up says so, not that a record is missing", async () => {
  const shown = await page({ ok: false, status: 404, json: async () => ({}) }, "none");
  assert.match(shown, /No sign-in is set up on this brain/);
  assert.doesNotMatch(shown, /no such record/);
});

test("a brain with a sign-in offers it", async () => {
  const google = { google: { id: "google", name: "Google", signinUrl: "https://brain.example.test/api/auth/signin/google" } };
  const shown = await page({ ok: true, status: 200, json: async () => google }, "google");
  assert.match(shown, /Sign in with Google/);
});

test("a brain that does not answer says so", async () => {
  const shown = await page({ ok: false, status: 503, json: async () => ({}) }, "down");
  assert.match(shown, /did not answer/);
});
