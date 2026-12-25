/**
 * Zoom's chat from the page to the gate: the real page bundle (dist/browser-utils.global.js), the real bridge and the
 * real chat wiring, over a page double whose chat button opens and closes a panel.
 *
 * With stop words the chat is read before anything is captured; a chat that cannot be read, or no longer can, ends in
 * a closed gate and a bot that leaves; without stop words the panel is not touched. A stop word from before the bot was
 * let in does not count, and the bot's own lines go to everyone and never stop it.
 * Run: npx tsx src/capture/tests/zoom-chat.test.ts
 */
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startCaptureBridge } from '../bridge.js';
import { createRefusalGate } from '../../refusal/gate.js';
import { wireMeetingChat } from '../../wiring/meeting-chat.js';
import { readsChatFirst, type Invocation } from '../../config/index.js';
import { createChatSender } from '../chat-send.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import type { BotPipeline } from '../../transcription/lane.js';
import { El } from './small-dom.js';

let failed = 0;
const say = console.log;
const check = (name: string, cond: boolean, detail = ''): void => {
  say(`  ${cond ? '✅' : '❌'} ${name}${cond || !detail ? '' : ` — ${detail}`}`);
  if (!cond) failed++;
};

const BUNDLE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'dist', 'browser-utils.global.js');
if (!existsSync(BUNDLE)) {
  console.error(`❌ missing ${BUNDLE} — build the capture bundle first (pnpm --filter @vexa/bot build).`);
  process.exit(1);
}

// ── The page's globals, with a clock the test moves ──
const g = globalThis as unknown as Record<string, any>;
const timers = new Map<number, () => void>();
let timerSeq = 0, now = 1_000;
const realNow = Date.now, began = realNow();
g.setInterval = (cb: () => void) => { timers.set(++timerSeq, cb); return timerSeq; };
g.clearInterval = (id: number) => { timers.delete(id); };
g.MutationObserver = class { observe() { /* the poll reads */ } disconnect() { /* */ } };
g.window = g;
Date.now = () => now + realNow() - began;     // real time passes too, for what waits by setTimeout
const settle = (): Promise<void> => new Promise((r) => { setImmediate(r); });
const realTime = (ms: number): Promise<void> => new Promise((r) => { setTimeout(r, ms); });
const wait = async (ms: number): Promise<void> => {
  for (let left = ms; left > 0; left -= 2000) { now += 2000; [...timers.values()].forEach((cb) => cb()); await settle(); }
};
new Function(readFileSync(BUNDLE, 'utf8'))();
check('bundle: VexaBrowserUtils exports createZoomChat', typeof g.VexaBrowserUtils?.createZoomChat === 'function');

const STOP_WORDS = { platform: 'zoom', botName: 'Notetaker', chatStopWords: ['stop'], chatReadFirst: true };
const pipeline = { feedAudio() { /* */ }, feedMixedAudio() { /* */ }, recordHint() { /* */ } } as unknown as BotPipeline;

/** One launch, admitted: the bridge, the chat and the gate wired as in wiring/browser-meeting.ts. */
function launch(fields: object, { opens = true, before = [] as Array<[string, string]> } = {}) {
  g.__vexaZoomChat?.destroy?.();     // the meeting before this one
  for (const k of Object.keys(g)) if (k.startsWith('__vexa')) delete g[k];
  timers.clear();
  const inv = fields as Invocation;
  const list = new El('div', { class: 'chat-container__chat-list' });
  const editor = new El('div', { class: 'tiptap ProseMirror', contenteditable: 'true' });
  const sendButton = new El('button', { class: 'chat-rtf-box__send' });
  const receiver = new El('button', { id: 'chatReceiverMenu' }, [new El('span', { class: 'chat-receiver-list__label' }, [], 'Everyone')]);
  const chatPanel = new El('div', {}, [list, new El('div', {}, [receiver]), new El('div', {}, [editor]), sendButton]);
  const button = new El('button', { 'aria-label': 'open the chat panel' });
  const body = new El('body', {}, [button]);
  const show = (open: boolean): void => {
    button.attrs['aria-label'] = `${open ? 'close' : 'open'} the chat panel`;
    body.kids = [button];
    if (open) body.append(chatPanel);
  };
  const panel = { opens, clicks: 0 };
  button.onclick = () => { panel.clicks++; if (panel.opens) show(true); };
  g.document = { body, querySelector: (s: string) => body.querySelector(s), querySelectorAll: (s: string) => body.querySelectorAll(s),
    execCommand: (what: string, _ui: boolean, text: string) => { editor.ownText = what === 'insertText' ? text : ''; return true; } };
  const write = (sender: string, text: string): void => {
    list.append(new El('div', { class: 'chat-item' }, [
      new El('span', { class: 'chat-item__sender' }, [], sender),
      new El('div', { class: 'new-chat-message__container' }, [new El('div', { class: 'chat-rtf-box__display' }, [], text)]),
    ]));
  };
  before.forEach(([sender, text]) => write(sender, text));
  const posted: string[] = [];
  sendButton.onclick = () => { posted.push(editor.ownText); write('Notetaker', editor.ownText); editor.ownText = ''; };

  const ran: string[] = [], published: string[] = [], stops: string[] = [];
  const gate = createRefusalGate({ waiting: readsChatFirst(inv) });
  const page = {
    async exposeFunction(name: string, fn: unknown): Promise<void> { g[name] = fn; },
    // Only the chat runs here: of the capture, that it was started, and in which state of the gate's reader.
    async evaluate(fn: (arg: never) => unknown, arg?: unknown): Promise<unknown> {
      ran.push(fn.name);
      return fn.name === 'startPerTrackCapture' ? undefined : fn(arg as never);
    },
  } as never;
  const transcript = { publish: async (s: { speaker: string; text: string }) => { published.push(`${s.speaker}: ${s.text}`); } } as unknown as TranscriptSink;
  const chat = wireMeetingChat(inv, transcript, createChatSender(page, inv), gate);
  chat.letIn();
  chat.onReady({ stop: (_r?: string, why?: string) => { stops.push(`${why} ${gate.state}`); } });
  const started = (async () => {
    let heard = false;
    try { const stop = await startCaptureBridge(page, inv, pipeline, gate, undefined, chat); heard = true; return stop; }
    catch { return undefined; }
    finally { await chat.announce(heard); }
  })();
  return { gate, panel, show, write, ran, published, posted, stops, started, page };
}

const pageOf = (m: { page: unknown }): never => m.page as never;
const logged: string[] = [];
console.log = (...a: unknown[]) => { logged.push(a.join(' ')); };
console.error = console.log;
{
  g.logBot = (m: string) => console.log(m);
  const m = launch(STOP_WORDS, { before: [['Ada', 'good morning']] });
  await settle();
  check('nothing is captured while the panel opens', m.gate.state === 'waiting' && !m.ran.includes('startPerTrackCapture'));
  await wait(4000);
  await m.started;
  check('the chat is read before the capture starts', m.ran.join() === 'startZoomChat,startPerTrackCapture', m.ran.join());
  check('the readable chat opens the gate', m.gate.state === 'open' && m.stops.length === 0);
  check('a line from before that is not kept', m.published.length === 0, m.published.join());
  m.write('Ada', 'good afternoon');
  await wait(2000);
  check('a line is a chat segment of the transcript, as on Google Meet', m.published.join() === 'Ada: good afternoon', m.published.join());
  m.show(false);
  m.write('Bo', 'Stop!');
  await wait(4000);
  check('a closed panel is opened again', m.panel.clicks === 2);
  check('a stop word written meanwhile closes the gate, then the bot leaves', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
  check('the stop line is not kept', m.published.length === 1);
  await (await m.started)?.();
  check('the stop function ends the reader', !g.__vexaZoomChat && timers.size === 0);
}
check('no name and no text in the bot\'s log', !/Ada|Bo\b|Notetaker|good (morning|afternoon)/.test(logged.join('\n')), logged.join(' | '));
{
  const m = launch(STOP_WORDS, { before: [['Bo', 'stop']] });
  await wait(4000);
  await m.started;
  check('a stop word from before the bot was let in does not count',
    m.gate.state === 'open' && !m.stops.length && !m.published.length, m.stops.join());
  m.write('Bo', 'stop');
  await wait(2000);
  check('the same word by the same person again does', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const notice = 'Taking notes. Write stop to end it.';
  const m = launch({ ...STOP_WORDS, chatNotice: notice, chatNoticeFirst: true });
  await wait(4000);
  await realTime(400);
  await m.started;
  await wait(2000);
  check('the notice is posted once, opens the gate and stops nothing',
    m.posted.join() === notice && m.gate.state === 'open' && !m.stops.length, [m.posted, m.gate.state, m.stops].join(' | '));
  check('and is not kept', m.published.length === 0, m.published.join());
  m.write('Bo', 'stop');
  await wait(2000);
  check('a stop word after the notice ends it', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const m = launch(STOP_WORDS);
  await wait(4000);
  await m.started;
  const sender = createChatSender(pageOf(m), STOP_WORDS as unknown as Invocation);
  const [bare, line] = [await sender.send('Stop!'), await sender.send('Say stop to end it')];
  await wait(2000);
  check('a line that is itself a stop word is not written', !bare.sent && bare.reason === 'stop_word' && m.posted.length === 1, JSON.stringify(bare));
  check('one that only contains it is, and stops nothing', line.sent && !m.stops.length && m.gate.state === 'open', JSON.stringify(line));
}
for (const name of ['Notetaker', 'You']) {
  const m = launch(STOP_WORDS);
  await wait(4000);
  await m.started;
  m.write(name, 'stop');
  await wait(2000);
  check(`somebody called ${name} can stop it too`, m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const m = launch(STOP_WORDS, { opens: false });
  await wait(32_000);
  await m.started;
  check('a panel that does not open: the gate closes and the bot leaves, saying why',
    m.gate.closedFor === 'chat_not_readable' && m.stops.join() === 'chat_not_readable closed', m.stops.join());
  check('and no capture was started', !m.ran.includes('startPerTrackCapture'));
}
{
  const m = launch(STOP_WORDS);
  await wait(4000);
  await m.started;
  m.panel.opens = false;
  m.show(false);
  await wait(20_000);
  check('a panel closed for a moment ends nothing', m.gate.state === 'open');
  await wait(14_000);
  check('one that stays closed: the gate closes and the bot leaves',
    m.gate.closedFor === 'chat_not_readable' && m.stops.join() === 'chat_not_readable closed', m.stops.join());
}
{
  const { createZoomChat } = g.VexaBrowserUtils;
  delete g.VexaBrowserUtils.createZoomChat;
  const m = launch(STOP_WORDS);
  await m.started;
  g.VexaBrowserUtils.createZoomChat = createZoomChat;
  check('a capture script without the reader: the bot leaves', m.gate.closedFor === 'chat_not_readable' && m.stops.length === 1);
}
{
  const m = launch({ ...STOP_WORDS, platform: 'nextcloud_talk' });
  await m.started;
  check('asked on a platform with no such reader: the bot leaves', m.gate.closedFor === 'chat_not_readable' && m.stops.length === 1);
}
{
  const m = launch({ platform: 'zoom', botName: 'Notetaker' });
  await m.started;
  await wait(4000);
  check('without stop words: capture starts at once and the panel is not touched',
    m.gate.state === 'open' && m.panel.clicks === 0 && m.ran.join() === 'startPerTrackCapture', m.ran.join());
  await (await m.started)?.();
}

console.log = say;
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nzoom chat: all passed');
process.exit(0);
