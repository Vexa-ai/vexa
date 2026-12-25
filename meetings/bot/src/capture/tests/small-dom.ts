/**
 * A small DOM for the chat tests: elements with attributes, text and children, found by compound selectors with [attr],
 * [attr="v"], [attr*="v"], [attr^="v"], .class, #id and tag.
 */
type Cond = (el: El) => boolean;
const simple = (sel: string): Cond => {
  const a = sel.match(/^\[([a-zA-Z0-9_-]+)(?:([*^]?=)"([^"]*)")?\]$/);
  if (a) {
    const [, name, op, want] = a;
    return (el) => {
      const got = el.getAttribute(name);
      return got !== null && (!op || (op === '=' ? got === want : op === '*=' ? got.includes(want) : got.startsWith(want)));
    };
  }
  if (sel.startsWith('.')) return (el) => (el.attrs.class || '').split(/\s+/).includes(sel.slice(1));
  if (sel.startsWith('#')) return (el) => el.attrs.id === sel.slice(1);
  return (el) => sel === '*' || el.tag === sel;
};
const compile = (selector: string): Cond => {
  const groups = selector.split(',').map((s) => (s.trim().match(/(\[[^\]]*\]|[.#]?[a-zA-Z0-9_*-]+)/g) || []).map(simple));
  return (el) => groups.some((conds) => conds.every((c) => c(el)));
};
export class El {
  readonly nodeType = 1;
  kids: El[] = []; parentElement: El | null = null; onclick: (() => void) | null = null;
  constructor(public tag: string, public attrs: Record<string, string> = {}, kids: El[] = [], public ownText = '') { kids.forEach((k) => this.append(k)); }
  append(k: El): El { k.parentElement = this; this.kids.push(k); return k; }
  get textContent(): string { return this.ownText + this.kids.map((k) => k.textContent).join(''); }
  get tagName(): string { return this.tag.toUpperCase(); }
  get childElementCount(): number { return this.kids.length; }
  getAttribute(n: string): string | null { return n in this.attrs ? this.attrs[n] : null; }
  get childNodes(): Array<El | { nodeType: 3; nodeValue: string }> {
    return [...(this.ownText ? [{ nodeType: 3 as const, nodeValue: this.ownText }] : []), ...this.kids];
  }
  closest(sel: string): El | null {
    const fits = compile(sel);
    for (let el: El | null = this; el; el = el.parentElement) if (fits(el)) return el;
    return null;
  }
  matches(sel: string): boolean { return compile(sel)(this); }
  all(): El[] { return this.kids.flatMap((k) => [k, ...k.all()]); }
  querySelector(sel: string): El | null { return this.all().find(compile(sel)) || null; }
  querySelectorAll(sel: string): El[] { return this.all().filter(compile(sel)); }
  click(): void { this.onclick?.(); }
  setAttribute(n: string, v: string): void { this.attrs[n] = v; }
  removeAttribute(n: string): void { delete this.attrs[n]; }
  dispatchEvent(): boolean { return true; }
}
