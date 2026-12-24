/**
 * A termination signal ends a meeting inside the force-exit deadline: the bot leaves and reports `completed`, with
 * what it could not transcribe in time named as missing, before the watchdog would end the process.
 *
 * The lane's own stop budget (25 s, then 5 s of delivery) and a leave of a few seconds do not fit in the deadline a
 * signal leaves, so the stop has to be given what is left after the leave and the report. A signal that comes while
 * the bot is already ending, after a leave command, cuts the waits still under way the same way.
 * Run: npx tsx src/orchestrator/tests/signal-deadline.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createOrchestrator } from '../index.js';
import { installSignalHandlers, type SignalTarget } from '../signals.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import { createBotPipeline } from '../../transcription/bot-pipeline.js';
import { transcriptGapsReport } from '../../transcription/transcript-gaps.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { JoinDriver, LifecycleSink, TranscriptSink } from '../ports.js';
import { noopActs, noopAloneness } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** One meeting ended by SIGTERM; with `stopFirst`, the signal comes 1 s into an end a leave command began. */
async function scenario(stopFirst: boolean): Promise<void> {
  const inv = {
    platform: 'jitsi', meetingUrl: 'https://meet.example.test/room', botName: 'B',
    connectionId: 'conn-signal', redisUrl: 'redis://unused:6379', nativeMeetingId: 'room',
  } as Invocation;

  // A lane whose speech-to-text never answers: only its stop budget ends the stop.
  const ranges: Array<{ speakerName: string; startMs: number; endMs: number; reason: string }> = [];
  const engine = createBotPipeline(inv, { async publish() { /* */ } } as unknown as TranscriptSink, {
    transcribe: (async () => ({ text: '', language: 'en', segments: [] })) as never,
    createMixedTranscriber: (async () => ({
      feedAudio() { /* */ }, recordHint() { /* */ },
      dispose: () => new Promise<void>(() => { /* the STT never answers */ }),
      abandon: (reason: string) => { ranges.push({ speakerName: 'Anna', startMs: 0, endMs: 9_000, reason }); },
      missingRanges: () => ranges.slice(),
    })) as never,
  } as never);

  const timeline: string[] = [];
  const events: LifecycleEvent[] = [];
  const lifecycle: LifecycleSink = {
    async emit(e) { events.push(e); if (e.status === 'completed') timeline.push('completed'); },
  };
  const join: JoinDriver = {
    async join(report) { await report('active'); return 'admitted'; },
    onRemoval() { return () => {}; },
    async leave() { await sleep(6_000); timeline.push('left'); },   // a platform leave takes seconds
    async withdraw() {},
  };
  const o = createOrchestrator(inv, {
    evidence: buildJoinEvidence, lifecycle, join, pipeline: engine, acts: noopActs(), aloneness: noopAloneness(),
    degraded: () => transcriptGapsReport(engine.missingRanges?.() ?? []),
  });

  const handlers = new Map<string, () => void>();
  const proc: SignalTarget = {
    on(event, handler) { handlers.set(event, handler); },
    off() { /* */ },
    exit(code) { timeline.push(`exit ${code}`); },
  };
  let endBy = 0;
  installSignalHandlers({ stop: (_r, at) => { endBy = at; o.stopBy(at); }, proc, log: () => {} });

  const runP = o.run();
  await sleep(50);                       // active
  if (stopFirst) { o.stop('stopped'); await sleep(1_000); }
  handlers.get('SIGTERM')?.();
  await Promise.race([runP, sleep(60_000)]);
  const finishedAt = Date.now();
  await sleep(40_000);                   // past any watchdog

  const completed = events.find((e) => e.status === 'completed');
  const when = stopFirst ? 'signal during the end: ' : '';
  check(`${when}the bot left before the process could be ended`, timeline.indexOf('left') === 0, JSON.stringify(timeline));
  check(`${when}\`completed\` was reported before the process could be ended`, timeline.indexOf('completed') === 1, JSON.stringify(timeline));
  check(`${when}the run ended inside the deadline`, endBy > 0 && finishedAt <= endBy, `ended ${finishedAt - endBy} ms after the deadline`);
  // A lane already stopping when the signal comes keeps its own budget: it is cut, and names nothing.
  if (!stopFirst) {
    check('the audio still owed is named missing on `completed`',
      Array.isArray((completed as { transcript_gaps?: unknown[] } | undefined)?.transcript_gaps)
        && /stop budget/.test(ranges[0]?.reason ?? ''), JSON.stringify(completed));
  }
}

async function main(): Promise<void> {
  await scenario(false);
  await scenario(true);

  if (failed) { console.error(`\n❌ signal deadline: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ signal deadline: a signalled bot leaves and reports `completed` before the force exit.');
  process.exit(0);
}

void main();
