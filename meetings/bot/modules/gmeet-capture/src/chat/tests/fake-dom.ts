/**
 * An in-memory Meet page for the chat tests: a small DOM with the selectors the chat code uses, an interval and
 * a mutation observer that fire only when a test asks for it, and the pieces of a chat panel.
 */
// ── Minimal in-memory DOM shim: tag, .class, #id, [attr], [attr="v"], [attr*="v" i],
//    compound selectors, comma lists; mutable children; click/focus/dispatchEvent recorded ──
type Cond = (el: FakeEl) => boolean;
function simple(sel: string): Cond {
  const attr = sel.match(/^\[([a-zA-Z0-9_-]+)(?:([*^]?=)"([^"]*)"(\s+i)?)?\]$/);
  if (attr) {
    const [, name, op, raw, ci] = attr;
    return (el) => {
      const got = el.getAttribute(name);
      if (got == null) return false;
      if (!op) return true;
      const v = ci ? got.toLowerCase() : got;
      const want = ci ? raw.toLowerCase() : raw;
      if (op === '=') return v === want;
      if (op === '*=') return v.includes(want);
      if (op === '^=') return v.startsWith(want);
      return false;
    };
  }
  if (sel.startsWith('.')) { const c = sel.slice(1); return (el) => el.classList.contains(c); }
  if (sel.startsWith('#')) { const id = sel.slice(1); return (el) => el.getAttribute('id') === id; }
  if (sel === '*') return () => true;
  const tag = sel.toLowerCase();
  return (el) => el.tag === tag;
}
function compound(sel: string): Cond {
  const parts = sel.trim().match(/(\[[^\]]*\]|[.#]?[a-zA-Z0-9_*-]+)/g) || [sel];
  const cs = parts.map(simple);
  return (el) => cs.every((c) => c(el));
}
function compile(selector: string): Cond {
  const gs = selector.split(/,(?![^[]*\])/).map((s) => compound(s));
  return (el) => gs.some((g) => g(el));
}

export class FakeEl {
  tag: string; attrs: Record<string, string>; ownText: string; kids: FakeEl[] = []; parentElement: FakeEl | null = null;
  value = ''; clicks = 0; focused = false; events: Array<{ type: string; key?: string }> = [];
  constructor(tag: string, attrs: Record<string, string> = {}, kids: FakeEl[] = [], text = '') {
    this.tag = tag.toLowerCase(); this.attrs = attrs; this.ownText = text;
    for (const k of kids) this.append(k);
  }
  append(k: FakeEl): FakeEl { k.parentElement = this; this.kids.push(k); return k; }
  remove(): void { if (this.parentElement) this.parentElement.kids = this.parentElement.kids.filter((k) => k !== this); this.parentElement = null; }
  get textContent(): string { let s = this.ownText; for (const k of this.kids) s += k.textContent; return s; }
  set textContent(v: string) { this.ownText = v; this.kids = []; }
  getAttribute(n: string): string | null { return n in this.attrs ? this.attrs[n] : null; }
  setAttribute(n: string, v: string): void { this.attrs[n] = v; }
  removeAttribute(n: string): void { delete this.attrs[n]; }
  get isConnected(): boolean { let top: FakeEl = this; while (top.parentElement) top = top.parentElement; return top === page; }
  hasAttribute(n: string): boolean { return n in this.attrs; }
  get classList() { const s = new Set((this.attrs['class'] || '').split(/\s+/).filter(Boolean)); return { contains: (c: string) => s.has(c) }; }
  matches(sel: string): boolean { return compile(sel)(this); }
  private desc(): FakeEl[] { const out: FakeEl[] = []; const w = (e: FakeEl) => { for (const k of e.kids) { out.push(k); w(k); } }; w(this); return out; }
  querySelector(sel: string): FakeEl | null { const c = compile(sel); return this.desc().find(c) || null; }
  querySelectorAll(sel: string): FakeEl[] { return this.desc().filter(compile(sel)); }
  click(): void { this.clicks++; clicked?.(this); }
  focus(): void { this.focused = true; }
  dispatchEvent(ev: { type: string; key?: string }): boolean { this.events.push({ type: ev.type, key: ev.key }); return true; }
}
let clicked: ((el: FakeEl) => void) | null = null;
/** What the page does when an element is clicked. */
export const onClick = (cb: ((el: FakeEl) => void) | null) => { clicked = cb; };
export const e = (tag: string, attrs: Record<string, string> = {}, kids: FakeEl[] = []) => new FakeEl(tag, attrs, kids);
export const t = (tag: string, text: string, attrs: Record<string, string> = {}) => new FakeEl(tag, attrs, [], text);

const g = globalThis as any;
const intervals = new Map<number, () => void>();
let lastInterval = 0;
g.setInterval = (cb: () => void) => { intervals.set(++lastInterval, cb); return lastInterval as any; };
g.clearInterval = (id: number) => { intervals.delete(id); };
const observers: Array<() => void> = [];
g.MutationObserver = class { cb: () => void; constructor(cb: () => void) { this.cb = cb; } observe() { observers.push(this.cb); } disconnect() {} };
let page: FakeEl | null = null;
export const setDoc = (root: FakeEl) => {
  page = root;
  const all = () => [root, ...root.querySelectorAll('*')];
  g.document = { body: root, querySelector: (s: string) => all().find(compile(s)) || null, querySelectorAll: (s: string) => all().filter(compile(s)) };
};
// The page's clock runs on, and each tick moves it by `ms` (by default past the reader's settle time).
const realNow = Date.now.bind(Date);
let ahead = 0;
Date.now = () => realNow() + ahead;
export const tick = (ms = 2500) => { ahead += ms; for (const cb of [...intervals.values()]) cb(); };
export const mutate = () => observers.forEach((cb) => cb());

// ── Meet chat-panel fixture: a message GROUP is one sender header + a run of messages,
//    each `[data-message-id]` holding its text in `[jsname="dTKtvb"]` ──
export const message = (id: string, text: string) => e('div', { 'data-message-id': id }, [t('div', text, { jsname: 'dTKtvb' })]);
export const group = (sender: string, msgs: Array<[string, string]>) => {
  const list = e('div', { class: 'beTDc' }, msgs.map(([id, text]) => message(id, text)));
  const g = e('div', { class: 'Ss4fHf' }, [e('div', { class: 'HNucUd' }, [t('div', sender, { class: 'poVWob' }), t('div', '10:42 AM', { class: 'MuzmKe' })]), list]);
  return { el: g, list };
};
export const composerArea = () => {
  const textarea = e('textarea', { 'aria-label': 'Send a message' });
  const send = e('button', { 'aria-label': 'Send a message' });
  return { area: e('div', { class: 'composer' }, [e('div', {}, [textarea]), send]), textarea, send };
};
export const toolbar = (pressed: boolean) => e('div', {}, [
  e('button', { 'aria-label': 'Send a reaction' }),
  e('button', { 'aria-label': 'Chat with everyone', 'aria-pressed': String(pressed) }),
]);
