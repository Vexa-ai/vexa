/**
 * Google Meet chat wiring — the page→Node boundary test, both directions.
 *
 * Drives the REAL page-side capture bundle (dist/browser-utils.global.js — the exact file the bot
 * injects via addInitScript) and the REAL startCaptureBridge / createChatSender against a fake
 * Playwright Page whose exposeFunction/evaluate run in-process over a DOM fixture of the Meet
 * chat panel:
 *   1. READ  — a participant's new chat line crosses __vexaChatMessage to the bridge's onChat
 *      sink with sender + text; history on screen at start is not delivered.
 *   2. WRITE — createChatSender on google_meet fills the composer and clicks send: through the
 *      bundle's sendGmeetChatMessage when the page has no Playwright locator, and with trusted
 *      Playwright input on the composer/send marks prepareGmeetChatSend sets when it has one; the
 *      line the bot just sent, once rendered, is NOT delivered back to onChat either way (the
 *      bundle's senders and reader share one recent-sent set). A send counts only once Meet shows
 *      the line in the message list: a line that never shows is `sent: false, not_landed`, logged
 *      `chat_send_failed`, never `chat_send: sent`.
 *   3. jitsi routes to postJitsiChatMessage (the conference's own API); a platform with no chat
 *      sender reports unsupported_platform without touching the page.
 * RED at any base where the bundle lacks createGmeetChat or the gmeet branch of the bridge does
 * not start it: zero chat arrivals.
 * Run: npx tsx src/capture/tests/gmeet-chat.test.ts
 */
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { createChatSender, lineLimitFor } from '../chat-send.js';
import type { Invocation } from '../../config/index.js';
import type { BotPipeline } from '../../transcription/lane.js';

let failed = 0;
const check = (name: string, cond: boolean, detail?: string) => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};

const BUNDLE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'dist', 'browser-utils.global.js');
if (!existsSync(BUNDLE)) {
  console.error(`❌ missing ${BUNDLE} — build the capture bundle first (pnpm --filter @vexa/bot build).`);
  process.exit(1);
}

// ── Minimal DOM shim: compound selectors with [attr], [attr="v"], [attr*="v" i], .class, tag ──
type Cond = (el: El) => boolean;
const simple = (sel: string): Cond => {
  const a = sel.match(/^\[([a-zA-Z0-9_-]+)(?:([*^]?=)"([^"]*)"(\s+i)?)?\]$/);
  if (a) {
    const [, name, op, raw, ci] = a;
    return (el) => {
      const got = el.getAttribute(name);
      if (got == null) return false;
      if (!op) return true;
      const v = ci ? got.toLowerCase() : got, want = ci ? raw.toLowerCase() : raw;
      return op === '=' ? v === want : op === '*=' ? v.includes(want) : v.startsWith(want);
    };
  }
  if (sel.startsWith('.')) return (el) => (el.attrs['class'] || '').split(/\s+/).includes(sel.slice(1));
  if (sel === '*') return () => true;
  return (el) => el.tag === sel.toLowerCase();
};
const compile = (selector: string): Cond => {
  const groups = selector.split(/,(?![^[]*\])/).map((s) => (s.trim().match(/(\[[^\]]*\]|[.#]?[a-zA-Z0-9_*-]+)/g) || []).map(simple));
  return (el) => groups.some((cs) => cs.every((c) => c(el)));
};
class El {
  kids: El[] = []; parentElement: El | null = null; value = ''; clicks = 0;
  constructor(public tag: string, public attrs: Record<string, string> = {}, kids: El[] = [], public ownText = '') { kids.forEach((k) => this.append(k)); }
  append(k: El): El { k.parentElement = this; this.kids.push(k); return k; }
  get textContent(): string { return this.ownText + this.kids.map((k) => k.textContent).join(''); }
  set textContent(v: string) { this.ownText = v; this.kids = []; }
  getAttribute(n: string): string | null { return n in this.attrs ? this.attrs[n] : null; }
  setAttribute(n: string, v: string): void { this.attrs[n] = v; }
  removeAttribute(n: string): void { delete this.attrs[n]; }
  hasAttribute(n: string): boolean { return n in this.attrs; }
  matches(sel: string): boolean { return compile(sel)(this); }
  all(): El[] { const out: El[] = []; const w = (e: El) => e.kids.forEach((k) => { out.push(k); w(k); }); w(this); return out; }
  querySelector(sel: string): El | null { return this.all().find(compile(sel)) || null; }
  querySelectorAll(sel: string): El[] { return this.all().filter(compile(sel)); }
  onclick: (() => void) | null = null;
  click(): void { this.clicks++; this.onclick?.(); }
  focus(): void { /* */ }
  dispatchEvent(): boolean { return true; }
}
const el = (tag: string, attrs: Record<string, string> = {}, kids: El[] = []) => new El(tag, attrs, kids);
const txt = (tag: string, text: string, attrs: Record<string, string> = {}) => new El(tag, attrs, [], text);
const group = (sender: string, id: string, text: string) => el('div', {}, [
  el('div', {}, [txt('div', sender, { class: 'poVWob' })]),
  el('div', {}, [el('div', { 'data-message-id': id }, [txt('div', text, { jsname: 'dTKtvb' })])]),
]);

const list = el('div', { jsname: 'xySENc' }, [group('Alice', 'h1', 'said before the bot joined')]);
const composer = el('textarea', { 'aria-label': 'Send a message' });
const sendBtn = el('button', { 'aria-label': 'Send a message' });
// Meet renders a sent line into the list when the send button is clicked (unless `meetRenders` is off).
let meetRenders = true, sentSeq = 0;
sendBtn.onclick = () => { if (meetRenders && composer.value) list.append(group('Notetaker', `sent${sentSeq++}`, composer.value)); };
const root = el('body', {}, [
  el('button', { 'aria-label': 'Chat with everyone', 'aria-pressed': 'true' }),
  el('aside', {}, [list, el('div', {}, [el('div', {}, [composer]), sendBtn])]),
]);

// ── Page-context shims on the REAL globalThis (the fake page.evaluate runs in-process) ──
const g = globalThis as unknown as Record<string, any>;
g.document = { body: root, querySelector: (s: string) => root.querySelector(s), querySelectorAll: (s: string) => root.querySelectorAll(s) };
const intervals: Array<() => void> = [];
g.setInterval = (cb: () => void) => { intervals.push(cb); return intervals.length; };
g.clearInterval = () => { /* controlled clock */ };
const observers: Array<() => void> = [];
g.MutationObserver = class { constructor(private cb: () => void) {} observe() { observers.push(this.cb); } disconnect() { /* */ } };
g.window = g;
// The gmeet AUDIO capture is not under test here — mark it started so the bridge skips it.
g.__vexaGmeetCapture = { stop() { /* */ } };
// The page's clock runs on, and each tick moves it past the reader's settle time.
const realNow = Date.now.bind(Date);
let ahead = 0;
Date.now = () => realNow() + ahead;
const tick = () => { ahead += 2500; intervals.forEach((cb) => cb()); };
const mutate = () => observers.forEach((cb) => cb());

new Function(readFileSync(BUNDLE, 'utf8'))();
const utils = g.VexaBrowserUtils as Record<string, unknown> | undefined;
check('bundle: VexaBrowserUtils exports createGmeetChat + sendGmeetChatMessage',
  typeof utils?.createGmeetChat === 'function' && typeof utils?.sendGmeetChatMessage === 'function',
  `keys: ${Object.keys(utils ?? {}).join(',')}`);

const page = {
  async exposeFunction(name: string, fn: unknown): Promise<void> { g[name] = fn; },
  async evaluate(fn: (arg: never) => unknown, arg?: unknown): Promise<unknown> { return fn(arg as never); },
} as never;
const pipeline: BotPipeline = {
  async start() { /* */ }, async stop() { /* */ }, feedAudio() { /* */ }, feedMixedAudio() { /* */ }, recordHint() { /* */ },
};
const inv = (platform: string) => ({ platform, botName: 'Vexa Bot', connectionId: 'test' }) as unknown as Invocation;

const chats: Array<{ sender: string; text: string }> = [];
const people: unknown[] = [];
const stop = await startCaptureBridge(page, inv('google_meet'), pipeline, createRefusalGate(), undefined,
  { onLine: (sender, text) => { chats.push({ sender, text }); } }, undefined, undefined, undefined, (seen) => people.push(seen));
check('the bundle watches who joins when somebody asked for it', typeof utils?.createGmeetPeople === 'function' && !!g.__vexaGmeetPeople);
(g.__vexaPeople as (arrivals: number, readable: boolean) => void)(2, true);
check('and a joining crosses to the bridge', JSON.stringify(people) === '[{"arrivals":2,"readable":true}]', JSON.stringify(people));
check('the gmeet branch started the chat reader from the bundle', !!g.__vexaGmeetChat);
tick();   // the reader takes the lines on screen as standing once the list has stood still
check('history on screen at start is not delivered', chats.length === 0, JSON.stringify(chats));

// 1. READ
list.append(group('Bob', 'b1', 'can the bot hear me?'));
mutate();
check('READ: a participant line crosses __vexaChatMessage to onChat with sender + text',
  chats.length === 1 && chats[0].sender === 'Bob' && chats[0].text === 'can the bot hear me?', JSON.stringify(chats));

// 2. WRITE
// Captures the bot's own console lines, to pin what a send logs.
const botLog: string[] = [];
const origLog = console.log, origErr = console.error;
const capture = (on: boolean) => {
  console.log = on ? (...a: unknown[]) => { botLog.push(a.join(' ')); } : origLog;
  console.error = on ? (...a: unknown[]) => { botLog.push(a.join(' ')); } : origErr;
};
const sender = createChatSender(page, inv('google_meet'));
const ok = await sender.send('yes, loud and clear');
check('WRITE: google_meet send fills the composer, clicks send, and the line lands', ok.sent && composer.value === 'yes, loud and clear' && sendBtn.clicks === 1,
  `ok=${JSON.stringify(ok)} value=${composer.value} clicks=${sendBtn.clicks}`);
// Rendered (on click) under a label other than the bot's name, so only the shared recent-sent set skips it.
mutate(); tick();
check('WRITE: the line the bot just sent is not delivered back to onChat', chats.length === 1, JSON.stringify(chats));

// 2b. WRITE through trusted input: a Playwright page fills the composer prepareGmeetChatSend marked
// and clicks the marked send button (the fake locator resolves the mark against the fixture).
const trustedOps: string[] = [];
const trustedPage = {
  ...(page as object),
  locator(sel: string) {
    const target = () => root.querySelector(sel);
    const handle = {
      async fill(t: string) { trustedOps.push(`fill ${sel}`); const el = target(); if (!el) throw new Error(`no ${sel}`); el.value = t; },
      async isEnabled() { return !!target(); },
      async click() { trustedOps.push(`click ${sel}`); const el = target(); if (!el) throw new Error(`no ${sel}`); el.click(); },
      async press(k: string) { trustedOps.push(`press ${k}`); },
    };
    return { first: () => handle };
  },
} as never;
const tok = await createChatSender(trustedPage, inv('google_meet')).send('sent with trusted input');
check('WRITE (trusted): Playwright fills the marked composer and clicks the marked send button',
  tok.sent && composer.value === 'sent with trusted input' && sendBtn.clicks === 2
    && JSON.stringify(trustedOps) === JSON.stringify(['fill [data-vexa-chat-composer]', 'click [data-vexa-chat-send]']),
  `ok=${tok} value=${composer.value} clicks=${sendBtn.clicks} ops=${JSON.stringify(trustedOps)}`);
mutate(); tick();
check('WRITE (trusted): the trusted line is not delivered back to onChat', chats.length === 1, JSON.stringify(chats));

// 2c. A send whose line never shows in Meet's list is a FAILURE on both paths — never logged as sent.
meetRenders = false;
botLog.length = 0;
capture(true);
const lostTrusted = await createChatSender(trustedPage, inv('google_meet'), { landWaitMs: 50 }).send('lost on the trusted path');
const lostPage = await createChatSender(page, inv('google_meet'), { landWaitMs: 50 }).send('lost on the page-side path');
capture(false);
meetRenders = true;
check('WRITE: a trusted send that never lands is sent:false not_landed',
  !lostTrusted.sent && lostTrusted.reason === 'not_landed', JSON.stringify(lostTrusted));
check('WRITE: a page-side send that never lands is sent:false not_landed',
  !lostPage.sent && lostPage.reason === 'not_landed', JSON.stringify(lostPage));
check('WRITE: an unlanded send logs chat_send_failed with its reason and never "chat_send: sent"',
  botLog.filter((l) => l.includes('chat_send_failed reason=not_landed')).length === 2 && !botLog.some((l) => l.includes('chat_send: sent')),
  JSON.stringify(botLog));

// 2d. Playwright's error for a failed step quotes the text it was typing: the log keeps the kind of the error only.
botLog.length = 0;
capture(true);
const failingPage = {
  ...(page as object),
  locator: () => ({ first: () => ({
    async fill(t: string) { throw Object.assign(new Error(`locator.fill: Timeout 5000ms exceeded.\nCall log:\n  - fill("${t}")`), { name: 'TimeoutError' }); },
  }) }),
} as never;
const retried = await createChatSender(failingPage, inv('google_meet')).send('words for the room only');
capture(false);
check('WRITE: a failed trusted step is logged without the text, and the page-side sender sends it',
  retried.sent && botLog.some((l) => l.includes('trusted path failed (TimeoutError)')) && !botLog.some((l) => l.includes('words for the room')),
  JSON.stringify(botLog));
mutate(); tick();

// ── Two lines at once: one after the other through the page's one text field, and one that hangs lets the next go. ──
{
  const typed: string[] = [];
  let hang = true;
  const field = {
    first: () => field, isEnabled: async () => true, press: async () => { /* not used */ }, click: async () => { typed.push('sent'); },
    fill: async (text: string) => { typed.push(text); if (text === 'hangs' && hang) await new Promise(() => { /* for ever */ }); await new Promise((r) => setTimeout(r, 10)); },
  };
  let looks = 0;
  const slowPage = { ...page, locator: () => field, evaluate: async (_fn: unknown, arg: unknown) =>
    ((arg as { name?: string }).name === 'prepareGmeetChatSend' ? { composer: 'c', send: 's', before: looks++ } : true) } as never;
  const two = createChatSender(slowPage, inv('google_meet'), { lineLimitMs: 100 });
  const [a, b] = await Promise.all([two.send('first'), two.send('second')]);
  check('two lines at once: the second waits for the first', a.sent && b.sent && typed.join() === 'first,sent,second,sent', typed.join());
  typed.length = 0;
  const [c, d] = await Promise.all([two.send('hangs'), two.send('after it')]);
  check('a line that hangs is a failure, and the next still goes', !c.sent && d.sent && typed.join() === 'hangs,after it,sent', typed.join());
  hang = false;
}
// ── A line that runs past its limit and then goes on is not typed over: the next one waits for it to end. ──
{
  const typed: string[] = [];
  const field = {
    first: () => field, isEnabled: async () => true, press: async () => { /* not used */ }, click: async () => { typed.push('sent'); },
    fill: async (text: string) => { typed.push(text); await new Promise((r) => setTimeout(r, text === 'slow' ? 150 : 10)); },
  };
  let looks = 0;
  const slowPage = { ...page, locator: () => field, evaluate: async (_fn: unknown, arg: unknown) =>
    ((arg as { name?: string }).name === 'prepareGmeetChatSend' ? { composer: 'c', send: 's', before: looks++ } : true) } as never;
  const sender = createChatSender(slowPage, inv('google_meet'), { lineLimitMs: 100 });
  const [late, next] = await Promise.all([sender.send('slow'), sender.send('next')]);
  check('a line past its limit is a failure, presses nothing after it, and the next is typed only once it has ended',
    !late.sent && next.sent && typed.join() === 'slow,next,sent', typed.join());
}

// ── A line's limit holds three land waits: the trusted path's, its check after a step threw, and the page-side one. ──
check('the default land wait keeps the 45 s line limit', lineLimitFor(8_000) === 45_000, String(lineLimitFor(8_000)));
check('a long land wait gets a limit past three of them', lineLimitFor(45_000) > 3 * 45_000, String(lineLimitFor(45_000)));


// 3. jitsi + unsupported platforms
const jitsiSent: string[] = [];
g.APP = { conference: { _room: { sendTextMessage: (t: string) => jitsiSent.push(t) } } };
// The conference shows the bot's own line once its server sent it round.
const jitsiChat: { messages: unknown[] } = { messages: [] };
g.APP.store = { getState: () => ({ 'features/chat': jitsiChat }) };
g.APP.conference._room.sendTextMessage = (t: string) => {
  jitsiSent.push(t);
  jitsiChat.messages = [...jitsiChat.messages, { id: 'own', message: t, messageType: 'local' }];
};
const jok = await createChatSender(page, inv('jitsi')).send('hi jitsi');
check('jitsi chat_send goes through postJitsiChatMessage (the conference API)', jok.sent && JSON.stringify(jitsiSent) === '["hi jitsi"]', JSON.stringify(jitsiSent));
// Embedded jitsi: the conference API is in an <iframe>, and the page around it has none.
const embeddedSent: string[] = [];
const embeddedFrame = {
  async evaluate(fn: (arg: unknown) => unknown, arg: unknown) {
    const saved = { APP: g.APP, bundle: g.VexaBrowserUtils };
    g.APP = { conference: { _room: { sendTextMessage: (t: string) => embeddedSent.push(t) } } };
    g.VexaBrowserUtils = { postJitsiChatMessage: async (t: string) => { g.APP.conference._room.sendTextMessage(t); return 'shown'; } };
    try { return await fn(arg); } finally { g.APP = saved.APP; g.VexaBrowserUtils = saved.bundle; }
  },
};
const embedder = {
  async evaluate(fn: (arg: unknown) => unknown, arg: unknown) {
    const saved = g.APP; g.APP = undefined;
    try { return await fn(arg); } finally { g.APP = saved; }
  },
  mainFrame() { return embedder; },
  frames() { return [embedder, embeddedFrame]; },
};
const eok = await createChatSender(embedder as never, inv('jitsi')).send('hi embedded');
check('jitsi chat_send reaches a conference inside an iframe',
  eok.sent && JSON.stringify(embeddedSent) === '["hi embedded"]' && jitsiSent.length === 1, JSON.stringify([eok, embeddedSent, jitsiSent]));
let touched = false;
const spyPage = { async evaluate() { touched = true; return true; } } as never;
const zok = await createChatSender(spyPage, inv('nextcloud_talk')).send('hi there');
check('a platform with no chat sender reports unsupported_platform without touching the page',
  !zok.sent && zok.reason === 'unsupported_platform' && !touched, JSON.stringify(zok));

await stop();
check('teardown destroys the chat reader', g.__vexaGmeetChat === null);

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ gmeet-chat-wiring: all checks passed');
process.exit(failed ? 1 : 0);
