/**
 * The way to a user's own LiveKit server: which addresses it may lead to.
 *
 * Run: tsx src/adapters/tests/livekit-guarded.test.ts
 */
import { EventEmitter } from 'node:events';
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import WebSocket, { WebSocketServer } from 'ws';
import { guardLiveKitServer, type DialOptions } from '../livekit-guarded.js';
import { filterSignal } from '../livekit-signal-filter.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail ? ` — ${detail}` : ''}`); failed++; }
};

const num = (v: number): number[] => (v > 0x7f ? [(v % 128) + 128, ...num(Math.floor(v / 128))] : [v]);
/** A length-delimited protobuf field. */
const field = (n: number, body: string | Uint8Array): Buffer => {
  const b = Buffer.from(body as string);
  return Buffer.concat([Buffer.from([...num(n * 8 + 2), ...num(b.length)]), b]);
};
const flag = (n: number, v: number) => Buffer.from([...num(n * 8), v]);
const has = (b: Uint8Array, s: string) => Buffer.from(b).includes(s);
const same = (a: Uint8Array, b: Uint8Array) => Buffer.from(a).equals(Buffer.from(b));

const PUBLIC = '93.184.216.34', INTERNAL = '10.0.0.5';
const admit = (address: string) => address === PUBLIC;
const line = (address: string, start = 'a=') => `${start}candidate:1 1 udp 2130706431 ${address} 50000 typ host`;

{
  const kept = Buffer.concat([field(5, field(1, 'a participant update')), flag(18, 7)]);
  check('a message that names no address passes byte for byte', same(await filterSignal(kept, admit), kept));

  const sdp = ['v=0', 'c=IN IP4 0.0.0.0', line(PUBLIC), line(INTERNAL), line('inner.example.com'), line('127.0.0.1'),
    'a=candidate:odd', ` ${line(INTERNAL)}`, 'a=end-of-candidates', ''].join('\r\n');
  for (const [number, what] of [[2, 'an answer'], [3, 'an offer']] as const) {
    const out = await filterSignal(field(number, Buffer.concat([field(1, 'offer'), field(2, sdp), flag(3, 9)])), admit);
    const wanted = ['v=0', 'c=IN IP4 0.0.0.0', line(PUBLIC), 'a=end-of-candidates', ''].join('\r\n');
    check(`${what} keeps only the candidates at an admitted address`,
      same(out, field(number, Buffer.concat([field(1, 'offer'), field(2, wanted), flag(3, 9)]))), Buffer.from(out).toString());
  }

  const trickle = (candidate: unknown) => field(4, Buffer.concat([field(1, JSON.stringify({ candidate, sdpMid: '0', sdpMLineIndex: 0 })), flag(2, 1)]));
  check('a candidate at a public address passes', has(await filterSignal(trickle(line(PUBLIC, '')), admit), PUBLIC));
  check('the end of the candidates passes', (await filterSignal(trickle(''), admit)).length > 0);
  for (const bad of [line(INTERNAL, ''), line('inner.example.com', ''), 'nonsense', 5]) {
    check(`the candidate ${JSON.stringify(bad)} is left out, with its message`, (await filterSignal(trickle(bad), admit)).length === 0);
  }

  const relay = (url: string) => Buffer.concat([field(1, url), field(2, 'user'), field(3, 'pass')]);
  for (const [number, at, what] of [[1, 5, 'the answer to a join'], [19, 1, 'the answer to a reconnect']] as const) {
    const out = await filterSignal(field(number, Buffer.concat([field(at, relay(`turn:${PUBLIC}:3478?transport=udp`)),
      field(at, relay('turns:turn.example.com:443?transport=tcp')), field(at, relay(`stun:${PUBLIC}`)), flag(12, 1)])), admit);
    check(`no STUN or TURN server, a public one included, is left in ${what}`, same(out, field(number, flag(12, 1))), Buffer.from(out).toString());
  }
  check('another server to go to is left out of the answer to a join', !has(await filterSignal(field(1, field(7, 'wss://inner')), admit), 'inner'));
  check('and of a request to leave, whose reason stays',
    same(await filterSignal(field(8, Buffer.concat([flag(3, 2), field(4, field(1, 'wss://inner'))])), admit), field(8, flag(3, 2))));
  const why = await filterSignal(field(4, field(1, 'secret-words {')), admit).then(() => 'read', (e: Error) => e.message);
  check('a candidate that is no JSON is refused without quoting it', why !== 'read' && !why.includes('secret'), why);
  for (const [what, bad] of [['cut short', Buffer.from([10, 9, 1])], ['of another kind', flag(2, 1)], ['with a group', Buffer.from([11])],
    ['that is no text', field(2, field(2, Buffer.from([0xff, 0xfe])))]] as const) {
    check(`a message ${what} is refused whole`, await filterSignal(bad, admit).then(() => false, () => true));
  }
}

/** A server that records who came, and answers as told. */
async function farServer(greeting: Buffer[] = [], status?: number) {
  const seen: { url?: string; auth?: string; got: Buffer[] } = { got: [] };
  const http = createServer((_q, r) => { r.writeHead(200).end(); });
  const wss = new WebSocketServer({ noServer: true });
  http.on('upgrade', (req, socket, head) => {
    seen.url = req.url; seen.auth = req.headers.authorization;
    if (status) { socket.end(`HTTP/1.1 ${status} No\r\nLocation: http://${INTERNAL}/\r\nContent-Length: 11\r\n\r\nsecret text`); return; }
    wss.handleUpgrade(req, socket, head, (ws) => { ws.on('message', (d) => seen.got.push(d as Buffer)); for (const g of greeting) ws.send(g); });
  });
  await new Promise<void>((r) => http.listen(0, '127.0.0.1', r));
  const dialled: { url: string; options: DialOptions }[] = [];
  const port = (http.address() as AddressInfo).port;
  const dial = (url: string, options: DialOptions) => {
    dialled.push({ url, options });
    return new WebSocket(`ws://127.0.0.1:${port}${new URL(url).pathname}${new URL(url).search}`, { ...options, lookup: undefined });
  };
  return { seen, dialled, dial, close: () => { for (const c of wss.clients) c.terminate(); http.close(); } };
}
const connect = (url: string) => new Promise<{ ws?: WebSocket; status?: number; got: Buffer[] }>((resolve) => {
  const got: Buffer[] = [];
  const ws = new WebSocket(`${url}/rtc?x=1`, { headers: { authorization: 'Bearer t', cookie: 'c=1' } });
  ws.on('message', (d) => got.push(d as Buffer));
  ws.on('open', () => resolve({ ws, got }));
  ws.on('unexpected-response', (_q, r) => { r.resume(); resolve({ status: r.statusCode, got }); });
  ws.on('error', () => { /* told above */ });
});
const until = async (ok: () => boolean) => { for (let i = 0; i < 200 && !ok(); i++) await new Promise((r) => setTimeout(r, 5)); return ok(); };
const at = (...ips: string[]) => async () => ips;

{
  const offer = (address: string) => field(3, field(2, line(address)));
  const far = await farServer([offer(PUBLIC), offer(INTERNAL), flag(18, 1)]);
  const guarded = await guardLiveKitServer({ url: 'wss://live.example.com/kit/', resolver: at(PUBLIC), dial: far.dial });
  const near = await connect(guarded.url);
  check('the library is given an address on this machine', /^ws:\/\/127\.0\.0\.1:\d+$/.test(guarded.url));
  check('path, query and token reach the server', far.dialled[0].url === 'wss://live.example.com/kit/rtc?x=1' && far.seen.auth === 'Bearer t', JSON.stringify(far.seen));
  const pinned = await new Promise((r) => (far.dialled[0].options.lookup as any)('live.example.com', {}, (_e: unknown, a: string) => r(a)));
  check('the connection is made to the address that was checked, with no redirect followed', pinned === PUBLIC && far.dialled[0].options.followRedirects === false);
  check('its messages come in order, without the internal address', await until(() => near.got.length === 3)
    && has(near.got[0], PUBLIC) && !has(near.got[1], INTERNAL) && same(near.got[2], flag(18, 1)), String(near.got.length));
  near.ws!.send(Buffer.from([1, 2, 3]));
  check('what the library sends reaches the server as it is', await until(() => far.seen.got.length === 1) && same(far.seen.got[0], Buffer.from([1, 2, 3])));
  await guarded.close();
  check('closing ends the connection', await until(() => near.ws!.readyState === WebSocket.CLOSED));
  far.close();
}
for (const [what, ips, allow, reached] of [
  ['an internal address', [INTERNAL], [], false], ['one internal address among public ones', [PUBLIC, INTERNAL], [], false],
  ['the cloud\'s own address', ['169.254.169.254'], ['live.example.com'], false], ['no address', [], [], false],
  ['an internal address of a name the operator listed', [INTERNAL], ['live.example.com'], true],
  ['an internal address in a network the operator listed', [INTERNAL], ['10.0.0.0/24'], true],
] as [string, string[], string[], boolean][]) {
  const far = await farServer([field(3, field(2, `${line(INTERNAL)}\n${line('10.0.9.9')}`))]);
  const told: string[] = [];
  const guarded = await guardLiveKitServer({ url: 'wss://live.example.com', resolver: at(...ips), allow, dial: far.dial, log: (m) => told.push(m) });
  const near = await connect(guarded.url);
  check(`a server at ${what} is ${reached ? 'reached' : 'not reached'}`, !!near.ws === reached && far.dialled.length === (reached ? 1 : 0), JSON.stringify([near.status, far.dialled.length]));
  if (reached) check('media may come from the server\'s own address, not from another internal one',
    await until(() => near.got.length === 1) && has(near.got[0], INTERNAL) && !has(near.got[0], '10.0.9.9'));
  await guarded.close();
  far.close();
}
{
  let ip = PUBLIC;
  const far = await farServer();
  const guarded = await guardLiveKitServer({ url: 'wss://live.example.com', resolver: async () => [ip], dial: far.dial });
  const first = await connect(guarded.url);
  ip = INTERNAL;
  const second = await connect(guarded.url);
  check('a name that leads inside later is refused when the library connects again', !!first.ws && !second.ws && far.dialled.length === 1);
  await guarded.close(); far.close();
}
for (const [status, answered] of [[401, 401], [302, 502]]) {
  const far = await farServer([], status);
  const guarded = await guardLiveKitServer({ url: 'wss://live.example.com', resolver: at(PUBLIC), dial: far.dial });
  check(`a server that answers ${status} is told as ${answered}`, (await connect(guarded.url)).status === answered);
  const why = await fetch(`${guarded.url.replace('ws:', 'http:')}/rtc/validate`);
  check('its own words are not passed on, and nothing more is asked of it', why.status === 200 && (await why.text()) === '' && far.dialled.length === 1);
  await guarded.close(); far.close();
}
for (const [code, message] of [['UNABLE_TO_VERIFY_LEAF_SIGNATURE', 'certificate of a.secret.name'], [undefined, 'a.secret.name']] as const) {
  const told: string[] = [];
  const dial = () => {
    const ws = Object.assign(new EventEmitter(), { terminate() { /* never opened */ } });
    queueMicrotask(() => ws.emit('error', Object.assign(new Error(message), { code })));
    return ws as unknown as WebSocket;
  };
  const guarded = await guardLiveKitServer({ url: 'wss://live.example.com', resolver: at(PUBLIC), dial, log: (m) => told.push(m) });
  check(`a connection that fails (${code ?? 'no code'}) is told as 502`, (await connect(guarded.url)).status === 502);
  check('and the log says why by its code only', told.length === 1 && told[0].includes(code ?? 'did not answer') && !told[0].includes('secret'), told.join());
  await guarded.close();
}
check('an address that is not wss:// is refused', await guardLiveKitServer({ url: 'ws://live.example.com' }).then(() => false, () => true));

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
