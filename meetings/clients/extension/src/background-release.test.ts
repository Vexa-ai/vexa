/**
 * The background worker releases what a session opened: on a switch-off, a lost connection, a stop,
 * a tab that left the meeting, and a restart of the worker; and it sends nothing taken during a pause. Drives the shipped background.ts over a
 * stub `chrome` and WebSocket.
 * Run: npx tsx src/background-release.test.ts
 */
const g = globalThis as any;
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const settle = async (): Promise<void> => { for (let i = 0; i < 60; i++) await Promise.resolve(); };

// ── stubs ──
const event = () => { const fns: any[] = []; return { addListener: (f: any) => fns.push(f), fire: (...a: any[]) => fns.forEach((f) => f(...a)) }; };
const area = (data: Record<string, any>) => ({
  data,
  async get(keys: string[]) { return Object.fromEntries(keys.filter((k) => k in data).map((k) => [k, data[k]])); },
  async set(v: Record<string, any>) { Object.assign(data, v); },
  async remove(k: string) { delete data[k]; },
});
const toTab: { tab: number; type: string }[] = [];
const toExtension: string[] = [];
const local = area({ apiKey: 'k', autoStart: true });
const sessionArea = area({});
let offscreenOpen = true;   // left open by a worker that is gone
let activeTab: any;
let mint: () => string | undefined = () => 'stream-2';
const chrome: any = {
  runtime: {
    id: 'ext', lastError: undefined, onMessage: event(), getURL: (p: string) => `chrome-extension://ext/${p}`,
    async sendMessage(m: any) { if (m.type !== 'STATUS') toExtension.push(m.type); return { ok: true }; }, reload() {},
  },
  storage: { local, session: sessionArea, onChanged: event() },
  tabs: {
    onRemoved: event(), onUpdated: event(),
    async sendMessage(tab: number, m: any) { toTab.push({ tab, type: m.type }); },
    async query(q: any) { return q.active ? [activeTab] : []; },
  },
  offscreen: {
    Reason: {}, async hasDocument() { return offscreenOpen; },
    async createDocument() { offscreenOpen = true; }, async closeDocument() { offscreenOpen = false; },
  },
  tabCapture: { getMediaStreamId: (_o: any, cb: (id?: string) => void) => cb(mint()) },
  scripting: { async executeScript() {} },
  sidePanel: { async setPanelBehavior() {}, async open() {} },
  action: { onClicked: event() },
};
class Socket {
  static OPEN = 1;
  static all: Socket[] = [];
  readyState = 0; sent: ArrayBuffer[] = []; closed = false;
  onmessage: any; onclose: any; onerror: any;
  constructor(readonly url: string) { Socket.all.push(this); }
  send(b: ArrayBuffer) { this.sent.push(b); }
  close() { this.closed = true; this.readyState = 3; }
  ready() { this.readyState = 1; this.onmessage({ data: JSON.stringify({ type: 'ready', meeting_id: 1 }) }); }
  drop(error = false) { this.readyState = 3; if (error) this.onerror(); this.onclose(); }
}
g.chrome = chrome;
g.WebSocket = Socket;
g.fetch = async () => ({ text: async () => 'stamp' });
const intervals: (() => void)[] = [];
g.setInterval = (f: () => void) => { intervals.push(f); return 0; };
const timers: (() => void)[] = [];
g.setTimeout = (f: () => void) => { timers.push(f); return 0; };

const ZOOM = { id: 7, url: 'https://app.zoom.us/wc/12345678901/start' };
const MEET = { id: 8, url: 'https://meet.google.com/abc-defg-hij' };
const say = (m: any, tab?: number) => chrome.runtime.onMessage.fire(m, tab ? { tab: { id: tab } } : {}, () => {});
const voice = (index: number, tab?: number) => say({ type: 'audio', index, pcm: [0.5, 0.5] }, tab);
const last = () => Socket.all[Socket.all.length - 1];
const pageGot = (type: string, tab = ZOOM.id) => toTab.filter((m) => m.type === type && m.tab === tab).length;
const forget = () => { toTab.length = 0; toExtension.length = 0; };
async function setMic(on: boolean) {
  local.data.captureMic = on;
  chrome.storage.onChanged.fire({ captureMic: { newValue: on } }, 'local');
  await settle();
}
async function start(tab: any): Promise<Socket> {
  activeTab = tab;
  say({ type: 'START' });
  await settle();
  last().ready();
  await settle();
  return last();
}
async function stop() { say({ type: 'STOP' }); await settle(); }

async function main() {
  await import('./background.js');
  await settle();
  console.log('\n=== the worker restarted ===');
  check('what a previous worker left open in the offscreen document is closed', !offscreenOpen);

  for (const error of [false, true]) {
    console.log(`\n=== switched on, connection ${error ? 'fails' : 'drops'}, switched off, new session ===`);
    await setMic(true);
    const first = await start(ZOOM);
    check('the page is told to open the microphone', pageGot('BEGIN_CAPTURE') === 1);
    voice(1000, ZOOM.id);
    check('its audio is sent', first.sent.length === 1);
    forget();
    first.drop(error);
    await settle();
    check('the drop releases the microphone', pageGot('END_CAPTURE') === 1, JSON.stringify(toTab));
    check('and the tab audio', toExtension.includes('TAB_CAPTURE_STOP'), toExtension.join());
    forget();
    await setMic(false);
    check('the switch-off reaches the page with no session running', pageGot('END_CAPTURE') === 1);
    const second = await start(ZOOM);
    voice(1000, ZOOM.id);
    voice(999);
    check('the new session does not open the microphone', pageGot('BEGIN_CAPTURE') === 0);
    check('and sends the tab audio only', second.sent.length === 1, `${second.sent.length} frame(s)`);
    check('tab audio is attached again without a click', toExtension.includes('TAB_CAPTURE_START'), toExtension.join());
    await stop();
    forget();
  }

  console.log('\n=== a drop, then a reconnect with the setting on ===');
  await setMic(true);
  (await start(ZOOM)).drop();
  await settle(); forget();
  const again = await start(ZOOM);
  check('the microphone opens again', pageGot('BEGIN_CAPTURE') === 1);
  voice(1000, ZOOM.id);
  check('and its audio is sent', again.sent.length === 1);
  voice(1000, 99);
  check('audio of another tab is not', again.sent.length === 1);
  forget();
  await setMic(false);
  voice(1000, ZOOM.id);
  check('switched off in the running session: released, nothing more sent', pageGot('END_CAPTURE') === 1 && again.sent.length === 1);
  await stop();
  again.onclose?.();
  forget();

  console.log('\n=== the close event of an ended session ===');
  const old = await start(ZOOM);
  await stop();
  const next = await start(ZOOM);
  forget();
  old.onclose(); old.onerror();
  await settle();
  check('leaves the running session alone', toTab.length === 0 && !next.closed);
  await stop();

  console.log('\n=== Google Meet and the voice note ===');
  const meet = await start(MEET);
  forget();
  meet.drop();
  await settle();
  check('a drop releases the page capture on Meet', pageGot('END_CAPTURE', MEET.id) === 1);
  const note = await start({ id: 9, url: 'https://example.org/' });
  voice(1000);
  check('a voice note is not governed by the switch', note.sent.length === 1);
  forget();
  note.drop();
  await settle();
  check('a drop releases the voice-note microphone', toExtension.includes('NOTE_CAPTURE_STOP'));

  console.log('\n=== stopped while something was still opening ===');
  activeTab = MEET;
  const sockets = Socket.all.length;
  say({ type: 'START' });
  await stop();
  check('a stop before the connection opens leaves it closed', Socket.all.length === sockets);
  await start(MEET);
  timers.length = 0;
  chrome.tabs.onUpdated.fire(MEET.id, { status: 'complete' }, MEET);
  await stop();
  forget();
  timers.splice(0).forEach((f) => f());
  check('a stop right after a reload is not undone', pageGot('BEGIN_CAPTURE', MEET.id) === 0);

  console.log('\n=== after a stop ===');
  const count = Socket.all.length;
  say({ type: 'AUTO_START', url: MEET.url }, MEET.id);
  await settle();
  check('the same meeting does not start again by itself', Socket.all.length === count);
  say({ type: 'AUTO_START', url: 'https://meet.google.com/xyz-abcd-efg' }, MEET.id);
  await settle();
  check('another meeting in that tab does', Socket.all.length === count + 1);
  await stop();
  await start(MEET);
  check('Start begins the stopped meeting again', Socket.all.length === count + 2);

  console.log('\n=== the tab leaves ===');
  forget();
  chrome.tabs.onUpdated.fire(MEET.id, { url: 'https://meet.google.com/landing' }, { ...MEET, url: 'https://meet.google.com/landing' });
  await settle();
  check('a page that is not the meeting ends the session', last().closed && pageGot('END_CAPTURE', MEET.id) === 1);
  await start(ZOOM);
  chrome.tabs.onUpdated.fire(ZOOM.id, { url: 'https://app.zoom.us/wc/' }, ZOOM);
  check('an in-call address without the id does not', !last().closed);
  forget();
  chrome.tabs.onRemoved.fire(ZOOM.id);
  await settle();
  check('closing the tab ends it', last().closed && toExtension.includes('TAB_CAPTURE_STOP'));

  console.log('\n=== paused ===');
  const paused = await start(ZOOM);
  say({ type: 'PAUSE' });
  const before = paused.sent.length;
  say({ type: 'chat-message', sender: 'Ann', text: 'typed during the pause' }, ZOOM.id);
  check('a chat line typed while paused is not sent', paused.sent.length === before, `${paused.sent.length - before} sent`);
  say({ type: 'RESUME' });
  say({ type: 'chat-message', sender: 'Ann', text: 'typed after Resume' }, ZOOM.id);
  check('one typed after Resume is', paused.sent.length === before + 1, `${paused.sent.length - before} sent`);
  await stop();

  console.log('\n=== another meeting tab ===');
  const own = await start(ZOOM);
  const sentBy = (tab: number | undefined, m: any) => { const n = own.sent.length; say(m, tab); return own.sent.length - n; };
  const hint = { type: 'speaker_activity', name: 'Bob', kind: 'dom-active' };
  const chat = { type: 'chat-message', sender: 'Bob', text: 'from the other call' };
  const names = { type: 'speakers', speakers: { 2: 'Bob' } };
  check('a speaker hint from another tab is not sent', sentBy(99, hint) === 0);
  check('nor its chat', sentBy(99, chat) === 0);
  check('nor its speaker names', sentBy(99, names) === 0);
  say({ type: 'capture-started', streams: 5 }, 99);
  check('nor does it set the stream count', (await new Promise<any>((r) => chrome.runtime.onMessage.fire({ type: 'STATUS' }, {}, r))).state.streams === 0);
  check('the captured tab\'s hint, chat and names are sent', sentBy(ZOOM.id, hint) === 1 && sentBy(ZOOM.id, chat) === 1 && sentBy(ZOOM.id, names) === 1);
  check('a hint from the extension\'s own pages (no tab) is sent', sentBy(undefined, hint) === 1);
  await stop();

  console.log('\n=== paused before the first recording chunk ===');
  const { decodeRecordingChunk, encodeRecordingChunk } = await import('@vexa/capture-codec');
  const header = [0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02, 0x03];   // EBML … Tracks
  const cluster = (b: number) => [0x1f, 0x43, 0xb6, 0x75, b, b, b];   // a Cluster: sound
  const recs = (sock: Socket) => sock.sent.map((b) => decodeRecordingChunk(b)).filter((r) => r);
  const b64 = (bytes: number[]) => Buffer.from(bytes).toString('base64');
  for (const [tab, viaFrame] of [[MEET, false], [ZOOM, true]] as const) {
    const sock = await start(tab);
    say({ type: 'PAUSE' });
    const chunk = (seq: number, bytes: number[]) => viaFrame
      ? say({ type: 'RECORDING_CHUNK', frame: [...new Uint8Array(encodeRecordingChunk(seq, false, 'webm', Uint8Array.from(bytes)))] })
      : say({ type: 'recording-chunk', seq, isFinal: false, mimeType: 'audio/webm', base64: b64(bytes) }, tab.id);
    chunk(0, [...header, ...cluster(1)]);
    chunk(1, cluster(2));
    say({ type: 'RESUME' });
    chunk(2, cluster(3));
    const got = recs(sock);
    const lane = viaFrame ? 'offscreen frame' : 'page chunk';
    check(`${lane}: the first chunk is sent while paused`, got.some((r) => r!.seq === 0), JSON.stringify(got.map((r) => r!.seq)));
    check(`${lane}: without its sound`, Buffer.compare(Buffer.from(got.find((r) => r!.seq === 0)?.bytes ?? []), Buffer.from(header)) === 0);
    check(`${lane}: a later chunk is not sent while paused, one after Resume is`, got.map((r) => r!.seq).join() === '0,2', JSON.stringify(got.map((r) => r!.seq)));
    await stop();
  }
  {
    const sock = await start(MEET);
    say({ type: 'PAUSE' });
    say({ type: 'recording-chunk', seq: 0, isFinal: false, mimeType: 'audio/webm', base64: b64([...header, ...cluster(1)]) }, MEET.id);
    check('a recording paused from its start until Stop sends nothing', recs(sock).length === 0, JSON.stringify(recs(sock).map((r) => r!.seq)));
    await stop();
  }

  console.log('\n=== Resume after a quiet pause ===');
  const realNow = Date.now;
  let shift = 0;
  Date.now = () => realNow() + shift;
  const status = () => new Promise<any>((r) => chrome.runtime.onMessage.fire({ type: 'STATUS' }, {}, r)).then((x) => x.state.status);
  await start(MEET);
  voice(1, MEET.id);
  say({ type: 'PAUSE' });
  shift += 10_000;
  say({ type: 'RESUME' });
  intervals.forEach((f) => f());
  check('a session resumed after a 10 s pause is not reported stalled', (await status()) === 'capturing', await status());
  shift += 7_000;
  intervals.forEach((f) => f());
  check('a real stall after Resume still is', (await status()) === 'no-signal', await status());
  Date.now = realNow;
  await stop();

  if (failed) throw new Error(`background-release: ${failed} check(s) failed`);
  console.log('\n✅ background-release: every end of a session releases what it opened.');
}
main().catch((e) => { throw e; });
export {};
