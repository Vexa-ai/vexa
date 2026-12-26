/**
 * The in-memory page the tests drive, and the named checks they print.
 *
 * Just enough of a browser for the readers: elements with attributes, classes, text and children, and
 * querySelector for the selector shapes this module uses (tag, .class, #id, [attr], [attr="v"],
 * [attr*="v"], [attr^="v"], compounds of those, comma lists). Test code only.
 */
type Cond = (el: FakeEl) => boolean;
function simple(sel: string): Cond {
  sel = sel.trim();
  const attr = sel.match(/^\[([a-zA-Z0-9_-]+)(?:([*^]?=)"?([^"\]]*)"?)?\]$/);
  if (attr) {
    const [, name, op, val] = attr;
    return (el) => {
      const v = el.getAttribute(name);
      if (v == null) return false;
      if (!op) return true;
      if (op === '=') return v === val;
      if (op === '*=') return v.includes(val);
      if (op === '^=') return v.startsWith(val);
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
  const parts = sel.match(/(\[[^\]]*\]|[.#]?[a-zA-Z0-9_*-]+)/g) || [sel];
  const cs = parts.map(simple);
  return (el) => cs.every((c) => c(el));
}
export function compile(selector: string): Cond {
  const gs = selector.split(',').map((s) => compound(s.trim()));
  return (el) => gs.some((g) => g(el));
}

export class FakeEl {
  tag: string;
  attrs: Record<string, string>;
  kids: FakeEl[];
  ownText: string;
  parentElement: FakeEl | null = null;
  dataset: Record<string, string> = {};
  isConnected = true;
  readonly nodeType = 1;
  clicks = 0;
  /** What the page does when this element is clicked. */
  onClick: (() => void) | null = null;
  constructor(tag: string, attrs: Record<string, string> = {}, kids: FakeEl[] = [], text = '') {
    this.tag = tag.toLowerCase(); this.attrs = attrs; this.kids = kids; this.ownText = text;
    for (const k of kids) k.parentElement = this;
  }
  get tagName(): string { return this.tag.toUpperCase(); }
  get children(): FakeEl[] { return this.kids; }
  get childElementCount(): number { return this.kids.length; }
  get textContent(): string { let s = this.ownText; for (const k of this.kids) s += k.textContent; return s; }
  getAttribute(n: string): string | null { return n in this.attrs ? this.attrs[n] : null; }
  get childNodes(): Array<FakeEl | { nodeType: 3; nodeValue: string }> {
    return [...(this.ownText ? [{ nodeType: 3 as const, nodeValue: this.ownText }] : []), ...this.kids];
  }
  set text(value: string) { this.ownText = value; }
  setAttribute(n: string, v: string): void { this.attrs[n] = v; }
  get classList() {
    const s = new Set((this.attrs['class'] || '').split(/\s+/).filter(Boolean));
    return { contains: (c: string) => s.has(c) };
  }
  removeAttribute(n: string): void { delete this.attrs[n]; }
  click(): void { this.clicks++; this.onClick?.(); }
  remove(): void {
    if (this.parentElement) this.parentElement.kids = this.parentElement.kids.filter((k) => k !== this);
    this.parentElement = null;
  }
  append(child: FakeEl): void { child.parentElement = this; this.kids.push(child); }
  matches(sel: string): boolean { return compile(sel)(this); }
  private desc(): FakeEl[] { const out: FakeEl[] = []; const w = (e: FakeEl): void => { for (const k of e.kids) { out.push(k); w(k); } }; w(this); return out; }
  querySelector(sel: string): FakeEl | null { const c = compile(sel); for (const d of this.desc()) if (c(d)) return d; return null; }
  querySelectorAll(sel: string): FakeEl[] { const c = compile(sel); return this.desc().filter(c); }
  closest(sel: string): FakeEl | null { const c = compile(sel); let cur: FakeEl | null = this; while (cur) { if (c(cur)) return cur; cur = cur.parentElement; } return null; }
}

/** An element with children. */
export const e = (tag: string, attrs: Record<string, string> = {}, kids: FakeEl[] = []) => new FakeEl(tag, attrs, kids);
/** An element holding only text. */
export const t = (tag: string, text: string, attrs: Record<string, string> = {}) => new FakeEl(tag, attrs, [], text);

/** Make `root` the page's body: document finds it and everything under it. */
export function setDoc(root: FakeEl): void {
  const all = () => [root, ...root.querySelectorAll('*')];
  (globalThis as any).document = {
    body: root,
    querySelector: (s: string) => all().find(compile(s)) || null,
    querySelectorAll: (s: string) => all().filter(compile(s)),
  };
}

/** Observers that never fire and intervals that never run: a test pumps the reader itself. */
export function installStillPage(): void {
  const g = globalThis as any;
  g.MutationObserver = class { observe(): void {} disconnect(): void {} };
  g.setInterval = () => 1;
  g.clearInterval = () => {};
  g.window = { setInterval: g.setInterval, clearInterval: g.clearInterval };
}

let failed = 0;
export function check(name: string, cond: boolean, detail = ''): void {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
}

/** Print the outcome; the process exits 1 if any check failed. */
export function finish(suite: string): void {
  if (failed) { console.error(`\n❌ ${suite}: ${failed} checks FAILED.`); process.exit(1); }
  console.log(`\n✅ ${suite}`);
}
