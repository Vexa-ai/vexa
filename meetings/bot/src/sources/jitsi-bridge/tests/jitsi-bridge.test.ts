/**
 * L2: a Jitsi bridge's packets become each person's sound, under the name the server gave or none. The entries are the
 * ones meeting-api writes; the packets are real Opus. Run: npx tsx src/sources/jitsi-bridge/tests/jitsi-bridge.test.ts
 */
import { readFileSync } from 'node:fs';
import type { AudioStreamReader, StreamEntry } from '../../../recording/voice-note.js';
import type { BackendCapture } from '../../port.js';
import { sourceBackend } from '../../index.js';
import { createJitsiBridge } from '../bridge.js';
import { createOpusDecoders } from '../opus.js';

const tone = JSON.parse(readFileSync(new URL('./tone.opus.json', import.meta.url), 'utf8')) as { mono: string[]; stereo: string[] };
let failed = 0;
const check = (name: string, cond: boolean, detail: unknown = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${JSON.stringify(detail)}`}`);
  if (!cond) failed++;
};
const T0 = 1_760_000_000_000;

/** A stream whose entries are all there already; read past its end, it waits as Redis does. */
class Script implements AudioStreamReader {
  readonly entries: StreamEntry[] = [];
  private n = 0;
  private newest = '';
  add(atMs: number, entry: object | 'end' | 'alive'): this {
    const id = `${T0 + atMs}-${this.n++}`;
    if (typeof entry === 'object' && 'open' in entry && 'c' in entry) this.newest = String(entry.c);
    if (entry === 'end') entry = { c: this.newest, over: true };
    this.entries.push(entry === 'alive' ? { id, alive: true } : { id, frame: new Uint8Array(Buffer.from(JSON.stringify(entry))) });
    return this;
  }
  /** `count` packets of a tag from `clockMs` on its connection's clock, arriving as they are spoken. */
  speak(c: string, tag: string, openedAt: number, clockMs: number, order: number, count = 25, packets = tone.mono): this {
    for (let i = 0; i < count; i++) {
      this.add(openedAt + clockMs + i * 20, { c, tag, n: order + i, ts: (clockMs + i * 20) * 48, opus: packets[i % packets.length] });
    }
    return this;
  }
  async read(afterId: string, blockMs: number): Promise<StreamEntry[]> {
    const from = afterId === '0-0' ? 0 : this.entries.findIndex((e) => e.id === afterId) + 1;
    if (from >= this.entries.length) await new Promise((r) => setTimeout(r, Math.min(blockMs, 5)));
    return this.entries.slice(from, from + 64);
  }
}

interface Heard {
  audio: Array<{ channel: number; pcm: Float32Array; ts: number }>;
  people: Array<{ channel: number; key: string; name?: string }>;
  gaps: Array<{ channel: number; fromMs: number; toMs: number; reason: string }>;
  faults: string[]; ended: string[];
  /** Frames of a channel nobody was told of yet. */
  toldLate: number;
}

async function listen(script: AudioStreamReader, more: { quietMs?: number; waitMs?: number; stopAfterMs?: number } = {}) {
  const heard: Heard = { audio: [], people: [], gaps: [], faults: [], ended: [], toldLate: 0 };
  let closed = 0, over = () => { /* */ };
  const end = new Promise<void>((r) => { over = r; });
  const backend = createJitsiBridge({ name: 'jitsi_bridge', reader: script, decoders: createOpusDecoders(), waitMs: more.waitMs ?? 200,
    quietMs: more.quietMs ?? 60_000, blockMs: 10, handoverMs: 30, close: async () => { closed++; }, log: () => { /* */ } });
  const verdict = await backend.join.join(() => { /* */ });
  if (verdict !== 'admitted') return { heard, verdict, closed: () => closed };
  const capture: BackendCapture = {
    mix: () => { heard.faults.push('mix'); }, speaking: () => { heard.faults.push('speaking'); },
    audio: (channel, _name, pcm, ts) => {
      if (!heard.people.some((p) => p.channel === channel)) heard.toldLate++;
      heard.audio.push({ channel, pcm, ts });
    },
    person: (who) => { heard.people.push(who); },
    gap: (gap) => { heard.gaps.push(gap); },
    fault: (code) => { heard.faults.push(code); },
    ended: (why) => { heard.ended.push(why); over(); },
  };
  const stop = await backend.startCapture(capture);
  if (more.stopAfterMs === undefined) await end; else await new Promise((r) => setTimeout(r, more.stopAfterMs));
  await stop();
  return { heard, verdict, closed: () => closed };
}
const start = (c: string, tag: string, who?: string, opus = true) => ({ c, start: tag, opus, ...(who ? { who } : {}) });
const seconds = (h: Heard, channel: number) => h.audio.filter((a) => a.channel === channel).reduce((n, a) => n + a.pcm.length, 0) / 16_000;
const loudest = (h: Heard) => Math.max(...h.audio.flatMap((a) => [...a.pcm].map(Math.abs)));

{
  const s = new Script().add(0, { who: 'aa11', name: 'Ada Example' }).add(0, { c: 'one', open: true })
    .add(1000, start('one', 'aa11-a0', 'aa11')).speak('one', 'aa11-a0', 0, 1000, 5)
    .add(2000, start('one', 'bb22-a0', 'bb22')).speak('one', 'bb22-a0', 0, 2000, 900, 25, tone.stereo).add(3000, 'end');
  const { heard, closed } = await listen(s);
  check('everybody is told of before they are heard', heard.toldLate === 0, heard.toldLate);
  check('each participant has a channel of their own', new Set(heard.audio.map((a) => a.channel)).size === 2);
  check('mono and stereo packets become 16 kHz mono', seconds(heard, 0) === 0.5 && seconds(heard, 1) === 0.5, [seconds(heard, 0), seconds(heard, 1)]);
  check('the sound is there', loudest(heard) > 0.05, loudest(heard));
  check('a name the server gave is joined to the sound', heard.people.some((p) => p.channel === 0 && p.key === 'aa11' && p.name === 'Ada Example'), heard.people);
  check('a person without one stays unnamed', heard.people.some((p) => p.key === 'bb22') && heard.people.every((p) => p.key !== 'bb22' || p.name === undefined), heard.people);
  check('a packet lies where it was spoken', heard.audio[0]?.ts === T0 + 1000 && heard.audio[25]?.ts === T0 + 2000, [heard.audio[0]?.ts, heard.audio[25]?.ts]);
  check('the bridge ends the meeting', heard.ended.join() === 'meeting_ended');
  check('the connection is closed once', closed() === 1);
  check('nothing was lost, so nothing is told as lost', heard.gaps.length === 0 && heard.faults.length === 0, [heard.gaps, heard.faults]);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1)
    .add(600, { who: 'aa11', name: 'Ada' }).add(700, { who: 'aa11', name: '' }).add(800, 'end');
  const { heard } = await listen(s);
  check('a name can come late, and go', heard.people.map((p) => p.name ?? '-').join() === '-,Ada,-', heard.people);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1, 10)
    .add(210, { c: 'one', tag: 'x', n: 5, ts: 4 * 960, opus: tone.mono[0] }).speak('one', 'x', 0, 5000, 11, 10)
    .speak('one', 'x', 0, 8000, 121, 10).add(9000, 'end');
  const { heard } = await listen(s);
  check('a late packet is not heard twice', heard.audio.length === 30, heard.audio.length);
  check('a pause is no loss; packets the bridge never got are', heard.gaps.length === 1 && heard.gaps[0].reason === 'platform_dropped'
    && heard.gaps[0].fromMs === T0 + 5200 && heard.gaps[0].toMs === T0 + 8000, heard.gaps);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).add(0, start('one', 'y', 'bb22'))
    .speak('one', 'y', 0, 0, 1, 5).speak('one', 'x', 0, 5000, 1, 10)
    .add(9000, { c: 'two', open: true }).speak('one', 'x', 0, 9000, 11, 3)
    .add(9100, start('two', 'x', 'aa11')).speak('two', 'x', 9000, 100, 500, 10).add(9500, 'end');
  const { heard } = await listen(s);
  check('after a broken connection the same person keeps their channel', new Set(heard.audio.filter((a) => a.ts > T0 + 4000).map((a) => a.channel)).size === 1);
  check('what the old connection still delivers is not heard', heard.audio.length === 25, heard.audio.length);
  check('only who was speaking is told as cut off', heard.gaps.length === 1 && heard.gaps[0].reason === 'connection_lost'
    && heard.gaps[0].channel === 0 && heard.gaps[0].toMs === T0 + 9000, heard.gaps);
  check('the new clock is placed anew', heard.audio.at(-10)?.ts === T0 + 9100, heard.audio.at(-10)?.ts);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1, 2)
    .add(1000, { c: 'one', tag: 'x', n: 3, ts: 48 * 9_000_000, opus: tone.mono[0] }).add(1100, 'end');
  const { heard } = await listen(s);
  check('a clock that jumps ahead does not put sound in the future', heard.audio.at(-1)?.ts === T0 + 1000, heard.audio.at(-1)?.ts);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11', false)).speak('one', 'x', 0, 0, 1, 3)
    .add(100, start('one', 'y', 'bb22')).add(120, { c: 'one', tag: 'y', n: 1, ts: 0, opus: Buffer.from([255, 255, 255]).toString('base64') })
    .add(130, { c: 'one', tag: 7 }).add(140, 'end');
  s.entries.splice(-1, 0, { id: `${T0 + 135}-99`, frame: new Uint8Array([1, 2, 3]) });
  const { heard } = await listen(s);
  check('sound that is not Opus is a plain failure, not noise', heard.faults.join() === 'sound_is_not_opus' && heard.audio.length === 0, [heard.faults, heard.audio.length]);
  check('a broken entry does not end the meeting', heard.ended.join() === 'meeting_ended');
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1, 5).add(200, 'end')
    .add(900, { c: 'two', open: true }).add(900, start('two', 'x', 'aa11')).speak('two', 'x', 900, 0, 1, 5).add(1000, 'end');
  const { heard } = await listen(s);
  check('a conference that moves to another bridge goes on', heard.audio.length === 10 && heard.ended.length === 1, [heard.audio.length, heard.ended]);
}
{
  const s = new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1, 5)
    .add(900, { c: 'two', open: true }).add(900, start('two', 'x', 'aa11')).speak('two', 'x', 900, 0, 1, 5)
    .add(1010, { c: 'one', over: true });
  const slow: AudioStreamReader = { read: async (after, block) => {              // the rest comes after the handover time
    const rest = await s.read(after, block);
    if (!rest.length && s.entries.length < 20) { await new Promise((r) => setTimeout(r, 60)); s.speak('two', 'x', 900, 200, 6, 25).add(1700, 'end'); }
    return rest;
  } };
  const { heard } = await listen(slow);
  check('an older bridge that says it is over does not end what the newest one sends', heard.audio.length === 35 && heard.ended.length === 1, [heard.audio.length, heard.ended]);
}
{
  const quiet = await listen(new Script().add(0, { c: 'one', open: true }), { quietMs: 60 });
  check('a bridge that is gone ends the meeting', quiet.heard.ended.join() === 'meeting_ended');
  const never = await listen(new Script().add(0, { who: 'aa11', name: 'Ada' }), { waitMs: 40 });
  check('a bridge that never connects is a plain failure',
    JSON.stringify(never.verdict) === JSON.stringify({ outcome: 'timeout', reason: 'jitsi_bridge: the_bridge_did_not_connect' }), never.verdict);
  check('and leaves nothing open', never.closed() === 1);
  const stopped = await listen(new Script().add(0, { c: 'one', open: true }).add(0, start('one', 'x', 'aa11')).speak('one', 'x', 0, 0, 1), { stopAfterMs: 0 });
  check('a stop still hears what was sent before it', stopped.heard.audio.length === 25 && stopped.heard.ended.length === 0, stopped.heard.audio.length);
}
{
  let reads = 0;
  const inner = new Script().add(0, { c: 'one', open: true }).add(10, 'end');
  const flaky: AudioStreamReader = { read: async (after, block) => {
    if (reads++ === 0) throw new Error('unreachable');
    return inner.read(after, block);
  } };
  const { heard } = await listen(flaky, { waitMs: 5000 });
  check('a stream that cannot be read for a moment is read again', heard.ended.join() === 'meeting_ended');
}
{
  const few = createOpusDecoders(2);
  const packet = new Uint8Array(Buffer.from(tone.mono[0], 'base64'));
  for (const tag of ['a', 'b', 'c', 'a']) check(`past the limit a stream still gets a decoder (${tag})`, (await few.decode(tag, packet))?.length === 320);
  few.free();
}
for (const grant of [undefined, {}, { stream: 7 }]) {
  const verdict = await sourceBackend({ platform: 'jitsi', meetingUrl: null, botName: 'Vexa', redisUrl: 'redis://test' },
    { kind: 'jitsi_bridge', grant }).join.join(() => { /* */ });
  check('a launch without its stream fails and opens nothing', JSON.stringify(verdict) === JSON.stringify({ outcome: 'error', reason: 'jitsi_bridge: grant_missing' }), verdict);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\njitsi-bridge: all passed');
