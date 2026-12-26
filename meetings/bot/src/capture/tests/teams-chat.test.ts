/**
 * Teams' chat from the page to the gate: the real page bundle (dist/browser-utils.global.js), the real bridge and the
 * real chat wiring, over a page double whose chat button opens a panel and whose editor takes only the host's input.
 *
 * With stop words the chat is read before anything is captured; a chat that cannot be read, or no longer can, ends in
 * a closed gate and a bot that leaves; without stop words the panel is not touched. The same lines are old and new as on
 * the other platforms (orchestrator/chat-consent.ts).
 * Run: npx tsx src/capture/tests/teams-chat.test.ts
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
let timerSeq = 0, now = Date.UTC(2026, 2, 10, 14, 0, 0);
const realNow = Date.now, began = realNow();
g.setInterval = (cb: () => void) => { timers.set(++timerSeq, cb); return timerSeq; };
g.clearInterval = (id: number) => { timers.delete(id); };
g.MutationObserver = class { observe() { /* the poll reads */ } disconnect() { /* */ } };
g.window = g;
Date.now = () => now + realNow() - began;     // real time passes too, for what waits by setTimeout
Object.defineProperty(performance, 'now', { value: () => Date.now(), configurable: true });
const settle = (): Promise<void> => new Promise((r) => { setImmediate(r); });
const realTime = (ms: number): Promise<void> => new Promise((r) => { setTimeout(r, ms); });
const wait = async (ms: number): Promise<void> => {
  for (let left = ms; left > 0; left -= 2000) { now += 2000; [...timers.values()].forEach((cb) => cb()); await settle(); }
};
new Function(readFileSync(BUNDLE, 'utf8'))();
for (const name of ['createTeamsChat', 'prepareTeamsChatSend', 'awaitTeamsChatLanded']) {
  check(`bundle: VexaBrowserUtils exports ${name}`, typeof g.VexaBrowserUtils?.[name] === 'function');
}

const STOP_WORDS = { platform: 'teams', botName: 'Notetaker', chatStopWords: ['stop'], chatReadFirst: true };
const pipeline = { feedAudio() { /* */ }, feedMixedAudio() { /* */ }, recordHint() { /* */ } } as unknown as BotPipeline;
/** The page functions of the capture. Of these the test sees only that they were started. */
const CAPTURE = ['startMixedCapture', 'startTransportSensor', 'startTeamsSignals'];

interface Room {
  opens?: boolean;
  composer?: boolean;
  list?: boolean;
  /** `ago`: its id says it was written that long before the let-in. Left out: nothing says when. */
  before?: Array<{ sender: string; text: string; ago?: number }>;
}

/** One launch, admitted: the bridge, the chat and the gate wired as in wiring/browser-meeting.ts. */
function launch(fields: object, { opens = true, composer = true, list: hasList = true, before = [] }: Room = {}) {
  g.__vexaTeamsChat?.destroy?.();    // the meeting before this one
  for (const k of Object.keys(g)) if (k.startsWith('__vexa')) delete g[k];
  timers.clear();
  now += 300_000;                    // what the page remembers of the last click and the last line is over
  const inv = fields as Invocation;
  const list = new El('div', { id: 'chat-pane-list' });
  const editor = new El('div', { 'data-tid': 'ckeditor', role: 'textbox', contenteditable: 'true' });
  const sendButton = new El('button', { 'data-tid': 'newMessageCommands-send' });
  const above = new El('div');
  const chatPanel = new El('aside', {}, [above, ...(composer ? [new El('div', {}, [editor, sendButton])] : [])]);
  const button = new El('button', { id: 'chat-button', 'aria-pressed': 'false' });
  const toolbar = new El('div', { role: 'toolbar' }, [button]);
  const body = new El('body', {}, [toolbar]);
  const show = (open: boolean): void => {
    button.attrs['aria-pressed'] = String(open);
    body.kids = [toolbar];
    if (open) body.append(chatPanel);
  };
  const panel = { opens, clicks: 0 };
  button.onclick = () => { panel.clicks++; if (panel.opens) show(true); };
  g.document = { body, querySelector: (s: string) => body.querySelector(s), querySelectorAll: (s: string) => body.querySelectorAll(s) };
  /** `at`: the message id is that time. Null: the page says nothing of when it was written. */
  const write = (sender: string, text: string, at: number | null = Date.now(), kind = 'fui-ChatMessage'): void => {
    if (!above.kids.length) above.append(list);
    list.append(new El('div', { 'data-tid': 'chat-pane-message', class: `${kind}__body`, ...(at === null ? {} : { 'data-mid': String(at) }) }, [
      new El('span', { 'data-tid': 'message-author-name' }, [], sender),
      new El('div', { id: 'content-x' }, [], text),
    ]));
  };
  if (hasList) above.append(list);
  before.forEach(({ sender, text, ago }) => write(sender, text, ago === undefined ? null : Date.now() - ago));
  const posted: string[] = [];
  sendButton.onclick = () => { posted.push(editor.ownText); write('Notetaker', editor.ownText, Date.now(), 'fui-ChatMyMessage'); editor.ownText = ''; };

  const ran: string[] = [], published: string[] = [], stops: string[] = [];
  const gate = createRefusalGate({ waiting: inv.chatNoticeFirst === true || readsChatFirst(inv) });
  const page = {
    async exposeFunction(name: string, fn: unknown): Promise<void> { g[name] = fn; },
    async evaluate(fn: (arg: never) => unknown, arg?: unknown): Promise<unknown> {
      if (fn.name) ran.push(fn.name);
      return CAPTURE.includes(fn.name) ? undefined : fn(arg as never);
    },
    // The host's own input, on what the page marked.
    locator: (sel: string) => ({ first: () => ({
      async fill(text: string): Promise<void> { body.querySelector(sel)!.ownText = text; },
      async isEnabled(): Promise<boolean> { return !!body.querySelector(sel); },
      async click(): Promise<void> { body.querySelector(sel)!.click(); },
      async press(): Promise<void> { sendButton.click(); },
    }) }),
  } as never;
  const transcript = { publish: async (s: { speaker: string; text: string }) => { published.push(`${s.speaker}: ${s.text}`); } } as unknown as TranscriptSink;
  const sender = createChatSender(page, inv);
  const chat = wireMeetingChat(inv, transcript, sender, gate);
  chat.letIn();
  chat.onReady({ stop: (_r?: string, why?: string) => { stops.push(`${why} ${gate.state}`); } });
  const started = (async () => {
    let heard = false;
    try { const stop = await startCaptureBridge(page, inv, pipeline, gate, undefined, chat); heard = true; return stop; }
    catch { return undefined; }
    finally { await chat.announce(heard); }
  })();
  return { gate, panel, show, write, ran, published, posted, stops, started, sender };
}

const logged: string[] = [];
console.log = (...a: unknown[]) => { logged.push(a.join(' ')); };
console.error = console.log;
{
  g.logBot = (m: string) => console.log(m);
  const m = launch(STOP_WORDS, { before: [{ sender: 'Ada', text: 'good morning', ago: 60_000 }, { sender: 'Ada', text: 'stop', ago: 6_000 }] });
  await settle();
  check('nothing is captured while the panel opens', m.gate.state === 'waiting' && !m.ran.includes('startMixedCapture'));
  await wait(8000);
  await m.started;
  check('the chat is read before the capture starts', m.ran.join() === ['startTeamsChat', ...CAPTURE].join(), m.ran.join());
  check('a stop word from before the bot was let in does not count, and the readable chat opens the gate',
    m.gate.state === 'open' && m.stops.length === 0, m.stops.join());
  check('a line from before is not kept', m.published.length === 0, m.published.join());
  check('the first look is logged with its delay', logged.some((l) => /first look \d+\.\d s after the bot was let in, 2 line/.test(l)));
  m.write('Ada', 'good afternoon');
  await wait(2000);
  check('a line is a chat segment of the transcript', m.published.join() === 'Ada: good afternoon', m.published.join());
  now += 20_000;
  m.show(false);
  m.write('Bo', 'Stop!');
  await wait(8000);
  check('a closed panel is opened again', m.panel.clicks === 2, String(m.panel.clicks));
  check('a stop word written meanwhile closes the gate, then the bot leaves', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
  check('the stop line is not kept', m.published.length === 1);
  await (await m.started)?.();
  check('the stop function ends the reader', !g.__vexaTeamsChat && timers.size === 0);
}
check('no name and no text in the bot\'s log', !/Ada|Bo\b|Notetaker|good (morning|afternoon)/.test(logged.join('\n')), logged.join(' | '));
{
  const m = launch(STOP_WORDS, { before: [{ sender: 'Bo', text: 'stop', ago: 3_000 }] });
  await wait(8000);
  await m.started;
  check('one up to five seconds older than the let-in counts: clocks differ', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const m = launch(STOP_WORDS, { before: [{ sender: 'Bo', text: 'stop' }] });
  await wait(8000);
  await m.started;
  check('with no time to prove it, one that stood there does not count', m.gate.state === 'open' && !m.stops.length, m.stops.join());
  m.write('Bo', 'stop', null);
  await wait(4000);
  check('the same word below it does', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const m = launch({ ...STOP_WORDS, chatNotice: 'Taking notes.\r\nWrite stop to end it.', chatNoticeFirst: true }, { list: false });
  await wait(20_000);
  check('a field and no list: nothing is written at once', m.posted.length === 0 && m.gate.state === 'waiting');
  await wait(16_000);
  await realTime(50);
  await wait(8000);
  await m.started;
  check('then the notice goes out as one line, once, and its line brings the list',
    m.posted.join('|') === 'Taking notes. Write stop to end it.' && m.gate.state === 'open' && !m.stops.length, [m.posted, m.gate.state, m.stops].join(' | '));
  check('the notice is not kept', m.published.length === 0, m.published.join());
  m.write('Bo', 'stop');
  await wait(4000);
  check('a stop word after the notice ends it', m.stops.join() === 'chat_stop:stop closed', m.stops.join());
}
{
  const m = launch(STOP_WORDS, { list: false });
  await wait(34_000);
  await m.started;
  check('a field, no list and no notice to post: the bot leaves', m.gate.closedFor === 'chat_not_readable' && !m.posted.length, m.stops.join());
}
{
  const m = launch(STOP_WORDS);
  await wait(8000);
  await m.started;
  const [bare, line] = [await m.sender.send('Stop!'), await m.sender.send('Say stop to end it')];
  await wait(4000);
  check('a line that is itself a stop word is not written', !bare.sent && bare.reason === 'stop_word' && m.posted.length === 1, JSON.stringify(bare));
  check('one that only contains it is, stops nothing and is not kept', line.sent && !m.stops.length && !m.published.length, JSON.stringify(line));
}
{
  const m = launch(STOP_WORDS, { composer: false, before: [{ sender: 'Ada', text: 'hello', ago: 60_000 }] });
  await wait(8000);
  await m.started;
  const sending = m.sender.send('hello all');
  for (let i = 0; i < 4; i++) { await wait(2000); await realTime(120); }
  const sent = await sending;
  check('a chat that is read and takes no line: the send says so',
    m.gate.state === 'open' && !sent.sent && sent.reason === 'no_composer', JSON.stringify(sent));
}
{
  const m = launch(STOP_WORDS, { opens: false });
  await wait(34_000);
  await m.started;
  check('a panel that does not open: the gate closes and the bot leaves, saying why',
    m.gate.closedFor === 'chat_not_readable' && m.stops.join() === 'chat_not_readable closed', m.stops.join());
  check('and no capture was started', !m.ran.includes('startMixedCapture'));
}
{
  const m = launch(STOP_WORDS);
  await wait(8000);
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
  const m = launch({ platform: 'teams', botName: 'Notetaker' });
  await m.started;
  await wait(4000);
  check('without stop words and notice: capture starts at once and the panel is not touched',
    m.gate.state === 'open' && m.panel.clicks === 0 && m.ran.join() === CAPTURE.join(), m.ran.join());
  await (await m.started)?.();
}
{
  const m = launch({ platform: 'teams', botName: 'Notetaker', chatNotice: 'Taking notes.' });
  await m.started;
  await realTime(50);
  check('a notice alone: the panel opens to write it, and nobody reads the chat',
    m.posted.join() === 'Taking notes.' && m.panel.clicks === 1 && !m.ran.includes('startTeamsChat'), [m.posted, m.panel.clicks].join());
  await (await m.started)?.();
}

console.log = say;
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nteams chat: all passed');
process.exit(0);
