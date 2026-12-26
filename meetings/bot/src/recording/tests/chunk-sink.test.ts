/**
 * L3 — recording sink (recording.v1 PER-CHUNK durable upload). OFFLINE, NO disk (HTTP only to a
 * localhost capture server for the wire arm).
 *
 * #491/#412: the 0.12 bot accumulated the whole recording in Node memory and uploaded ONE master at
 * graceful close — a SIGKILL lost everything. This sink uploads EACH timeslice immediately. This
 * test is the P22/#224-class regression pin that absence lacked. It asserts:
 *   • each chunk() uploads IMMEDIATELY (before any close), in seq order, with bytes forwarded;
 *   • a simulated mid-meeting kill (close never called, no final) leaves every finished part
 *     ALREADY durable — no all-or-nothing loss (V2/#412);
 *   • the empty is_final chunk is FORWARDED (the COMPLETED signal), never dropped;
 *   • close() with no prior final sends EXACTLY ONE empty is_final fallback (the live Stop race),
 *     and fires at most once; a never-fed session's close is a no-op;
 *   • over the real RecordingService HTTP wire, session_uid == inv.connectionId on every chunk,
 *     seq monotone, only the last is_final (the split/404-guard contract);
 *   • a chunk produced while meeting-api restarts (connection refused for 2.5 s) still lands, in
 *     seq order, with the default retry policy (a hole in the recording otherwise).
 *   • what is missing (a restart, a lost or failed chunk, a recorder dead at the end) is reported on
 *     every later upload, and an unbroken recording reports nothing.
 * Run: npx tsx src/recording/tests/chunk-sink.test.ts
 */
import '../../../scripts/test-clock.mjs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { createBotRecordingSink, type ChunkUploader } from '../chunk-sink.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import { createOrchestrator } from '../../orchestrator/index.js';
import { noopAloneness } from '../../orchestrator/tests/test-doubles.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { RecordingContinuity, RecordingMasterFormat } from '@vexa/recording';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const inv = (over: Partial<Invocation> = {}): Invocation => ({
  platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'Vexa',
  redisUrl: 'redis://localhost:6379', recordingEnabled: true, connectionId: 'conn-xyz', ...over,
});

/** A record of one delivered chunk (what the injected uploader saw). */
interface Seen { seq: number; isFinal: boolean; format: string; len: number }
function fakeUploader(): { seen: Seen[]; upload: ChunkUploader } {
  const seen: Seen[] = [];
  const upload: ChunkUploader = (seq, isFinal, format, bytes) => {
    seen.push({ seq, isFinal, format, len: bytes.length });
  };
  return { seen, upload };
}
/** Drain the sink's internal upload queue (microtasks) — a macrotask tick runs after all of them. */
const flush = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

async function main(): Promise<void> {
  // ── 1) each timeslice uploads IMMEDIATELY, in seq order, bytes forwarded ─────────────────────
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    sink.chunk('google_meet/m1', 0, false, 'webm', new Uint8Array([1, 2, 3]));
    sink.chunk('google_meet/m1', 1, false, 'webm', new Uint8Array([4, 5]));
    sink.chunk('google_meet/m1', 2, false, 'webm', new Uint8Array([6]));
    await flush();
    check('per-chunk: 3 chunks → 3 immediate uploads BEFORE any close', seen.length === 3, String(seen.length));
    check('per-chunk: none accumulated as a whole-recording master', seen.every((s) => s.len <= 3), JSON.stringify(seen));
    check('per-chunk: all non-final', seen.every((s) => !s.isFinal), JSON.stringify(seen));
    check('per-chunk: seq order 0,1,2', seen.map((s) => s.seq).join(',') === '0,1,2', seen.map((s) => s.seq).join(','));
    check('per-chunk: bytes forwarded verbatim (3,2,1)', seen.map((s) => s.len).join(',') === '3,2,1', seen.map((s) => s.len).join(','));
  }

  // ── 2) kill-before-close: no close, no final → the N finished parts are ALREADY durable (#412) ──
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    for (let i = 0; i < 4; i++) sink.chunk('google_meet/m2', i, false, 'webm', new Uint8Array([i]));
    await flush();
    // simulate SIGKILL: close() is NEVER called — nothing was buffered waiting for it.
    check('crash: N=4 parts durable before any close (no all-or-nothing loss)', seen.length === 4, String(seen.length));
    check('crash: no final signal sent (recording stays in_progress; finalize-on-read still serves it)',
      seen.every((s) => !s.isFinal), JSON.stringify(seen));
  }

  // ── 3) the empty is_final chunk is FORWARDED (COMPLETED signal), not dropped ─────────────────
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    sink.chunk('google_meet/m3', 0, false, 'webm', new Uint8Array([9, 9]));
    sink.chunk('google_meet/m3', 1, true, 'webm', new Uint8Array(0)); // empty final = COMPLETED signal
    await flush();
    check('final: empty is_final forwarded (not dropped)', seen.length === 2, String(seen.length));
    const fin = seen[seen.length - 1];
    check('final: last upload is isFinal=true, 0 bytes', !!fin && fin.isFinal && fin.len === 0, JSON.stringify(fin));
  }

  // ── 4) close() with no prior final → EXACTLY ONE empty is_final fallback (live Stop race) ────
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    sink.chunk('google_meet/m4', 0, false, 'webm', new Uint8Array([1]));
    sink.chunk('google_meet/m4', 1, false, 'webm', new Uint8Array([2]));
    sink.close('google_meet/m4');   // host-side close (the WS dropped) — synthesize the final signal
    await flush();
    check('fallback: 2 data uploads + 1 synthesized final', seen.length === 3, String(seen.length));
    const fin = seen[2];
    check('fallback: final is isFinal=true, 0 bytes, seq after the last part (2)',
      !!fin && fin.isFinal && fin.len === 0 && fin.seq === 2, JSON.stringify(fin));
    sink.close('google_meet/m4');   // idempotent
    await flush();
    check('fallback: fires at most once (second close is a no-op)',
      seen.filter((s) => s.isFinal).length === 1, String(seen.filter((s) => s.isFinal).length));
  }

  // ── 5) close() AFTER a real final → no extra fallback (no double final) ──────────────────────
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    sink.chunk('google_meet/m5', 0, false, 'webm', new Uint8Array([1]));
    sink.chunk('google_meet/m5', 1, true, 'webm', new Uint8Array(0));
    sink.close('google_meet/m5');
    await flush();
    check('no-double-final: a real final was sent → close adds nothing',
      seen.filter((s) => s.isFinal).length === 1 && seen.length === 2, JSON.stringify(seen));
  }

  // ── 6) close() on a never-fed session is a no-op (no phantom recording) ──────────────────────
  {
    const { seen, upload } = fakeUploader();
    const sink = createBotRecordingSink({ inv: inv(), uploadChunk: upload });
    sink.close('google_meet/never');
    await flush();
    check('empty session: close is a no-op (no upload)', seen.length === 0, String(seen.length));
  }

  // ── 7) the DEFAULT uploader on the real RecordingService HTTP wire: session_uid == connectionId ──
  {
    interface Wire { gaps?: unknown; parts?: unknown; capture_started_at_ms?: number; session_uid?: string; chunk_seq?: number; is_final?: boolean; format?: string; size?: number }
    const wire: Wire[] = [];
    const server = http.createServer((req, res) => {
      const parts: Buffer[] = [];
      req.on('data', (d: Buffer) => parts.push(d));
      req.on('end', () => {
        const text = Buffer.concat(parts).toString('latin1');
        const m = text.match(/name="metadata"[\s\S]*?\r\n\r\n(\{[\s\S]*?\})\r\n/);
        let meta: Record<string, unknown> = {};
        if (m) { try { meta = JSON.parse(m[1]); } catch { /* ignore */ } }
        wire.push({
          capture_started_at_ms: meta.capture_started_at_ms as number, gaps: meta.gaps, parts: meta.parts,
          session_uid: meta.session_uid as string, chunk_seq: meta.chunk_seq as number,
          is_final: meta.is_final as boolean, format: meta.format as string,
          size: meta.file_size_bytes as number,
        });
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ status: 'ok' }));
      });
    });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/internal/recordings/upload`;

    const sink = createBotRecordingSink({
      inv: inv({ connectionId: 'conn-xyz', meeting_id: 42, recordingUploadUrl: url, token: 's' }),
    });
    sink.chunk('google_meet/w', 0, false, 'webm', new Uint8Array([1, 2, 3, 4]), 1791460000123);
    sink.chunk('google_meet/w', 1, false, 'webm', new Uint8Array([5, 6]));
    sink.chunk('google_meet/w', 2, true, 'webm', new Uint8Array(0), undefined, { stopped: { atMs: Date.now() - 5000, reason: 'recorder_error' } });
    for (let i = 0; i < 100 && wire.length < 3; i++) await new Promise((r) => setTimeout(r, 10));
    await new Promise<void>((r) => server.close(() => r()));

    check('wire: capture origin survives subsequent and final chunks', wire.length === 3 && wire.every(w => w.capture_started_at_ms === 1791460000123));
    check('wire: gaps travel in the chunk metadata',
      wire.length === 3 && Array.isArray(wire[2].gaps) && wire[2].parts === undefined, JSON.stringify(wire));
    check('wire: 3 chunks POSTed to meeting-api', wire.length === 3, String(wire.length));
    check('wire: session_uid == inv.connectionId on EVERY chunk (never nativeMeetingId/master key)',
      wire.length === 3 && wire.every((w) => w.session_uid === 'conn-xyz'),
      JSON.stringify(wire.map((w) => w.session_uid)));
    check('wire: seq order 0,1,2', wire.map((w) => w.chunk_seq).join(',') === '0,1,2', wire.map((w) => w.chunk_seq).join(','));
    check('wire: only the LAST chunk is_final', wire.map((w) => w.is_final).join(',') === 'false,false,true',
      wire.map((w) => w.is_final).join(','));
  }

  // ── 8) meeting-api restarts mid-call: the chunk produced while it is down still lands, in order ──
  // Default uploader, default retry policy, the real HTTP wire; the receiver is down for 2.5 s.
  {
    const got: number[] = [];
    const sockets = new Set<import('node:net').Socket>();
    const server = http.createServer((req, res) => {
      const parts: Buffer[] = [];
      req.on('data', (d: Buffer) => parts.push(d));
      req.on('end', () => {
        const m = Buffer.concat(parts).toString('latin1').match(/name="chunk_seq"\r\n\r\n(\d+)\r\n/);
        if (m) got.push(Number(m[1]));
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ status: 'ok' }));
      });
    });
    server.on('connection', (s) => { sockets.add(s); s.on('close', () => sockets.delete(s)); });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
    const port = (server.address() as AddressInfo).port;
    const url = `http://127.0.0.1:${port}/internal/recordings/upload`;
    const waitFor = async (n: number, ms: number): Promise<void> => {
      for (let t = 0; t < ms && got.length < n; t += 20) await new Promise((r) => setTimeout(r, 20));
    };

    const sink = createBotRecordingSink({
      inv: inv({ connectionId: 'conn-restart', meeting_id: 7, recordingUploadUrl: url, token: 's' }),
    });
    sink.chunk('google_meet/r', 113, false, 'webm', new Uint8Array([1, 1]));
    await waitFor(1, 2000);
    // meeting-api goes away (container recreated) …
    await new Promise<void>((r) => { server.close(() => r()); for (const s of sockets) s.destroy(); });
    sink.chunk('google_meet/r', 114, false, 'webm', new Uint8Array([2, 2]));   // produced while it is down
    await new Promise((r) => setTimeout(r, 2500));
    // … and is back on the same address.
    await new Promise<void>((r) => server.listen(port, '127.0.0.1', () => r()));
    sink.chunk('google_meet/r', 115, false, 'webm', new Uint8Array([3, 3]));
    await waitFor(3, 10_000);
    await new Promise<void>((r) => { server.close(() => r()); for (const s of sockets) s.destroy(); });

    check('restart: the chunk produced while meeting-api was down is stored once it is back',
      got.includes(114), got.join(','));
    check('restart: no hole, seq order kept (113,114,115)', got.join(',') === '113,114,115', got.join(','));
  }

  // ── 9) what is missing is reported ───────────────────────────────────────────────────────────
  {
    const T = 1_791_460_000_000;
    const HEADER = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 7]);
    const MORE = new Uint8Array([0x1f, 0x43, 8]);
    const run = (fail: (seq: number) => boolean = () => false) => {
      const sent: { seq: number; isFinal: boolean; bytes: number[]; continuity?: RecordingContinuity }[] = [];
      let t = T;
      const sink = createBotRecordingSink({
        inv: inv(), timesliceMs: 15_000, now: () => t,
        uploadChunk: (seq, isFinal, _f, bytes, _s, continuity) => {
          if (fail(seq)) throw new Error('upload refused');
          sent.push({ seq, isFinal, bytes: [...bytes], continuity });
        },
      });
      return { sent, sink, at: (ms: number) => { t = T + ms; } };
    };
    const last = <X>(xs: X[]): X => xs[xs.length - 1];
    const part = { firstSeq: 2, startedAtMs: T + 40_000, stoppedAtMs: T + 30_000, reason: 'audio_context_error' };
    {
      const { sent, sink, at } = run();
      for (const seq of [0, 1, 2]) { at(15_000 * (seq + 1)); sink.chunk('k', seq, false, 'webm', seq ? MORE : HEADER, T); }
      sink.chunk('k', 3, true, 'webm', new Uint8Array(0), T);
      await flush();
      check('continuity: an unbroken recording reports nothing', sent.length === 4 && sent.every((s) => s.continuity === undefined), JSON.stringify(sent));
    }
    {
      const { sent, sink, at } = run();
      at(15_000); sink.chunk('k', 0, false, 'webm', HEADER, T);
      at(30_000); sink.chunk('k', 1, false, 'webm', MORE, T);
      await flush();
      at(55_000); sink.chunk('k', 2, false, 'webm', HEADER, T, { part });
      at(70_000); sink.chunk('k', 3, false, 'webm', MORE, T, { part });
      at(71_000); sink.chunk('k', 4, true, 'webm', new Uint8Array(0), T);
      await flush();
      const want = JSON.stringify({
        parts: [{ chunk_seq: 0, started_at_ms: T }, { chunk_seq: 2, started_at_ms: T + 40_000 }],
        gaps: [{ start_ms: 30_000, end_ms: 40_000, reason: 'audio_context_error' }],
      });
      check('continuity: a restart is reported on every later chunk, the final included',
        sent[1].continuity === undefined && sent.slice(2).length === 3 && sent.slice(2).every((s) => JSON.stringify(s.continuity) === want),
        JSON.stringify(sent.map((s) => s.continuity)));
    }
    {
      const { sent, sink, at } = run();
      at(15_000); sink.chunk('k', 0, false, 'webm', HEADER, T);
      at(90_000); sink.chunk('k', 1, true, 'webm', new Uint8Array(0), T, { stopped: { atMs: T + 20_000, reason: 'audio_context_error' } });
      await flush();
      check('continuity: a recorder that could not be restarted leaves a gap to the end',
        JSON.stringify(last(sent).continuity) === JSON.stringify({ gaps: [{ start_ms: 20_000, end_ms: 90_000, reason: 'audio_context_error' }] }),
        JSON.stringify(last(sent)));
    }
    {
      const { sent, sink, at } = run();
      at(15_000); sink.chunk('k', 0, false, 'webm', HEADER, T);
      at(600_000); sink.close('k');            // the page is gone: nobody says the recorder died
      await flush();
      check('continuity: no data for a long time before close is a gap',
        JSON.stringify(last(sent).continuity?.gaps) === JSON.stringify([{ start_ms: 15_000, end_ms: 600_000, reason: 'recorder_stalled' }]),
        JSON.stringify(last(sent)));
    }
    {
      const { sent, sink, at } = run((seq) => seq === 1);
      for (const seq of [0, 1, 2, 4]) { at(15_000 * (seq + 1)); sink.chunk('k', seq, false, 'webm', seq ? MORE : HEADER, T); }
      sink.chunk('k', 5, true, 'webm', new Uint8Array(0), T);
      await flush();
      check('continuity: a chunk that failed to upload and one that never arrived are both gaps',
        JSON.stringify(last(sent).continuity?.gaps) === JSON.stringify([
          { start_ms: 15_000, end_ms: 30_000, reason: 'chunk_upload_failed' },
          { start_ms: 45_000, end_ms: 60_000, reason: 'chunk_lost' }]),
        JSON.stringify(last(sent)));
    }
    {
      let refused = false;
      const { sent, sink, at } = run((seq) => seq === 0 && !refused && (refused = true));
      at(15_000); sink.chunk('k', 0, false, 'webm', HEADER, T);
      at(30_000); sink.chunk('k', 1, false, 'webm', MORE, T);
      sink.chunk('k', 2, true, 'webm', new Uint8Array(0), T);
      await flush();
      check('a first chunk that failed to upload goes out again under its own number, so it is stored once',
        JSON.stringify(sent.map((s) => [s.seq, s.bytes])) === JSON.stringify([[0, [...HEADER]], [1, [...MORE]], [2, []]])
        && sent.every((s) => s.continuity === undefined),
        JSON.stringify(sent));
    }
    {
      const { sent, sink, at } = run((seq) => seq === 0);
      at(15_000); sink.chunk('k', 0, false, 'webm', HEADER, T);
      sink.chunk('k', 1, true, 'webm', new Uint8Array(0), T);
      await flush();
      check('a first chunk that never uploads is a gap, and the end of the recording is still told',
        sent.length === 1 && sent[0].isFinal && sent[0].continuity?.gaps?.[0]?.reason === 'chunk_upload_failed', JSON.stringify(sent));
    }
  }

  // ── recording on, nothing recorded: the last status callback says so, by kind ──
  {
    const endOf = async (feed: (sink: ReturnType<typeof createBotRecordingSink>) => void) => {
      const events: LifecycleEvent[] = [];
      const sink = createBotRecordingSink({ inv: inv(), uploadChunk: () => { /* stored */ } });
      const orchestrator = createOrchestrator(inv(), {
        lifecycle: { async emit(e) { events.push(e); } },
        join: {
          async join() { return 'admitted'; }, onRemoval() { return () => { /* */ }; },
          async leave() { /* */ }, async withdraw() { /* */ },
        },
        evidence: buildJoinEvidence,
        pipeline: { async start() { feed(sink); setTimeout(() => orchestrator.stop(), 0); }, async stop() { /* */ } },
        acts: { subscribe() { return () => { /* */ }; } },
        aloneness: noopAloneness(),
        recording: sink,
        degraded: () => sink.report(),
      });
      await orchestrator.run();
      return events[events.length - 1] as LifecycleEvent & { recording_fault?: { kind: string; detail?: string } };
    };

    const silent = await endOf(() => { /* no chunk ever arrives */ });
    check('zero chunks at close: the completed report carries recording_fault nothing_recorded',
      silent.status === 'completed' && silent.recording_fault?.kind === 'nothing_recorded'
        && silent.reason === 'recording_failed: nothing was recorded', JSON.stringify(silent));

    const empty = await endOf((sink) => sink.chunk('k', 0, true, 'webm', new Uint8Array(0)));
    check('an empty final chunk alone is no recording either', empty.recording_fault?.kind === 'nothing_recorded', JSON.stringify(empty));

    const refused = await endOf((sink) => sink.startFailed(new Error('no recorder at https://meet.example.test/room?pwd=hunter2')));
    check('a recorder that could not start: start_failed, with its error and no passcode',
      refused.recording_fault?.kind === 'start_failed' && !!refused.recording_fault.detail?.includes('no recorder')
        && !JSON.stringify(refused).includes('hunter2'), JSON.stringify(refused));

    const healthy = await endOf((sink) => sink.chunk('k', 0, false, 'webm', new Uint8Array([1])));
    check('a recording with audio reports no fault', healthy.recording_fault === undefined && healthy.reason === undefined, JSON.stringify(healthy));

    const running = createBotRecordingSink({ inv: inv(), uploadChunk: () => { /* */ } });
    check('nothing is said before the meeting ended: a failed join is not a failed recording', running.report() === undefined);
  }

  if (failed) { console.error(`\n❌ recording (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ recording (L3): each recording.v1 timeslice uploads immediately (seq-ordered, session_uid==connectionId); a mid-meeting kill leaves every finished part durable; the empty is_final signal is forwarded; close() synthesizes the final signal at most once; a chunk produced while meeting-api restarts still lands, in order (injected uploader + real RecordingService HTTP wire · no whole-recording buffering).');
}

void main();
