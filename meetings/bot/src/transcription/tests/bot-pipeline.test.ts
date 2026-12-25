/**
 * L3 — pipeline adapter (capture → lane → stt → transcript.v1). OFFLINE, NO browser/whisper/redis.
 *
 * Drives the REAL @vexa/gmeet-pipeline lane through the bot's `createBotPipeline` with a MOCK
 * transcribe (transcription.v1) and a capturing bot-port TranscriptSink, and asserts:
 *   • feeding synthetic per-channel PCM frames drives the stt port (lane→transcribe wired);
 *   • the lane's segment/draft output is RECONCILED onto the bot's TranscriptSink.publish;
 *   • each published segment is a transcript.v1-VALID TranscriptSegment (ajv against the published
 *     transcript.schema.json — same pattern as transcript-redis.test.ts) and correctly attributed;
 *   • two overlapping channels transcribe independently with no cross-channel mislabel;
 *   • stop() disposes the lane (flush every turn → finalize).
 * Run: npx tsx src/transcription/tests/bot-pipeline.test.ts
 */
import '../../../scripts/test-clock.mjs';
import Ajv2020, { type ValidateFunction } from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBotPipeline, perChannelLaneConfig, perChannelOnsetGapMs, PER_TRACK_ONSET_GAP_MS } from '../bot-pipeline.js';
import { createTranscribe } from '../stt.js';
import type { Invocation, TranscriptSegment } from '../../config/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import type { TranscriptionResult } from '@vexa/transcribe-whisper';
import type { ChunkedTranscriberCallbacks, TeamsCsrcGmeetPipelineOptions } from '@vexa/mixed-pipeline';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ── transcript.v1 validator (ajv against the PUBLISHED schema, loaded by path; P8) ──
const HERE = dirname(fileURLToPath(import.meta.url));
const TX_SCHEMA = join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'transcript.v1', 'transcript.schema.json');
const txSchema = JSON.parse(readFileSync(TX_SCHEMA, 'utf8'));
const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats(ajv);
ajv.addSchema(txSchema);
const validateSeg: ValidateFunction = ajv.compile({ $ref: `${txSchema.$id}#/$defs/TranscriptSegment` });

/** A capturing bot-port TranscriptSink — records every published segment (confirmed + drafts) and
 *  every retracted id (the pending-tail withdrawal path). */
function captureSink(): TranscriptSink & { readonly published: TranscriptSegment[]; readonly retracted: string[] } {
  const published: TranscriptSegment[] = [];
  const retracted: string[] = [];
  return { published, retracted, async publish(seg) { published.push(seg); }, async retract(ids) { retracted.push(...ids); } };
}

const baseInv = (over: Partial<Invocation> = {}): Invocation => ({
  platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'Vexa',
  redisUrl: 'redis://localhost:6379', transcribeEnabled: true, ...over,
});

const SR = 16000;
const FRAME_MS = 200;
const FRAME = new Float32Array((SR * FRAME_MS) / 1000).fill(0.05);
// Fast lane config — confirm in ~hundreds of ms instead of the 2s production default.
const FAST = { minAudioDuration: 0.15, submitInterval: 0.1, confirmThreshold: 2, maxBufferDuration: 5, idleTimeoutSec: 2, sampleRate: SR };

async function main(): Promise<void> {
  // Shifted STT onset: a completed segment has a different ID from its live draft.
  {
    let calls = 0;
    const transcribe = async (): Promise<TranscriptionResult> => {
      calls++;
      const text = calls === 1 ? 'one two three four' : 'one two three four five';
      return { text, language: 'en', duration: 2.5, segments: [
        { start: 0.1, end: 0.2, text: 'one two' },
        { start: 0.2, end: 2.5, text: calls === 1 ? 'three four' : 'three four five' },
      ] };
    };
    const sink = captureSink();
    // The lane's own draft/confirm ids are pinned here; reconfirmation (on by default) is pinned below.
    const pipe = createBotPipeline(baseInv(), sink, { transcribe, config: FAST, reconfirmSec: 0 });
    await pipe.start();
    for (let i = 0; i < 12; i++) {
      pipe.feedAudio(0, 'Alice', FRAME, 1000 + i * FRAME_MS);
      await sleep(110);
    }
    await pipe.stop();
    const firstDraft = sink.published.find(s => s.completed === false && s.text.trim());
    check('shifted onset fixture produced a draft', !!firstDraft);
    check('shifted onset withdraws the old draft ID', !!firstDraft && sink.retracted.includes(firstDraft.segment_id), JSON.stringify(sink.retracted));
    check('shifted onset preserves confirmed speech', sink.published.some(s => s.completed && s.text === 'one two'));
    check('empty draft clears are withdrawals, not empty transcription publications', !sink.published.some(s => s.completed === false && !s.text.trim()));
  }

  // ── 1) single glow-bound speaker: capture(ch0='Alice') → lane → stt → bot TranscriptSink ──
  {
    let calls = 0;
    const transcribe = async (): Promise<TranscriptionResult> => {
      calls++;
      return { text: 'hello world', language: 'en', duration: 0.2, segments: [{ start: 0, end: 0.2, text: 'hello world' }] };
    };
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv(), sink, { transcribe, config: FAST });
    await pipe.start();

    let ts = 1000;
    for (let i = 0; i < 12; i++) { pipe.feedAudio(0, 'Alice', FRAME, ts); ts += FRAME_MS; await sleep(110); }
    await sleep(300);
    await pipe.stop();   // dispose → flush every turn → finalize

    const seg = sink.published.find((s) => s.speaker === 'Alice' && s.completed);
    check('stt port was driven (lane→transcribe wired)', calls >= 2, `calls=${calls}`);
    check('a segment reached the bot TranscriptSink.publish for Alice', !!seg, JSON.stringify(sink.published));
    check('segment.text == transcribed text', seg?.text === 'hello world', seg?.text);
    check('segment.source == glow-bound (named at capture)', seg?.source === 'glow-bound', seg?.source);
    check('segment.speaker_key is the channel turn key', !!seg && /^ch-0:/.test(seg.speaker_key ?? ''), seg?.speaker_key);
    check('segment timing is seconds (0 ≤ start < end, finite)',
      !!seg && seg.start >= 0 && seg.end > seg.start && isFinite(seg.end), `${seg?.start}..${seg?.end}`);
    check('every published segment is transcript.v1-valid (ajv vs SSOT)',
      sink.published.length > 0 && sink.published.every((s) => !!validateSeg(s)), ajv.errorsText(validateSeg.errors));
    // REGRESSION: the producer stamps a CANONICAL absolute_start_time (the wall clock) so no consumer
    // re-derives it from `start` (a relative-offset assumption put timestamps ~56 years out — the 2082
    // bug). It must be present AND equal the epoch `start`, not a meeting-start + start sum.
    check('segment carries absolute_start_time == epoch(start) (no downstream re-derivation needed)',
      !!seg?.absolute_start_time &&
        Math.abs(new Date(seg.absolute_start_time).getTime() / 1000 - (seg.start ?? 0)) < 1,
      `${seg?.absolute_start_time} vs start=${seg?.start}`);
  }

  // ── 2) two channels, overlapping turns: each transcribes independently, names stay bound ──
  {
    const transcribe = async (pcm: Float32Array): Promise<TranscriptionResult> => {
      const text = pcm[0] > 0.07 ? 'second speaker line' : 'first speaker line';
      return { text, language: 'en', duration: 0.2, segments: [{ start: 0, end: 0.2, text }] };
    };
    const A = new Float32Array((SR * FRAME_MS) / 1000).fill(0.05);
    const B = new Float32Array((SR * FRAME_MS) / 1000).fill(0.09);
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv(), sink, { transcribe, config: FAST });
    await pipe.start();

    let ts = 1000;
    for (let i = 0; i < 12; i++) { pipe.feedAudio(0, 'Alice', A, ts); pipe.feedAudio(1, 'Bob', B, ts); ts += FRAME_MS; await sleep(110); }
    await sleep(300);
    await pipe.stop();

    const alice = sink.published.find((s) => s.speaker === 'Alice' && s.completed);
    const bob = sink.published.find((s) => s.speaker === 'Bob' && s.completed);
    check('overlap: Alice segment present + correctly attributed', alice?.text === 'first speaker line', JSON.stringify(sink.published));
    check('overlap: Bob segment present + correctly attributed', bob?.text === 'second speaker line', JSON.stringify(sink.published));
    check('overlap: no cross-channel mislabel (ch0→Alice, ch1→Bob)',
      alice?.text !== 'second speaker line' && bob?.text !== 'first speaker line');
    check('overlap: all segments transcript.v1-valid', sink.published.every((s) => !!validateSeg(s)), ajv.errorsText(validateSeg.errors));
  }

  // ── 3) transcribeEnabled=false ⇒ no-op transcribe (recording-only meeting), no throw ──
  {
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv({ transcribeEnabled: false }), sink, { config: FAST });
    await pipe.start();
    let ts = 1000;
    for (let i = 0; i < 6; i++) { pipe.feedAudio(0, 'Alice', FRAME, ts); ts += FRAME_MS; await sleep(60); }
    await pipe.stop();
    check('transcribe disabled: pipeline runs without throwing, emits no text', sink.published.every((s) => s.text === ''), JSON.stringify(sink.published));
  }

  // ── 4) createTranscribe threads invocation.transcriptionModel → the STT wire (#522) ──
  // The one hop the bot owns: invocation.v1 → TranscriptionClient config. Observed at the wire
  // (stubbed fetch, real client), so the whole bot-side thread is closed, not just the client.
  {
    const realFetch = globalThis.fetch;
    const modelParts: Array<string | null> = [];
    (globalThis as any).fetch = async (_url: unknown, init: { body: Buffer }) => {
      const m = Buffer.from(init.body).toString('latin1').match(/name="model"\r\n\r\n([^\r]*)\r\n/);
      modelParts.push(m ? m[1] : null);
      return new Response(JSON.stringify({ text: '', language: 'en', duration: 0.1, segments: [] }), { status: 200 });
    };
    const pcm = new Float32Array(1600).fill(0.05);
    await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test', transcriptionModel: 'whisper-large-v3-turbo' }))(pcm);
    await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' }))(pcm);
    (globalThis as any).fetch = realFetch;
    check('invocation.transcriptionModel rides the model form part', modelParts[0] === 'whisper-large-v3-turbo', JSON.stringify(modelParts[0]));
    check('no transcriptionModel → default whisper-1 (wire unchanged)', modelParts[1] === 'whisper-1', JSON.stringify(modelParts[1]));
  }

  // ── 4a) BOT_STT_TIMEOUT_SEC reaches the client: a slow answer within it is waited for, past it aborted ──
  {
    const realFetch = globalThis.fetch;
    let calls = 0;
    (globalThis as any).fetch = async (_url: unknown, init: { signal: AbortSignal }) => {
      calls++;
      return await new Promise<Response>((resolve, reject) => {
        const t = setTimeout(() => resolve(new Response(JSON.stringify({ text: 'late', language: 'en', duration: 0.1, segments: [] }), { status: 200 })), 50);
        init.signal.addEventListener('abort', () => { clearTimeout(t); reject(Object.assign(new Error('This operation was aborted'), { name: 'AbortError' })); });
      });
    };
    const pcm = new Float32Array(1600).fill(0.05);
    const waited = await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' }), undefined, undefined, { BOT_STT_TIMEOUT_SEC: '20' })(pcm);
    (globalThis as any).fetch = realFetch;
    check('BOT_STT_TIMEOUT_SEC: a slow STT answer within the timeout is waited for (one call)', waited.text === 'late' && calls === 1, `calls=${calls} text=${waited.text}`);
  }

  // ── 4a) BOT_STT_CONFIDENCE_FILTER=strict reaches the client: a window Whisper decoded below -1.0 ──
  // average log-probability is dropped; unset keeps it (the always-on rule drops only below -1.3).
  {
    const realFetch = globalThis.fetch;
    (globalThis as any).fetch = async () => new Response(JSON.stringify({ text: 'you', language: 'en', duration: 0.1,
      segments: [{ start: 0, end: 0.1, text: 'you', avg_logprob: -1.2, no_speech_prob: 0, compression_ratio: 0.3 }] }), { status: 200 });
    const pcm = new Float32Array(10 * 16000).fill(0.05);   // strict applies to windows ≥ 8 s
    const off = await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' }), undefined, undefined, {})(pcm);
    const strict = await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' }), undefined, undefined, { BOT_STT_CONFIDENCE_FILTER: 'strict' })(pcm);
    (globalThis as any).fetch = realFetch;
    check('BOT_STT_CONFIDENCE_FILTER unset: a -1.2 log-probability segment is kept', off.text === 'you', JSON.stringify(off));
    check('BOT_STT_CONFIDENCE_FILTER=strict: the same segment is dropped', strict.text === '' && strict.segments.length === 0, JSON.stringify(strict));
  }

  // ── 4a) BOT_STT_HOTWORDS / BOT_STT_PROMPT reach the deployment's own backend, and nothing is sent
  // when they are unset ──
  {
    const realFetch = globalThis.fetch;
    const pcm = new Float32Array(16000).fill(0.05);
    const words = { BOT_STT_HOTWORDS: 'Robin, review queue', BOT_STT_PROMPT: 'A meeting about the project.' };
    const sent = async (env: NodeJS.ProcessEnv): Promise<string> => {
      let body = '';
      (globalThis as any).fetch = async (_url: unknown, init: { body: Buffer }) => {
        body = Buffer.from(init.body).toString('latin1');
        return new Response(JSON.stringify({ text: 'ok', language: 'en', duration: 1, segments: [] }), { status: 200 });
      };
      await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' }), undefined, undefined, env)(pcm);
      (globalThis as any).fetch = realFetch;
      return body;
    };
    const set = await sent(words);
    check('BOT_STT_HOTWORDS / BOT_STT_PROMPT set: both ride the request',
      /name="hotwords"\r\n\r\nRobin, review queue\r\n/.test(set) && /name="prompt"\r\n\r\nA meeting about the project\.\r\n/.test(set));
    check('unset: neither part is sent', !/name="(hotwords|prompt)"/.test(await sent({})));
  }

  // ── 4a) text over a quiet voice is kept on Google Meet, for a request marked as one only, and dropped, as before, everywhere else ──
  {
    const realFetch = globalThis.fetch;
    (globalThis as any).fetch = async () => new Response(JSON.stringify({ text: 'hello', language: 'en', duration: 2,
      segments: [{ start: 0, end: 2, text: 'hello', avg_logprob: -0.2, no_speech_prob: 0, compression_ratio: 1 }] }), { status: 200 });
    let phase = 0;
    const pcm = new Float32Array(2 * 16000).map((_, i) => {
      phase += (2 * Math.PI * 140 * (1 + 0.2 * Math.sin(i / 2500))) / 16000;
      const tones = Math.sin(phase) + 0.8 * Math.sin(2 * phase) + 0.6 * Math.sin(3 * phase);
      return 0.006 * Math.max(0, Math.sin((2 * Math.PI * 4 * i) / 16000)) * tones;
    });
    const kept: string[] = [], keptUnmarked: string[] = [];
    for (const platform of ['google_meet', 'zoom', 'teams', 'jitsi']) {
      const transcribe = createTranscribe(baseInv({ platform, transcriptionServiceUrl: 'http://stt.test' } as any));
      if ((await transcribe(pcm, undefined, { quietVoiceOnly: true })).text) kept.push(platform);
      if ((await transcribe(pcm)).text) keptUnmarked.push(platform);
    }
    (globalThis as any).fetch = realFetch;
    check('text over a quiet voice is kept on google_meet only, for a quiet-voice request', kept.join() === 'google_meet', kept.join());
    check('a request not marked as a quiet voice drops it everywhere, as before', keptUnmarked.length === 0, keptUnmarked.join());
  }

  // ── 4a) the real transcribe carries the client's shared STT gate, so the lane can see back-off ──
  {
    const t = createTranscribe(baseInv({ transcriptionServiceUrl: 'http://stt.test' })) as { sttPressure?: { backingOff(): boolean } };
    check('createTranscribe exposes the client\'s back-pressure to the lane (sttPressure)',
      typeof t.sttPressure?.backingOff === 'function' && t.sttPressure.backingOff() === false);
  }

  // ── 4b) a CUSTOMER-owned endpoint is held to the outbound URL guard; the deployment's own is not ──
  // The invocation states the owner; an internal address on a customer endpoint is never dialled
  // (global fetch is not called either: the guarded path refuses before any socket).
  {
    const realFetch = globalThis.fetch;
    let fetched = 0;
    (globalThis as any).fetch = async () => {
      fetched++;
      return new Response(JSON.stringify({ text: 'ok', language: 'en', duration: 0.1, segments: [] }), { status: 200 });
    };
    const pcm = new Float32Array(1600).fill(0.05);
    let refused = '';
    try {
      await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://169.254.169.254', transcriptionServiceOwner: 'customer' }))(pcm);
    } catch (e) { refused = String((e as Error).message); }
    const own = await createTranscribe(baseInv({ transcriptionServiceUrl: 'http://transcription:8083' }))(pcm);
    (globalThis as any).fetch = realFetch;
    check('customer endpoint on an internal address is refused', /internal or private/.test(refused) && fetched === 1, `refused=${refused} fetched=${fetched}`);
    check("the deployment's own endpoint is called as before", own.text === 'ok', JSON.stringify(own));
  }

  // ── 5) LEGACY MIXED LANE (Zoom/Jitsi) speaker-label boundary (#890): a turn the lane has NOT
  //     yet attributed publishes under its provisional cluster id (speaker 'seg_N'). At the bot
  //     boundary that must become the stable 'Speaker' label — NEVER the seg_N string as a display
  //     name — so per-speaker consumers group unattributed turns as ONE speaker, not hundreds.
  //     segment_id/speaker_key keep the unique turn key (the repaint anchor for late attribution);
  //     a REAL name passes through untouched (the predicate only rewrites /^seg_\d+$/). The internal
  //     mixed-pipeline still uses seg_N as its key (claim.smoke.test.ts) — this rewrite is ABOVE it. ──
  {
    const sink = captureSink();
    let cb: ChunkedTranscriberCallbacks | null = null;
    const factory = async (c: ChunkedTranscriberCallbacks) => {
      cb = c;
      return { feedAudio() { /* stub */ }, recordHint() { /* stub */ }, async dispose() { /* stub */ } };
    };
    const pipe = createBotPipeline(baseInv({ platform: 'jitsi' }), sink, { createMixedTranscriber: factory });
    await pipe.start();   // triggers the transcriber factory → captures the mixed lane's publish callback
    check('mixed lane: transcriber factory wired (publish callback captured)', !!cb, 'factory not called');

    // The mixed lane confirms an UNATTRIBUTED turn: speaker is the provisional cluster id seg_54,
    // the confirmed segment id is the unique turn key turn:54:0.
    cb!.publish('seg_54', [{ text: 'hello there', startMs: 1000, endMs: 2000, language: 'en', segmentId: 'turn:54:0' }], []);
    // …and later, a REAL name confirm — must survive verbatim.
    cb!.publish('Alice', [{ text: 'hi', startMs: 2000, endMs: 3000, language: 'en', segmentId: 'turn:55:0' }], []);
    await sleep(20);   // sink.publish() is async fire-and-forget out of the mixed lane's publish

    const junk = sink.published.find((s) => s.segment_id === 'turn:54:0');
    const real = sink.published.find((s) => s.segment_id === 'turn:55:0');
    // A row we could not attribute publishes an EMPTY speaker.
    // "Speaker" advertised a failed claim to the customer in their own transcript; a blank reads as
    // continuation. The refusal is not hidden — speaker_key below still carries the track identity,
    // and the observations sidecar carries why — it just stops being addressed to the reader.
    check('unattributed turn: speaker is EMPTY, never the seg_N id and never a "Speaker" placeholder',
      junk?.speaker === '', JSON.stringify(junk));
    check('unattributed turn: segment_id keeps the unique turn key (late-attribution repaint anchor)',
      junk?.segment_id === 'turn:54:0', junk?.segment_id);
    check('unattributed turn: speaker_key keeps the unique turn key — the identity survives the blank',
      junk?.speaker_key === 'turn:54:0', junk?.speaker_key);
    // The letter tracks are the other spelling of "a distinct person we could not name", and the
    // rule covers every unknown speaker — they blank too.
    cb!.publish('Speaker B', [{ text: 'and this', startMs: 3000, endMs: 4000, language: 'en', segmentId: 'turn:56:0' }], []);
    await sleep(20);
    const letter = sink.published.find((s) => s.segment_id === 'turn:56:0');
    check('a letter track ("Speaker B") also publishes an empty speaker',
      letter?.speaker === '', JSON.stringify(letter));
    check('…and keeps its own identity in speaker_key', letter?.speaker_key === 'turn:56:0', letter?.speaker_key);
    check('no seg_N string ever leaks as a display speaker across the mixed lane',
      sink.published.every((s) => !/^seg_\d+$/.test(s.speaker ?? '')), JSON.stringify(sink.published.map((s) => s.speaker)));
    check('a REAL speaker name passes through the boundary untouched',
      real?.speaker === 'Alice', JSON.stringify(real));
    check('mixed-lane segments are transcript.v1-valid (ajv vs SSOT)',
      sink.published.length > 0 && sink.published.every((s) => !!validateSeg(s)), ajv.errorsText(validateSeg.errors));
    // REGRESSION (Teams/Zoom live render): the mixed lane must stamp absolute_start_time at the
    // producer, exactly as the gmeet lane does (check above). A null here makes the dashboard's live
    // renderer SKIP every pending draft (it keys on absolute time), so Teams transcripts only appeared
    // after a reload (the REST read re-derives it). The gmeet-only stamp fix once missed this mapper.
    check('mixed-lane segments carry absolute_start_time == epoch(start) (producer-stamped live-render key)',
      sink.published.length > 0 && sink.published.every((s) =>
        !!s.absolute_start_time &&
        Math.abs(new Date(s.absolute_start_time).getTime() / 1000 - (s.start ?? 0)) < 1),
      JSON.stringify(sink.published.map((s) => ({ id: s.segment_id, abs: s.absolute_start_time, start: s.start }))));
  }

  // ── 6) TEAMS CSRC/GMEET ADAPTER: production selects the virtual-channel lane, forwards every
  //     identity input the capture bridge already collects, preserves one stable speaker key per
  //     CSRC, and retracts a cleared draft. This is the composition seam module-only tests cannot
  //     see: it proves the live path selects the virtual-channel lane, not a diarizer. ──
  {
    const sink = captureSink();
    let options: TeamsCsrcGmeetPipelineOptions | null = null;
    const calls: string[] = [];
    let disposed = false;
    const factory = (received: TeamsCsrcGmeetPipelineOptions) => {
      options = received;
      return {
        feedMixedAudio: (_pcm: Float32Array, tsMs: number) => calls.push(`audio:${tsMs}`),
        recordTransportEvent: (event: { csrc: number; active: boolean; tMs: number }) => calls.push(`csrc:${event.csrc}:${event.active}`),
        recordHint: (name: string) => calls.push(`hint:${name}`),
        recordCaption: (name: string) => calls.push(`caption:${name}`),
        recordRosterName: (name: string) => calls.push(`roster:${name}`),
        recordRosterCoverage: (named: number, participants: number) => calls.push(`coverage:${named}/${participants}`),
        async dispose() { disposed = true; },
      };
    };
    let legacyMixedFactoryCalled = false;
    const pipe = createBotPipeline(baseInv({ platform: 'teams' }), sink, {
      createTeamsTranscriber: factory,
      // what withLatencyProfile gives every platform: the Meet/Zoom lane's, never the Teams one's
      config: { minAudioDuration: 0.75, submitInterval: 1, confirmThreshold: 1, idleTimeoutSec: 1 },
      createMixedTranscriber: async () => {
        legacyMixedFactoryCalled = true;
        throw new Error('Teams must not construct the legacy mixed lane');
      },
    });
    check('teams: the Meet/Zoom tuning does not reach its window, which keeps two matching answers',
      JSON.stringify(options!.buffer) === JSON.stringify({ minAudioDuration: 2, submitInterval: 2, confirmThreshold: 2, maxBufferDuration: 30, idleTimeoutSec: 15 }), JSON.stringify(options!.buffer));
    await pipe.start();
    pipe.feedMixedAudio(FRAME, 1_000);
    pipe.recordTransportEvent?.({ csrc: 201, active: true, tMs: 1_000 });
    pipe.recordHint('Alice', 1_050, false);
    pipe.recordCaptionName?.('Alice', 1_100);
    pipe.recordRosterName?.('Alice', 1_150);
    pipe.recordRosterCoverage?.(1, 2, 1_200);

    options!.onSegment({
      csrc: 201, speaker: 'Speaker A', sourceKey: 'csrc-201:1', segmentId: 'csrc-201:1:1000',
      text: 'forming', startMs: 1_000, endMs: 1_800, completed: false, language: 'en',
    });
    options!.onSegment({
      csrc: 201, speaker: 'Alice', sourceKey: 'csrc-201:1', segmentId: 'csrc-201:1:1000',
      text: 'confirmed words', startMs: 1_000, endMs: 2_000, completed: true, language: 'en',
    });
    options!.onSegment({
      csrc: 840, speaker: 'Speaker B', sourceKey: 'csrc-840:1', segmentId: 'csrc-840:1:2000',
      text: '', startMs: 2_000, endMs: 2_000, completed: false, language: 'en',
    });
    await sleep(20);

    check('Teams selects the CSRC/GMeet factory, never the legacy Pyannote-capable mixed factory',
      !!options && !legacyMixedFactoryCalled);
    check('Teams forwards mixed PCM plus CSRC, hint, caption, roster, and coverage evidence',
      ['audio:1000', 'csrc:201:true', 'hint:Alice', 'caption:Alice', 'roster:Alice', 'coverage:1/2']
        .every((entry) => calls.includes(entry)), JSON.stringify(calls));
    const named = sink.published.find((segment) => segment.text === 'confirmed words');
    check('Teams publishes the earned human name and a stable CSRC speaker key',
      named?.speaker === 'Alice' && named.speaker_key === 'csrc:201', JSON.stringify(named));
    check('Teams provisional Speaker A/B labels stay internal',
      sink.published.find((segment) => segment.text === 'forming')?.speaker === '', JSON.stringify(sink.published));
    check('Teams segment is transcript.v1-valid and producer-stamped for live rendering',
      !!named && !!validateSeg(named) && named.absolute_start_time === new Date(1_000).toISOString(),
      `${JSON.stringify(named)} ${ajv.errorsText(validateSeg.errors)}`);
    check('Teams cleared draft retracts its exact durable id',
      sink.retracted.includes('csrc-840:1:2000'), JSON.stringify(sink.retracted));

    const warned: string[] = [];
    const warn = console.warn;
    console.warn = (line: string) => { warned.push(line); };
    options!.onRejectedOwnership!({
      csrc: 201, speaker: 'Alice', sourceKey: 'csrc-201:1', segmentId: 'csrc-201:1:3000',
      text: 'three private words', startMs: 3_000, endMs: 9_000, completed: true, language: 'en',
    }, [], { reason: 'ends-after-source', overMs: 900 });
    console.warn = warn;
    check('a refused Teams row is one log line of counts, without its text or speaker',
      warned.length === 1
        && warned[0] === '[bot] teams transcript row refused: reason=ends-after-source over_ms=900 words=3 refused_rows=1',
      JSON.stringify(warned));
    await pipe.stop();
    check('Teams stop flushes/disposes the CSRC/GMeet lane', disposed);
  }

  // ── 7) LEGACY MIXED LANE pending RETRACTION (transcript de-dup): the mixed lane republishes its pending
  //     tail as a FULL-REPLACE block. The bot's egress is append-only + the terminal upserts by id, so a
  //     draft id that DROPS OUT of the block (confirmed under a new seq id, tail shrank, turn closed) must
  //     be RETRACTED or it lingers as a stale "unattached" duplicate (and an over-read past the turn
  //     boundary re-appears when the next turn transcribes the same audio). Assert the diff → retract. ──
  {
    const sink = captureSink();
    let cb: ChunkedTranscriberCallbacks | null = null;
    const factory = async (c: ChunkedTranscriberCallbacks) => {
      cb = c;
      return { feedAudio() { /* stub */ }, recordHint() { /* stub */ }, async dispose() { /* stub */ } };
    };
    // jitsi is the sole legacy-mixed lane (zoom moved to per-track, teams to CSRC); retraction is a
    // mixed-lane concern.
    const pipe = createBotPipeline(baseInv({ platform: 'jitsi' }), sink, { createMixedTranscriber: factory });
    await pipe.start();
    const seg = (id: string, s: number, e: number) => ({ text: 't', startMs: s, endMs: e, language: 'en', segmentId: id });

    // Open turn: two pending drafts published (nothing departed yet).
    cb!.publishPending('Speaker', [seg('turn:1:p0', 1000, 2000), seg('turn:1:p1', 2000, 3000)]);
    // A confirm lands: the leading draft confirms under a NEW seq id and the tail SHRINKS to one — the
    // dropped draft (turn:1:p1) must be retracted, the surviving draft (turn:1:p0) must NOT.
    cb!.publish('Speaker', [seg('turn:1:0', 1000, 2000)], [seg('turn:1:p0', 2000, 2500)]);
    // Turn closes: pending emptied → the last surviving draft is retracted; only confirmed seq ids remain.
    cb!.clearPending();
    await sleep(20);

    check('retraction: a draft that dropped out of the pending block was retracted (turn:1:p1)',
      sink.retracted.includes('turn:1:p1'), JSON.stringify(sink.retracted));
    check('retraction: the surviving-then-closed draft was retracted on close (turn:1:p0)',
      sink.retracted.includes('turn:1:p0'), JSON.stringify(sink.retracted));
    check('retraction: a CONFIRMED seq segment is NEVER retracted (durable content survives)',
      !sink.retracted.includes('turn:1:0'), JSON.stringify(sink.retracted));
    check('retraction: the confirmed segment WAS published (real content kept)',
      sink.published.some((s) => s.segment_id === 'turn:1:0' && s.completed), JSON.stringify(sink.published.map((s) => s.segment_id)));
  }

  // ── 8) ZOOM PER-TRACK on a starved page: per-track capture stamps each frame at callback time (#1774).
  //      With half the callbacks lost, consecutive 256 ms frames of ONE continuous turn arrive 512 ms apart
  //      (under the 1 s turn-onset gap). The lane must hold the whole turn — no transcription request
  //      before the turn closes — and hand every frame to STT at the close. Google Meet's lane config is
  //      passed through exactly as given.
  {
    const ZF = 4096, ZF_MS = (ZF / SR) * 1000;
    const zframe = new Float32Array(ZF).fill(0.05);
    const windows: number[] = [];
    const transcribe = async (pcm: Float32Array): Promise<TranscriptionResult> => {
      windows.push(pcm.length);
      return { text: 'starved but whole', language: 'en', duration: pcm.length / SR,
        segments: [{ start: 0, end: pcm.length / SR, text: 'starved but whole' }] };
    };
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv({ platform: 'zoom', meetingUrl: 'https://zoom.us/j/123456789' }), sink, { transcribe, reconfirmSec: 0 });
    await pipe.start();
    const N = 30, t0 = 1_800_000_000_000;
    // Fed synchronously: the 2 s submit timer cannot fire, so any request here comes from the input-gap guard.
    for (let k = 0; k < N; k++) pipe.feedAudio(4, 'Alice', zframe, t0 + k * 2 * ZF_MS);
    const midTurn = windows.length;
    await pipe.stop();
    check('zoom starved page: no transcription request inside one continuous turn (no input-gap detach)', midTurn === 0, `requests=${midTurn}`);
    check('zoom starved page: the turn close hands every frame to STT in one window',
      windows.length === 1 && windows[0] === N * ZF, JSON.stringify(windows));
    check('zoom starved page: the whole turn is published',
      sink.published.some((s) => s.completed && s.text === 'starved but whole'), JSON.stringify(sink.published.map((s) => s.text)));
    check('zoom per-track lane config carries callbackStampedFrames (with and without env tuning)',
      perChannelLaneConfig('zoom', FAST)?.callbackStampedFrames === true && perChannelLaneConfig('zoom', FAST)?.maxBufferDuration === FAST.maxBufferDuration
        && perChannelLaneConfig('zoom')?.callbackStampedFrames === true);
    const meet = perChannelLaneConfig('google_meet', FAST);
    check('google_meet lane config is the given one plus quietVoice, which a given false turns off',
      JSON.stringify(meet) === JSON.stringify({ quietVoice: true, ...FAST })
        && perChannelLaneConfig('google_meet', { quietVoice: false })?.quietVoice === false);
    check('no other platform listens for a quiet voice',
      ['zoom', 'teams', 'jitsi', 'vexa_call'].every((p) => perChannelLaneConfig(p)?.quietVoice === undefined)
        && perChannelLaneConfig('vexa_call', FAST) === FAST);
  }

  // ── 9) ZOOM PER-TRACK turn gap: a starved page loses capture callbacks for 1–2 s inside speech.
  //      1.5 s between two frame stamps inside one continuous turn must not close the turn: one final request at the
  //      close covers every frame. Google Meet keeps the lane's default 1 s gap.
  {
    const ZF = 4096, ZF_MS = (ZF / SR) * 1000;
    const zframe = new Float32Array(ZF).fill(0.05);
    const windows: number[] = [];
    const transcribe = async (pcm: Float32Array): Promise<TranscriptionResult> => {
      windows.push(pcm.length / ZF);
      return { text: 'one continuous turn', language: 'en', duration: pcm.length / SR,
        segments: [{ start: 0, end: pcm.length / SR, text: 'one continuous turn' }] };
    };
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv({ platform: 'zoom', meetingUrl: 'https://zoom.us/j/123456789' }), sink, { transcribe, reconfirmSec: 0 });
    await pipe.start();
    const t0 = 1_800_000_000_000;
    let t = t0;
    for (let k = 0; k < 6; k++) { pipe.feedAudio(4, 'Alice', zframe, t); t += 2 * ZF_MS; }
    t += 1000;                                                     // callbacks lost: 1.5 s between two frame stamps
    for (let k = 0; k < 6; k++) { pipe.feedAudio(4, 'Alice', zframe, t); t += 2 * ZF_MS; }
    await pipe.stop();
    check('zoom: 1.5 s between frame stamps inside speech keeps one turn (one final request for all 12 frames)',
      windows.length === 1 && windows[0] === 12, JSON.stringify(windows));
    check('zoom: the turn is published once', sink.published.filter((s) => s.completed).length === 1,
      JSON.stringify(sink.published.map((s) => s.text)));
  }

  // ── 9b) SHOW FAST, THEN RECONFIRM is on by default: the lane's confirmed window goes out as a draft
  //       first, then ONE reconfirmed segment (a second request over the same audio) replaces it.
  {
    const ZF = 4096, ZF_MS = (ZF / SR) * 1000;
    const zframe = new Float32Array(ZF).fill(0.05);
    let n = 0;
    const transcribe = async (pcm: Float32Array): Promise<TranscriptionResult> => {
      n++;
      const text = n === 1 ? 'first version…' : 'the reconfirmed sentence.';
      return { text, language: 'en', duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] };
    };
    const sink = captureSink();
    const pipe = createBotPipeline(baseInv({ platform: 'zoom', meetingUrl: 'https://zoom.us/j/123456789' }), sink, { transcribe });
    await pipe.start();
    let t = 1_800_000_000_000;
    for (let k = 0; k < 12; k++) { pipe.feedAudio(4, 'Alice', zframe, t); t += ZF_MS; }
    await pipe.stop();
    const first = sink.published.find((s) => s.text === 'first version…');
    const final = sink.published.filter((s) => s.completed);
    check('reconfirm (default): the first version is shown as a draft', !!first && first.completed === false, JSON.stringify(sink.published));
    check('reconfirm (default): the reconfirmed text replaces it under the same id, and is the only confirmed text',
      final.length === 1 && final[0].text === 'the reconfirmed sentence.' && final[0].segment_id === first?.segment_id, JSON.stringify(final));
    check('per-track turn gap is 2 s for zoom; google_meet keeps the lane default',
      perChannelOnsetGapMs('zoom') === PER_TRACK_ONSET_GAP_MS && PER_TRACK_ONSET_GAP_MS === 2000 && perChannelOnsetGapMs('google_meet') === undefined
        && perChannelOnsetGapMs('vexa_call') === undefined);
  }

  if (failed) { console.error(`\n❌ pipeline (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ pipeline (L3): capture→lane→stt→bot.TranscriptSink.publish emits schema-valid, correctly-attributed transcript.v1 segments (real gmeet lane · mock stt · capturing sink).');
}

void main();
