/**
 * What a LiveKit server that is not ours may tell the client library to connect to.
 *
 * A LiveKit server steers its client: the addresses media comes from, the STUN and TURN servers, another server to
 * go to. The library connects to all of them unasked. Each message from such a server is read here before the library
 * sees it. A media address that `admit` refuses is taken out. STUN and TURN servers are always taken out: such a server
 * may send the library on to another address, which nobody would check. The rest passes byte for byte.
 *
 * The messages are protobuf (`livekit_rtc.proto`, `SignalResponse`). Only the fields that carry addresses are opened.
 * A message that cannot be read ends the connection.
 */

/** Whether media may be exchanged with this address. */
export type AdmitAddress = (address: string) => boolean;

interface Field { number: number; wire: number; raw: Uint8Array; body: Uint8Array }
type Edit = (body: Uint8Array) => Promise<Uint8Array | null>;

const LENGTH_DELIMITED = 2;
const text = new TextDecoder('utf-8', { fatal: true });
const bytes = new TextEncoder();

function varint(buf: Uint8Array, at: number): [value: number, next: number] {
  let value = 0n;
  for (let i = 0; i < 10; i++) {
    const b = buf[at + i];
    if (b === undefined) break;
    value |= BigInt(b & 0x7f) << BigInt(7 * i);
    if (b < 0x80) return [Number(value), at + i + 1];
  }
  throw new Error('a number in a signalling message cannot be read');
}

function* fieldsOf(buf: Uint8Array): Generator<Field> {
  let at = 0;
  while (at < buf.length) {
    const start = at;
    const [key, afterKey] = varint(buf, at);
    if (key > 0xffffffff) throw new Error('a field of a signalling message cannot be read');
    const wire = key % 8;
    let body = afterKey, end: number;
    if (wire === 0) end = varint(buf, afterKey)[1];
    else if (wire === 1) end = afterKey + 8;
    else if (wire === 5) end = afterKey + 4;
    else if (wire === LENGTH_DELIMITED) { const [length, next] = varint(buf, afterKey); body = next; end = next + length; }
    else throw new Error('a field of a signalling message cannot be read');
    if (end > buf.length) throw new Error('a signalling message is cut short');
    yield { number: Math.floor(key / 8), wire, raw: buf.subarray(start, end), body: buf.subarray(body, end) };
    at = end;
  }
}

function lengthDelimited(number: number, body: Uint8Array): Uint8Array {
  const head: number[] = [];
  for (let n of [number * 8 + LENGTH_DELIMITED, body.length]) {
    while (n > 0x7f) { head.push((n % 128) + 128); n = Math.floor(n / 128); }
    head.push(n);
  }
  return Buffer.concat([Uint8Array.from(head), body]);
}

/** The message with the named fields edited; an edit that answers null takes its field out. */
async function edited(buf: Uint8Array, edits: Record<number, Edit>): Promise<Uint8Array> {
  const out: Uint8Array[] = [];
  for (const f of fieldsOf(buf)) {
    const edit = edits[f.number];
    if (!edit) { out.push(f.raw); continue; }
    if (f.wire !== LENGTH_DELIMITED) throw new Error('a field of a signalling message is not what it should be');
    const body = await edit(f.body);
    if (body) out.push(lengthDelimited(f.number, body));
  }
  return Buffer.concat(out);
}

const drop: Edit = async () => null;

/** The address of an ICE candidate, or null for a line that is none we can read. */
function candidateAddress(line: string): string | null {
  return /^(?:a=)?candidate:\S+ \d+ \S+ \d+ (\S+) \d+ typ \S/.exec(line)?.[1] ?? null;
}

const admits = (line: string, admit: AdmitAddress): boolean => {
  const address = candidateAddress(line);
  return address !== null && admit(address);
};

const sdp = (admit: AdmitAddress): Edit => async (body) => bytes.encode(
  text.decode(body).split('\n').filter((line) => !/^\s*a=\s*candidate/i.test(line) || admits(line, admit)).join('\n'));

/** One candidate sent apart, as JSON. An empty one says that there are no more. */
const candidateInit = (admit: AdmitAddress): Edit => async (body) => {
  let told: Record<string, unknown> | null;
  // The parser's own error quotes the message, and an error is logged.
  try { told = JSON.parse(text.decode(body)) as typeof told; } catch { throw new Error('a candidate that cannot be read'); }
  const { candidate, sdpMid, sdpMLineIndex, usernameFragment } = told ?? {};
  if (typeof candidate !== 'string' || (candidate !== '' && !admits(candidate, admit))) return null;
  return bytes.encode(JSON.stringify({ candidate, sdpMid, sdpMLineIndex, usernameFragment }));
};

/** One message of the server, with every address it may not name taken out. */
export function filterSignal(message: Uint8Array, admit: AdmitAddress): Promise<Uint8Array> {
  const description: Edit = (body) => edited(body, { 2: sdp(admit) });
  return edited(message, {
    1: (join) => edited(join, { 5: drop, 7: drop }),           // JoinResponse: ice_servers, alternative_url
    2: description,                                                         // answer
    3: description,                                                         // offer
    4: async (trickle) => {                                                 // TrickleRequest: candidateInit
      let refused = false;
      const out = await edited(trickle, { 1: async (raw) => {
        const kept = await candidateInit(admit)(raw);
        if (!kept) refused = true;
        return kept;
      } });
      return refused ? null : out;
    },
    8: (leave) => edited(leave, { 4: drop }),                               // LeaveRequest: regions
    19: (reconnect) => edited(reconnect, { 1: drop }),                      // ReconnectResponse: ice_servers
  });
}
