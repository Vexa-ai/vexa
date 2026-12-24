/**
 * A clock for tests: import it first and time passes with the test's own work, not with the machine's.
 *
 * One turn of the event loop is one millisecond for `setTimeout`, `setInterval`, `Date` and `performance.now()`.
 * A busy machine turns the loop more slowly, and the clock slows down with it, so a wait of 30 ms cannot become
 * one of 80 ms, and an answer that comes within a few turns is never late. A test of many seconds runs in a
 * fraction of one.
 *
 * It fits a test whose work is done in this process, a server on the loopback address included. It does not fit
 * one that waits for a child process (a browser is one), a worker or the disk: their work takes no turns here.
 */
const turn = globalThis.setImmediate;
const RealDate = globalThis.Date;

let now = RealDate.now();
let order = 0;
let next = null;
/** The timers that have not fired, by number. */
const waiting = new Map();

class Timer {
  constructor(callback, ms, args, every) {
    Object.assign(this, { callback, args, every, held: true, ms: Math.max(1, Math.trunc(Number(ms)) || 1), id: ++order });
    this.refresh();
  }
  refresh() { this.at = now + this.ms; this.order = ++order; waiting.set(this.id, this); start(); return this; }
  ref() { this.held = true; start(); return this; }
  unref() { this.held = false; start(); return this; }
  hasRef() { return this.held; }
  close() { waiting.delete(this.id); return this; }
  [Symbol.toPrimitive]() { return this.id; }
}

/** Of the timers whose time has come, the one that was due first. */
function due() {
  let first;
  for (const t of waiting.values()) {
    if (t.at <= now && (!first || t.at < first.at || (t.at === first.at && t.order < first.order))) first = t;
  }
  return first;
}

/** One timer a turn, so that what it wakes runs before the next timer does. */
function step() {
  next = null;
  let t = due();
  if (!t) { now += 1; t = due(); }
  if (t?.every) { t.at = now + t.ms; t.order = ++order; } else if (t) waiting.delete(t.id);
  start();
  t?.callback(...t.args);
}

/** The loop turns while a timer waits; as in Node, timers that are all unref'd do not keep the process alive. */
function start() {
  if (!waiting.size) return;
  next ??= turn(step);
  if ([...waiting.values()].some((t) => t.held)) next.ref(); else next.unref();
}

const clear = (t) => { waiting.delete(typeof t === 'object' && t ? t.id : Number(t)); };
globalThis.setTimeout = (callback, ms, ...args) => new Timer(callback, ms, args, false);
globalThis.setInterval = (callback, ms, ...args) => new Timer(callback, ms, args, true);
globalThis.clearTimeout = clear;
globalThis.clearInterval = clear;
globalThis.Date = class Date extends RealDate {
  constructor(...args) { super(...(args.length ? args : [now])); }
  static now() { return now; }
};
Object.defineProperty(globalThis.performance, 'now', { configurable: true, writable: true, value: () => now - performance.timeOrigin });
