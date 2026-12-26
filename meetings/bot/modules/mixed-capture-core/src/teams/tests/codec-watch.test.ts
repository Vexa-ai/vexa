/**
 * The bot can say which inbound codec arrived and whether the browser decodes it, once per change.
 *
 * No browser, no meeting: `getStats()` and the timers are stubs.
 */
import {
  readInboundAudioCodecs, inboundAudioVerdict, startInboundCodecWatch, type InboundAudioCodec,
} from '../codec-watch.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

// ── 1) Reading the inbound codec from getStats() ─────────────────────────────────────────────────
const statsPc = (entries: any[]) => ({
  getReceivers: () => [],
  getStats: async () => new Map(entries.map((e) => [e.id, e])),
});
{
  const opus = statsPc([
    { id: 'IT01A', type: 'inbound-rtp', kind: 'audio', codecId: 'CIT01_111', packetsReceived: 1200, totalSamplesReceived: 960000 },
    { id: 'CIT01_111', type: 'codec', mimeType: 'audio/opus', payloadType: 111, clockRate: 48000 },
    { id: 'IT01V', type: 'inbound-rtp', kind: 'video', codecId: 'CIT01_96', packetsReceived: 50 },
  ]);
  const satin = statsPc([
    { id: 'IT02A', type: 'inbound-rtp', kind: 'audio', codecId: 'CIT02_109', packetsReceived: 800, totalSamplesReceived: 0 },
    { id: 'CIT02_109', type: 'codec', mimeType: 'audio/L16', payloadType: 109, clockRate: 16000 },
  ]);
  const closed = { getStats: async () => { throw new Error('closed'); } };
  const codecs = await readInboundAudioCodecs([opus, satin, closed as any, {} as any]);
  check('inbound audio streams are read with their codec (video ignored, closed pc skipped)',
    codecs.length === 2 && codecs[0].mimeType === 'audio/opus' && codecs[0].payloadType === 111
    && codecs[0].totalSamplesReceived === 960000 && codecs[1].mimeType === 'audio/L16', JSON.stringify(codecs));

  const v = (c: InboundAudioCodec[]) => inboundAudioVerdict(c);
  check('verdict: opus with samples is decoding', v([codecs[0]]) === 'decoding');
  check('verdict: L16 with packets and 0 samples is the proprietary-codec deaf join', v([codecs[1]]) === 'proprietary-codec');
  check('verdict: any stream decoding wins', v(codecs) === 'decoding');
  check('verdict: opus with packets and 0 samples is no-samples',
    v([{ mimeType: 'audio/opus', packetsReceived: 10, totalSamplesReceived: 0 }]) === 'no-samples');
  check('verdict: nothing with packets yet is no-inbound-audio',
    v([]) === 'no-inbound-audio' && v([{ mimeType: 'audio/L16', packetsReceived: 0 }]) === 'no-inbound-audio');
}

// ── 2) The watch: logs once per change, warns on the deaf codec ──────────────────────────────────
{
  const timers: { fn: () => void; ms: number }[] = [];
  const logs: string[] = [];
  const obs: any[] = [];
  let reading: InboundAudioCodec[] = [{ mimeType: 'audio/L16', payloadType: 109, packetsReceived: 400, totalSamplesReceived: 0 }];
  const watch = startInboundCodecWatch({
    log: (m) => logs.push(m),
    onObservation: (o) => obs.push(o),
    read: async () => reading,
    guard: () => ({ configsSeen: 0, configsRewritten: 0, disabled: [] }),
    setTimer: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    clearTimer: () => {},
  });
  check('the watch arms its first readings at 20 s and 60 s', timers.slice(0, 2).map((t) => t.ms).join(',') === '20000,60000');
  await watch.probe();
  check('a deaf L16 reading is logged with a warning and an observation',
    logs.some((l) => l.includes('audio/L16 pt=109') && l.includes('proprietary-codec'))
    && logs.some((l) => l.includes('WARNING')) && obs.length === 1 && obs[0].verdict === 'proprietary-codec', logs.join(' | '));
  check('no config through the guard is said out loud', logs.some((l) => l.includes('no calling config passed the guard')));
  const n = logs.length;
  await watch.probe();
  check('an unchanged reading logs nothing', logs.length === n && obs.length === 1);
  reading = [{ mimeType: 'audio/opus', payloadType: 111, packetsReceived: 900, totalSamplesReceived: 700000 }];
  await watch.probe();
  check('a change to opus is logged as decoding', logs.some((l) => l.includes('audio/opus pt=111') && l.includes('decoding')) && obs.length === 2);
  watch.stop();
}

console.log(failed ? `\n❌ ${failed} check(s) failed` : '\n✅ codec-watch: all checks passed');
if (failed) process.exit(1);
