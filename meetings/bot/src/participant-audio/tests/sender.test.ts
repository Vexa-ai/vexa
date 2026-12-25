/** The feed against real receivers on this machine: honest, lying, stalled, lost, and an address inside our network. */
import { createHmac } from 'node:crypto';
import { createServer } from 'node:net';
import WebSocket, { WebSocketServer } from 'ws';
import type { Invocation } from '../../config/index.js';
import { createRefusalGate, type Frame, type RefusalGate, type Who } from '../../refusal/gate.js';
import { createOnePersonFilter } from '../../refusal/leave-one-out.js';
import { createParticipantAudio, type ParticipantAudio } from '../index.js';
import { Sender } from '../sender.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
async function until(what: () => boolean, ms = 5000): Promise<boolean> {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(10)) if (what()) return true;
  return what();
}
const hmac = (text: string) => `sha256=${createHmac('sha256', SECRET).update(text).digest('hex')}`;
const SECRET = 'test-secret-test-secret-test-secret';
const PCM = new Float32Array(4096).fill(0.25);
/** Zoom's own behaviour is tested as if it were switched on. */
const ALL_ON = new Set<string>();

/** What a launch with the feed always has: the meeting is told, and somebody can say no. */
const TOLD = { chatNotice: 'Write stop to end it.', chatStopWords: ['stop'] };
const chatIsRead = { isRead: async () => true, postNotice: async () => true };
/** The page sees who is there, and the notice stands. */
async function tell(feed: ParticipantAudio): Promise<void> {
  feed.people({ arrivals: 1, readable: true });
  await feed.beforeNotice();
  feed.notice(true);
}

interface Got { texts: any[]; states: any[]; frames: Buffer[]; sockets: WebSocket[]; connections: number }

async function receiver(proof: (challenge: string) => string | undefined, onSocket?: (s: WebSocket) => void) {
  const got: Got = { texts: [], states: [], frames: [], sockets: [], connections: 0 };
  const server = new WebSocketServer({ port: 0, host: '127.0.0.1' });
  await new Promise((r) => server.once('listening', r));
  server.on('connection', (socket, request) => {
    got.connections++;
    got.sockets.push(socket);
    const h = request.headers as Record<string, string>;
    const signed = h['x-vexa-signature'] === hmac(`${h['x-vexa-timestamp']}.participant-audio.v1.${h['x-vexa-challenge']}`);
    if (!signed) check('the bot signs each connection', false, h);
    socket.on('message', (data, binary) => {
      if (binary) { got.frames.push(data as Buffer); return; }
      const message = JSON.parse(data.toString());
      (message.type === 'sound_state' ? got.states : got.texts).push(message);
    });
    const answer = proof(h['x-vexa-challenge']);
    if (answer) socket.send(JSON.stringify({ type: 'accept', proof: answer }));
    onSocket?.(socket);
  });
  return { got, server, url: `ws://127.0.0.1:${(server.address() as { port: number }).port}` };
}
const honest = (challenge: string) => hmac(`accept.${challenge}`);

/** A gate whose refusals the test decides: the real one can only close for everybody so far. */
function testGate() {
  const readers = new Set<(f: Frame) => void>(), listeners = new Set<() => void>();
  let isOut: RefusalGate['isOut'] = () => false;
  return {
    offer(f: Frame) { for (const r of readers) r(f); },
    onPass(r: (f: Frame) => void) { readers.add(r); return () => { readers.delete(r); }; },
    onRefusal(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
    isOut: (who: Who) => isOut(who),
    refuse(out: RefusalGate['isOut']) { isOut = out; for (const l of listeners) l(); },
    closeAll() { /* not used here */ }, state: 'open' as const, closedFor: undefined,
  };
}
async function feedTo(url: string, now?: () => number, platform = 'google_meet') {
  const inv = { platform, meeting_id: 7, nativeMeetingId: 'abc-defg-hij', connectionId: 'c1', ...TOLD,
    participantAudio: { url, secret: SECRET } } as unknown as Invocation;
  const gate = testGate();
  let allowed = false;      // sound was allowed long before anything these tests say
  const clock = () => (allowed ? (now ?? Date.now)() : -1e6);
  const feed = createParticipantAudio(inv, gate, chatIsRead, {
    dial: async (u, headers) => new WebSocket(u, { headers, perMessageDeflate: false }), retryMs: 20, log: () => { /* quiet */ }, now: clock, off: ALL_ON })!;
  await tell(feed);
  await sleep(0);
  allowed = true;
  return {
    frame: (channel: number, name: string | undefined, pcm: Float32Array, tsMs: number) =>
      gate.offer({ channel, name, nameSource: 'inferred', pcm, tsMs }),
    refuse: gate.refuse,
    close: () => feed.close(),
  };
}
const stop = async (feed: Pick<ParticipantAudio, 'close'>, server: WebSocketServer) => {
  await feed.close();
  for (const c of server.clients) c.terminate();
  await new Promise((r) => server.close(r));
};

/** Nobody is sent before the meeting was told and somebody there can say no. */
async function toldFirst(): Promise<void> {
  for (const [what, launch] of [['no notice', { ...TOLD, chatNotice: undefined }], ['a blank notice', { ...TOLD, chatNotice: ' ' }],
    ['no word to refuse with', { ...TOLD, chatStopWords: [] }]] as const) {
    const inv = { platform: 'google_meet', ...launch, participantAudio: { url: 'wss://sound.example.com/', secret: SECRET } } as unknown as Invocation;
    check(`${what} in the launch: no feed`, createParticipantAudio(inv, createRefusalGate(), chatIsRead) === undefined);
  }
  // `chatNoticeFirst` is off, so the gate itself is open from the start.
  const open = async () => {
    const r = await receiver(honest);
    let read = true;
    const inv = { platform: 'google_meet', ...TOLD, chatNoticeFirst: false, participantAudio: { url: r.url, secret: SECRET } } as unknown as Invocation;
    const gate = createRefusalGate();
    let lands = true, posted = 0;
    const feed = createParticipantAudio(inv, gate, { isRead: async () => read, postNotice: async () => { posted++; await sleep(20); return lands; } }, {
      dial: async (u, headers) => new WebSocket(u, { headers }), log: () => { /* quiet */ }, askChatEveryMs: 10, retryMs: 20,
      joinings: { quietMs: 60, busyQuietMs: 60, apartMs: 0, retryMs: 20, tickMs: 5 } })!;
    feed.people({ arrivals: 1, readable: true });
    await feed.beforeNotice();
    await until(() => r.got.states.length > 0);
    /** `fullInMs`: when the frame's last sample is taken; it is 256 ms long. */
    const say = (name: string, fullInMs = 1000) => gate.offer({ channel: 0, name, nameSource: 'inferred', pcm: PCM, tsMs: Date.now() + fullInMs });
    return { ...r, feed, say, chat: (is: boolean) => { read = is; }, notices: () => posted, lands: (is: boolean) => { lands = is; } };
  };
  {
    const { got, server, feed, say, chat } = await open();
    say('Anna');
    await sleep(50);
    check('before the notice: no sound and no name, and the receiver is told why',
      got.frames.length === 0 && got.texts.length === 1 && got.states.length === 1 && got.states[0].reason === 'notice_pending', got.texts);
    feed.notice(true);
    await until(() => got.states.at(-1)?.on === true);
    say('Anna', 0);
    await sleep(50);
    check('what was said before the notice is not sent after it, nor a frame that began before',
      got.frames.length === 0 && got.texts.length === 1, got.texts);
    say('Anna');
    await until(() => got.frames.length === 1);
    check('after the notice the sound goes out', got.frames.length === 1 && got.texts.at(-1)?.name === 'Anna', got.texts);
    const before = got.texts.length;
    chat(false);
    await until(() => got.states.at(-1)?.on === false);
    say('Anna'); say('Bo');
    await sleep(50);
    check('the chat cannot be read any more: the sound stops, why is said, and nobody is named',
      got.frames.length === 1 && got.states.at(-1).reason === 'chat_unreadable' && got.texts.length === before, got.texts);
    got.sockets[0].terminate();
    await until(() => got.connections === 2 && got.texts.length > before);
    await sleep(50);
    check('nor on a new connection meanwhile', got.texts.slice(before).map((t) => t.type).join() === 'hello', got.texts.slice(before));
    chat(true);
    await until(() => got.texts.at(-1)?.type === 'stream_opened');
    check('the chat is read again: the open streams are stated', got.states.at(-1).on === true && got.texts.at(-1).name === 'Anna', got.texts);
    say('Anna');
    await until(() => got.frames.length === 2);
    check('the chat is read again: the sound goes on, on the same stream',
      got.frames.length === 2 && got.frames[0].readUInt16BE(2) === got.frames[1].readUInt16BE(2));
    await stop(feed, server);
  }
  {
    const { got, server, feed, say } = await open();
    feed.notice(false);
    await until(() => got.states.length === 2);
    say('Anna');
    feed.notice(true);
    await sleep(50);
    say('Anna');
    await sleep(50);
    check('a notice that could not be posted: no sound in this meeting, and why is said',
      got.frames.length === 0 && got.texts.length === 1 && got.states.at(-1).reason === 'notice_not_posted', got.states);
    await stop(feed, server);
  }
  { // A normal end: the page stops reading the chat while the feed is still saying goodbye.
    const { got, server, feed, say, chat } = await open();
    feed.notice(true);
    await until(() => got.states.at(-1)?.on === true);
    say('Anna');
    const closing = feed.close();
    chat(false);
    say('Anna');
    await sleep(50);
    await Promise.all([closing, feed.close()]);
    await until(() => got.texts.at(-1)?.type === 'bye');
    check('at the end what waited arrives, then the goodbye, and no reason that is not true',
      got.frames.length === 1 && got.texts.filter((t) => t.type === 'bye').length === 1 && got.states.at(-1).on === true, got.states);
    await stop(feed, server);
  }
  { // The connection is lost with sound waiting, somebody joins, and the receiver comes back during the pause.
    const { got, server, feed, say, lands } = await open();
    feed.notice(true);
    await until(() => got.states.at(-1)?.on === true);
    lands(false);
    for (const c of server.clients) c.terminate();
    await sleep(5);
    say('Anna');
    feed.people({ arrivals: 2, readable: true });
    await until(() => got.connections === 2 && got.states.at(-1)?.reason === 'notice_not_posted');
    await sleep(50);
    check('a receiver that comes back during a pause gets no sound of a stream it was not told of',
      got.frames.length === 0 && !JSON.stringify(got.texts).includes('Anna'), got.texts);
    check('and is told what it did not get', got.texts.some((t) => t.type === 'gap' && t.reason === 'disconnected'), got.texts);
    await stop(feed, server);
  }
  { // Somebody joins, and then the notice cannot be posted any more.
    const { got, server, feed, say, notices, lands } = await open();
    feed.notice(true);
    await until(() => got.states.at(-1)?.on === true);
    say('Anna');
    await until(() => got.frames.length === 1);
    feed.people({ arrivals: 2, readable: true });
    say('Anna'); say('Bo');
    await until(() => got.states.at(-1)?.on === false);
    check('somebody joins: from then no sound of anybody, no name, and the receiver is told why and when',
      got.frames.length === 1 && got.states.at(-1).reason === 'somebody_joined' && got.states.at(-1).at_ms > 0 && !JSON.stringify(got.texts).includes('Bo'), got);
    await until(() => got.states.at(-1)?.on === true);
    say('Anna');
    await until(() => got.frames.length === 2);
    check('one more notice stands: the receiver is told, the open stream is stated again, and the sound goes on',
      notices() === 1 && got.texts.at(-1)?.name === 'Anna' && got.frames.length === 2 && got.connections === 1, got.texts);
    check('every pause has its end, each with a time', got.states.map((s) => s.on).join() === 'false,true,false,true'
      && got.states.every((s, i) => i === 0 || s.at_ms >= got.states[i - 1].at_ms), got.states);
    feed.people({ arrivals: 2, readable: false });
    await until(() => got.states.at(-1)?.reason === 'joinings_unseen');
    say('Anna');
    await sleep(100);
    check('the bot cannot see whether somebody joins: no sound, and no notice for nobody', got.frames.length === 2 && notices() === 1, got.states);
    lands(false);
    feed.people({ arrivals: 3, readable: true });
    await until(() => got.states.at(-1)?.reason === 'notice_not_posted');
    say('Anna');
    await sleep(50);
    check('the notice does not show in the chat: the sound stays off, and why is said', got.frames.length === 2 && notices() === 4, got.states);
    await stop(feed, server);
  }
  { // The notice stands, but the chat cannot be read from the start.
    const { got, server, feed, say, chat } = await open();
    chat(false);
    feed.notice(true);
    await until(() => got.states.length === 2);
    say('Anna');
    await sleep(50);
    check('a chat that is never read: no sound', got.frames.length === 0 && got.states.at(-1).reason === 'chat_unreadable', got.states);
    await stop(feed, server);
  }
}

async function main(): Promise<void> {
  await toldFirst();
  check('off: without the launch field there is no feed', createParticipantAudio({ platform: 'zoom' } as Invocation, createRefusalGate(), chatIsRead) === undefined);
  for (const platform of ['teams', 'jitsi'] as const) {
    const inv = { platform, ...TOLD, participantAudio: { url: 'wss://sound.example.com/', secret: SECRET } } as unknown as Invocation;
    check(`${platform}: a mix is never sent as somebody's sound`, createParticipantAudio(inv, createRefusalGate(), chatIsRead) === undefined);
  }

  {
    const inv = { platform: 'zoom', ...TOLD, participantAudio: { url: 'wss://sound.example.com/', secret: SECRET } } as unknown as Invocation;
    check('zoom is switched off: a launch that asks for it gets no feed', createParticipantAudio(inv, createRefusalGate(), chatIsRead) === undefined);
  }

  { // The order of things on a good connection.
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url);
    await until(() => got.texts.length > 0);
    feed.frame(0, 'Anna', PCM, 1000);
    feed.frame(1, undefined, PCM, 1000);
    await until(() => got.frames.length === 2);
    check('hello comes first', got.texts[0]?.type === 'hello' && got.texts[0].meeting_id === 7, got.texts);
    check('each stream is opened before its sound', got.texts[1]?.name === 'Anna' && got.texts[2]?.attribution === 'unattributed', got.texts);
    check('the sound arrives whole', got.frames[0].length === 16 + 8192 && got.frames[0].readUInt16BE(2) === got.texts[1].stream);
    await feed.close();
    await until(() => got.texts.at(-1)?.type === 'bye');
    check('the end is said', got.texts.at(-1)?.type === 'bye', got.texts.at(-1));
    await stop(feed, server);
  }
  for (const [what, proof] of [['a wrong proof', () => `sha256=${'0'.repeat(64)}`], ['another connection\'s proof', () => honest('00')]] as const) {
    const { got, server, url } = await receiver(proof);
    const feed = await feedTo(url);
    feed.frame(0, 'Anna', PCM, 1000);
    await until(() => got.connections === 3);
    await sleep(300);
    check(`${what}: nothing is sent, no name, no meeting`, got.texts.length === 0 && got.frames.length === 0, got.texts);
    check(`${what}: three connections, then no more`, got.connections === 3, got.connections);
    await stop(feed, server);
  }
  { // No answer at all: silence towards the receiver while it waits.
    const { got, server, url } = await receiver(() => undefined);
    const feed = await feedTo(url);
    feed.frame(0, 'Anna', PCM, 1000);
    await until(() => got.connections === 1);
    await sleep(100);
    check('a receiver that has not answered gets nothing', got.texts.length === 0 && got.frames.length === 0);
    await stop(feed, server);
  }
  { // The connection is lost in the middle.
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url);
    await until(() => got.texts.length > 0);
    feed.frame(0, 'Anna', PCM, 1000);
    await until(() => got.frames.length === 1);
    const stream = got.texts[1].stream;
    got.sockets[0].terminate();
    await sleep(5);
    got.texts.length = 0;
    feed.frame(0, 'Anna', PCM, 1256);
    await until(() => got.frames.length === 2);
    check('it connects again and states the open streams', got.texts[0]?.type === 'hello' && got.texts[1]?.stream === stream && got.texts[1].name === 'Anna', got.texts);
    await stop(feed, server);
  }
  { // A connection that died without a word: the receiver never answers a ping.
    const { got, server, url } = await receiver(honest, (socket) => { (socket as unknown as { _autoPong: boolean })._autoPong = false; });
    const lines: string[] = [];
    const sender = new Sender({ url, secret: SECRET, greeting: () => [], log: (line) => lines.push(line), retryMs: 20, pingMs: 60,
      dial: async (u, headers) => new WebSocket(u, { headers }) });
    await until(() => got.connections === 2);
    check('a connection without an answer to a ping is given up and made again',
      got.connections >= 2 && lines.includes('connection lost: no answer to a ping'), lines);
    await sender.close();
    for (const c of server.clients) c.terminate();
    await new Promise((r) => server.close(r));
  }
  { // A quiet meeting: nothing to send, and the receiver answers pings.
    const { got, server, url } = await receiver(honest);
    const sender = new Sender({ url, secret: SECRET, greeting: () => [], log: () => { /* quiet */ }, retryMs: 20, pingMs: 60,
      dial: async (u, headers) => new WebSocket(u, { headers }) });
    await until(() => got.connections === 1);
    await sleep(400);
    check('a connection that answers pings stays', got.connections === 1, got.connections);
    await sender.close();
    for (const c of server.clients) c.terminate();
    await new Promise((r) => server.close(r));
  }
  { // Sound lost while the receiver was away is said after the greeting.
    let clock = 0;
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url, () => clock);
    await until(() => got.texts.length > 0);
    feed.frame(0, 'Anna', PCM, 1000);
    await until(() => got.frames.length === 1);
    got.sockets[0].terminate();
    await sleep(5);
    got.texts.length = 0;
    feed.frame(0, 'Anna', PCM, 1256);
    clock = 6000;
    feed.frame(0, 'Anna', PCM, 7000);
    await until(() => got.frames.length === 2);
    check('after a loss longer than 5 s the order is hello, streams, gap',
      got.texts.map((t) => t.type).join() === 'hello,stream_opened,gap', got.texts);
    check('the gap says what was lost', got.texts[2]?.reason === 'disconnected' && got.texts[2].frames === 1, got.texts[2]);
    await stop(feed, server);
  }
  for (const [platform, time] of [['google_meet', 10_000 - 256], ['zoom', 10_000]] as const) {
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url, undefined, platform);
    feed.frame(0, 'Anna', PCM, 10_000);
    await until(() => got.frames.length === 1);
    check(`${platform}: the header has the time of the first sample`, Number(got.frames[0].readBigUInt64BE(8)) === time, got.frames[0].readBigUInt64BE(8).toString());
    await stop(feed, server);
  }
  { // A receiver that finds our signature wrong just closes, as the guide's example does.
    const { got, server, url } = await receiver(() => undefined, (socket) => socket.close());
    const feed = await feedTo(url);
    await until(() => got.connections === 3);
    await sleep(300);
    check('closing without an answer: three connections, then no more', got.connections === 3, got.connections);
    await stop(feed, server);
  }
  { // A receiver that stops reading.
    let clock = 0;
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url, () => clock);
    await until(() => got.texts.length > 0);
    (got.sockets[0] as unknown as { _socket: { pause(): void; resume(): void } })._socket.pause();
    const started = performance.now();
    const before = process.memoryUsage().rss;
    for (let i = 0; i < 8000; i++) { clock = i * 256; feed.frame(0, 'Anna', PCM, clock); }
    const each = (performance.now() - started) / 8000;
    check('a stalled receiver costs the caller under 1 ms a frame', each < 1, each);
    // Loopback buffers hold several MB; what the feed itself keeps is 5 s, about 160 KB.
    check('34 minutes of sound are not kept in memory', process.memoryUsage().rss - before < 80e6, process.memoryUsage().rss - before);
    await sleep(50);
    (got.sockets[0] as unknown as { _socket: { resume(): void } })._socket.resume();
    await until(() => got.texts.some((t) => t.type === 'gap'));
    const gap = got.texts.find((t) => t.type === 'gap');
    check('the loss is said', gap?.reason === 'slow_receiver' && gap.frames > 0 && gap.to_ms > gap.from_ms, gap);
    await stop(feed, server);
  }
  { // Somebody refuses while sound is waiting for a stalled receiver.
    const { got, server, url } = await receiver(honest);
    const feed = await feedTo(url);
    await until(() => got.texts.length > 0);
    feed.frame(1, 'Bo', PCM, 0);
    await until(() => got.frames.length === 1);
    const socket = (got.sockets[0] as unknown as { _socket: { pause(): void; resume(): void } })._socket;
    socket.pause();
    for (let i = 0; i < 4000; i++) feed.frame(0, 'Anna', PCM, i);
    feed.refuse(({ name }) => name !== 'Bo');
    await until(() => got.connections === 2);
    const second = got.sockets[1];
    const late: any[] = [];
    second.on('message', (d, binary) => late.push(binary ? (d as Buffer).readUInt16BE(2) : JSON.parse(d.toString())));
    feed.frame(1, 'Bo', PCM, 9000);
    await until(() => late.some((l) => typeof l === 'number'));
    const open = got.texts.filter((t) => t.type === 'stream_opened' && t.name === 'Bo').at(-1);
    check('after a refusal only the others\' sound goes out', late.filter((l) => typeof l === 'number').every((n) => n === open.stream), late.slice(0, 5));
    check('the new connection does not name the person', !JSON.stringify(late.filter((l) => typeof l === 'object')).includes('Anna'), late);
    await stop(feed, server);
  }
  { // The real gate closes for everybody.
    const { got, server, url } = await receiver(honest);
    const gate = createRefusalGate();
    const inv = { platform: 'google_meet', ...TOLD, participantAudio: { url, secret: SECRET } } as unknown as Invocation;
    const feed = createParticipantAudio(inv, gate, chatIsRead, { dial: async (u, headers) => new WebSocket(u, { headers }), log: () => { /* quiet */ } })!;
    await tell(feed);
    await until(() => got.states.at(-1)?.on === true);
    const offer = (name: string | undefined, channel: number) => gate.offer({ channel, name, nameSource: 'inferred', pcm: PCM, tsMs: Date.now() + 1000 });
    offer('Anna', 0); offer(undefined, 1);
    await until(() => got.frames.length === 2);
    gate.closeAll('participant_refused');
    offer('Anna', 0); offer('Bo', 1);
    await until(() => got.texts.filter((t) => t.type === 'stream_closed').length === 2);
    await sleep(50);
    const closed = got.texts.filter((t) => t.type === 'stream_closed');
    check('a closed gate ends every stream and says why, not who',
      closed.length === 2 && closed.every((c) => c.reason === 'participant_refused' && c.at_ms > 0 && !('name' in c)), closed);
    check('no sound follows', got.frames.length === 2, got.frames.length);
    check('and the receiver is told why', got.states.at(-1)?.on === false && got.states.at(-1).reason === 'participant_refused', got.states);
    await feed.close();
    for (const c of server.clients) c.terminate();
    await new Promise((r) => server.close(r));
  }
  { // One person is left out of a Google Meet while the others' sound goes on.
    const { got, server, url } = await receiver(honest);
    const gate = createRefusalGate({ stampedWhenFull: true, onePersonAtATime: { filter: createOnePersonFilter } });
    const inv = { platform: 'google_meet', ...TOLD, chatLeaveOutWords: ['not me'], participantAudio: { url, secret: SECRET } } as unknown as Invocation;
    const feed = createParticipantAudio(inv, gate, chatIsRead, { dial: async (u, headers) => new WebSocket(u, { headers }), log: () => { /* quiet */ }, retryMs: 20 })!;
    feed.notice(true);
    await until(() => got.states.at(-1)?.on === true);
    const start = Date.now() + 1000;
    const offer = (channel: number, name: string | undefined, tsMs: number) => gate.offer({ channel, name, nameSource: 'inferred', pcm: PCM, tsMs });
    offer(0, 'Anna', start); offer(1, 'Bo', start); offer(2, undefined, start);
    await until(() => got.frames.length === 3);
    const streamOf = (name: string | null) => got.texts.filter((t) => t.type === 'stream_opened' && t.name === name).at(-1)?.stream;
    const [anna, bo, nobody] = ['Anna', 'Bo', null].map(streamOf);
    gate.shown({ tMs: start, lit: [], unnamed: 0, tiles: ['Anna', 'Bo'] });
    const before = got.texts.length;
    check('they can be left out', gate.refuse('Bo', start));
    /** Eight seconds: first Bo speaks, whatever name the page puts on it, then Anna. Bo's sound is louder. */
    for (let t = start + 250; t <= start + 8000; t += 250) {
      const lit = t < start + 4000 ? 'Bo' : 'Anna';
      gate.shown({ tMs: t, lit: [lit], unnamed: 0, tiles: ['Anna', 'Bo'] });
      gate.offer({ channel: 0, name: 'Anna', nameSource: 'inferred', tsMs: t, pcm: new Float32Array(4096).fill(lit === 'Bo' ? 0.5 : 0.25) });
    }
    await until(() => got.frames.length > 5);
    await sleep(50);
    const later = got.texts.slice(before), sound = got.frames.slice(3);
    check('their stream and the one of nobody known end with the reason, not with a name',
      JSON.stringify(later.filter((t) => t.type === 'stream_closed').map((t) => [t.stream, t.reason])) === JSON.stringify([[bo, 'participant_refused'], [nobody, 'participant_refused']]), later);
    check('their name does not go out any more', !JSON.stringify(later).includes('Bo'), later);
    check('the other one goes on, on the same stream, and nothing of theirs is in it', sound.length > 5
      && sound.every((f) => f.readUInt16BE(2) === anna && f.readInt16LE(16) < 0.3 * 32768), sound.length);
    const texts = got.texts.length;
    got.sockets.at(-1)!.terminate();
    await until(() => got.texts.slice(texts).some((t) => t.type === 'stream_opened'));
    await sleep(50);
    const again = got.texts.slice(texts);
    check('a new connection is told of the other one only', JSON.stringify(again.filter((t) => t.type === 'stream_opened').map((t) => t.name)) === '["Anna"]' && !JSON.stringify(again).includes('Bo'), again);
    await feed.close();
    for (const c of server.clients) c.terminate();
    await new Promise((r) => server.close(r));
  }
  { // The real dialler: an address inside our network is never reached.
    let reached = 0;
    const trap = createServer((s) => { reached++; s.destroy(); });
    await new Promise<void>((r) => trap.listen(0, '127.0.0.1', r));
    const port = (trap.address() as { port: number }).port;
    for (const url of [`wss://127.0.0.1:${port}/`, `wss://localhost:${port}/`, `wss://[::1]:${port}/`, `wss://2130706433:${port}/`, 'wss://169.254.169.254/', `ws://127.0.0.1:${port}/`]) {
      const lines: string[] = [];
      const inv = { platform: 'zoom', ...TOLD, participantAudio: { url, secret: SECRET } } as unknown as Invocation;
      const feed = createParticipantAudio(inv, createRefusalGate(), chatIsRead, { off: ALL_ON, log: (l) => lines.push(l), retryMs: 60_000 })!;
      await until(() => lines.length > 0);
      check(`refused: ${url.replace(String(port), 'port')}`, lines[0]?.startsWith('not connected'), lines);
      check('the log names neither address nor secret', !lines.join().includes(SECRET) && !lines.join().includes('127.0.0.1'));
      await feed.close();
    }
    { // A name that is public when checked and inside our network when the socket looks it up.
      const lines: string[] = [];
      let asked = 0;
      const inv = { platform: 'zoom', ...TOLD, participantAudio: { url: `wss://turns.example.com:${port}/`, secret: SECRET } } as unknown as Invocation;
      const feed = createParticipantAudio(inv, createRefusalGate(), chatIsRead, {
        off: ALL_ON, resolver: async () => [asked++ === 0 ? '93.184.215.14' : '127.0.0.1'], log: (l) => lines.push(l), retryMs: 60_000 })!;
      await until(() => lines.length > 0);
      check('a name that turns inward after the check is refused by the socket', asked === 2 && lines[0] === 'connection error: EVEXAREFUSED', { asked, lines });
      await feed.close();
    }
    check('the inside server was never reached', reached === 0, reached);
    await new Promise((r) => trap.close(r));
  }
}
await main();
process.exit(failed ? 1 : 0);
