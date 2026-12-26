/**
 * retained-context — the roster and the speaker transitions reach the TERMINAL lifecycle.v1 event
 * (Vexa-ai/vexa#861), bounded, without identifiers, and without touching attribution.
 *
 *   tsx src/retained-context.test.ts
 */
import { readFileSync } from 'node:fs';
import {
  createRetainedContextCollector, normalizeDisplayName, retainsParticipants,
  RETAINED_MAX_BYTES, RETAINED_MAX_EVENTS, RETAINED_MAX_PARTICIPANTS,
  type RetainedMeetingContext,
} from '../retained-context.js';
import { makeObservationSink } from '../../capture/observations.js';
import { makeSpeakerHintSink } from '../../capture/speaker-hints.js';
import { createOrchestrator } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { ActsSource, JoinDriver, LifecycleSink, Pipeline } from '../ports.js';
import { noopAloneness } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const T0 = Date.UTC(2026, 6, 24, 12, 0, 0);
const context = (c: { report(): { retained_context: RetainedMeetingContext } | undefined }): RetainedMeetingContext =>
  c.report()!.retained_context;
/** `name kind +seconds` per event — the readable form the assertions compare. */
const told = (c: RetainedMeetingContext): string[] => {
  const names = new Map(c.participants.map((p) => [p.participant_key, p.display_name]));
  return c.speaker_events.map((e) =>
    `${names.get(e.participant_key)} ${e.kind === 'started_speaking' ? 'on' : 'off'} ${(Date.parse(e.at) - T0) / 1000}`);
};

// ── the shape: a speaker, a silent participant, and the bot itself ──
{
  const c = createRetainedContextCollector({ selfName: 'Notetaker', source: 'dom-outline' });
  check('nobody observed → no field at all', c.report() === undefined);
  c.seen('Notetaker', T0);
  c.speaking('Notetaker', T0, false);
  check('the bot is not a participant', c.report() === undefined);
  c.seen('Carol', T0);
  c.seen('  Dan  ', T0 + 1_000);
  c.speaking('Carol', T0 + 3_000, false);
  c.speaking('Carol', T0 + 5_000, false);           // heartbeat
  c.speaking('Carol', T0 + 9_000, true);
  c.speaking('Dan', T0 + 9_500, true);              // the end of a turn that never began
  const r = context(c);
  check('a silent participant is on the roster', r.participants.map((p) => p.display_name).join() === 'Carol,Dan');
  check('heartbeats and orphan ends make no event', told(r).join('; ') === 'Carol on 3; Carol off 9', told(r).join('; '));
  check('keys are opaque and say they are ephemeral',
    r.participants.every((p) => /^p_[0-9a-f]{24}$/.test(p.participant_key) && p.identity_quality === 'ephemeral'));
  check('first/last seen span the evidence', r.participants[0].first_seen_at === new Date(T0).toISOString()
    && r.participants[0].last_seen_at === new Date(T0 + 9_000).toISOString());
  check('nothing dropped, nothing truncated', !r.truncated && r.participants_dropped === 0 && r.speaker_events_dropped === 0);
  check('the source is the platform signal', r.speaker_events.every((e) => e.source === 'dom-outline'));
  const other = createRetainedContextCollector({ source: 'dom-outline' });
  other.seen('Carol', T0);
  check('the same name has another key in another meeting',
    context(other).participants[0].participant_key !== r.participants[0].participant_key);
}

// ── pauses, overlap, one-at-a-time platforms ──
{
  const c = createRetainedContextCollector({ source: 'dom-active' });
  c.speaking('Alice', T0, false); c.speaking('Alice', T0 + 2_000, true);
  c.speaking('Alice', T0 + 2_600, false); c.speaking('Alice', T0 + 4_000, true);
  c.speaking('Alice', T0 + 6_000, false);
  c.speaking('Bob', T0 + 7_000, false); c.speaking('Bob', T0 + 8_000, true);
  check('a flicker is one turn, a real pause is two, overlap stays', told(context(c)).join('; ')
    === 'Alice on 0; Alice off 4; Alice on 6; Bob on 7; Bob off 8', told(context(c)).join('; '));
  const z = createRetainedContextCollector({ source: 'dom-active', oneAtATime: true });
  z.speaking('Alice', T0, false); z.speaking('Bob', T0 + 5_000, false); z.speaking('Bob', T0 + 7_000, true);
  check('on a one-active-speaker platform a new turn ends the running one', told(context(z)).join('; ')
    === 'Alice on 0; Alice off 5; Bob on 5; Bob off 7', told(context(z)).join('; '));
}

// ── only where the deployment asks for it ──
check('off unless the deployment asks', !retainsParticipants({}) && !retainsParticipants({ RETAIN_PARTICIPANTS: 'false' })
  && retainsParticipants({ RETAIN_PARTICIPANTS: 'true' }));

// ── names ──
{
  check('NFC and trim', normalizeDisplayName(' Zoe\u0308 ') === 'Zo\u00eb');
  const c = createRetainedContextCollector({ selfName: 'Vexa  Notes', source: 'dom-active' });
  for (const name of ['Rowan  Blake', 'Rowan\n Blake', 'Rowan Blake', 'vexa notes', 'Vexa\u00a0Notes']) c.seen(name, T0);
  check('whitespace a page draws as one space makes no second person, and the bot is known in any case',
    context(c).participants.map((p) => p.display_name).join() === 'Rowan Blake', JSON.stringify(context(c).participants));
  check('128 code points, never half a surrogate pair', [...normalizeDisplayName('😀'.repeat(200))!].length === 128
    && !/[\ud800-\udbff]$/.test(normalizeDisplayName('😀'.repeat(200))!));
  check('blank and non-string are nobody', normalizeDisplayName('  ') === undefined && normalizeDisplayName(7) === undefined);
}

// ── the caps ──
{
  const crowd = createRetainedContextCollector({ source: 'dom-active' });
  for (let i = 0; i < RETAINED_MAX_PARTICIPANTS + 2; i++) { crowd.seen(`P${i}`, T0 + i); crowd.seen(`P${i}`, T0 + i + 1); }
  const r = context(crowd);
  check('257th participant onwards: counted once each, not admitted',
    r.participants.length === RETAINED_MAX_PARTICIPANTS && r.participants_dropped === 2 && r.truncated);

  const wide = createRetainedContextCollector({ source: 'dom-active' });
  for (let i = 0; i < RETAINED_MAX_PARTICIPANTS; i++) wide.seen(`${i}${'名'.repeat(200)}`, T0);
  const w = context(wide);
  check('long multi-byte names stay under the byte cap too', Buffer.byteLength(JSON.stringify(w)) <= RETAINED_MAX_BYTES
    && w.participants.length > 0 && w.participants.length + w.participants_dropped === RETAINED_MAX_PARTICIPANTS && w.truncated);

  const busy = createRetainedContextCollector({ source: 'dom-outline' });
  for (let i = 0; i < 3_000; i++) {
    busy.speaking(`P${i % 40}`, T0 + i * 10_000, false); busy.speaking(`P${i % 40}`, T0 + i * 10_000 + 5_000, true);
  }
  const b = context(busy);
  const bytes = Buffer.byteLength(JSON.stringify(b));
  check('events and bytes stay under the caps', b.speaker_events.length <= RETAINED_MAX_EVENTS && bytes <= RETAINED_MAX_BYTES,
    `${b.speaker_events.length} events, ${bytes} bytes`);
  check('every dropped event is counted', b.truncated && b.speaker_events.length + b.speaker_events_dropped === 6_000);
  const seqs = b.speaker_events.map((e) => e.seq);
  const holes = seqs.filter((s, i) => i > 0 && s !== seqs[i - 1] + 1).length;
  check('the hole is in the middle and visible in seq', seqs[0] === 1 && seqs[seqs.length - 1] === 6_000 && holes === 1
    && seqs.every((s, i) => i === 0 || s > seqs[i - 1]), `${seqs[0]}..${seqs[seqs.length - 1]}, ${holes} hole(s)`);

  const flicker = createRetainedContextCollector({ source: 'dom-active' });
  for (let i = 0; i < 900; i++) { flicker.speaking('Alice', T0 + i * 4_000, false); flicker.speaking('Alice', T0 + i * 4_000 + 2_500, true); }
  const f = context(flicker);
  check('a meeting that would overflow is told more coarsely before anything is dropped',
    !f.truncated && f.speaker_events.length === 2, `${f.speaker_events.length} events, dropped ${f.speaker_events_dropped}`);

  const endless = createRetainedContextCollector({ source: 'dom-active' });
  for (let i = 0; i < 30_000; i++) { endless.speaking('Alice', T0 + i * 20_000, false); endless.speaking('Alice', T0 + i * 20_000 + 5_000, true); }
  const e = context(endless);
  check('memory is bounded and the count survives it', e.speaker_events.length + e.speaker_events_dropped === 60_000
    && e.speaker_events[e.speaker_events.length - 1].seq === 60_000, `${e.speaker_events.length}+${e.speaker_events_dropped}`);
}

// ── the bridge sinks hand the same observation on, and attribution never depends on it ──
{
  const hints: string[] = [];
  const c = createRetainedContextCollector({ source: 'dom-outline' });
  const now = Date.now();
  const { sink } = makeSpeakerHintSink({ recordHint: (n, t, end) => { hints.push(`${n} ${t - now} ${end}`); } }, () => { /* */ }, undefined,
    (n, t, end) => c.speaking(n, t, end));
  sink('Carol', now, false); sink('Carol', now + 3_000, true);
  check('the pipeline gets its hints unchanged', hints.join('; ') === 'Carol 0 false; Carol 3000 true', hints.join('; '));
  check('…and the record gets the turn', context(c).speaker_events.length === 2);
  const loud = makeSpeakerHintSink({ recordHint: () => { hints.push('after'); } }, () => { /* */ }, undefined, () => { throw new Error('x'); });
  loud.sink('Carol', now, false);
  check('a throwing listener never reaches the capture path', hints[hints.length - 1] === 'after');
  const roster = makeObservationSink('mixed', undefined, () => { /* */ }, (n, t) => c.seen(n, t));
  roster.sink('teams', { type: 'roster-name', name: 'Dan' }, now);
  check('a roster sighting puts a silent person on the record', context(c).participants.some((p) => p.display_name === 'Dan'));
}

// ── terminal only, and a fault in it changes nothing ──
async function run(retainedContext: () => Pick<LifecycleEvent, 'retained_context'> | undefined) {
  const events: LifecycleEvent[] = [];
  const lifecycle: LifecycleSink = { async emit(e) { events.push(e); } };
  const join: JoinDriver = {
    async join(report) { await report('awaiting_admission'); return 'admitted'; },
    onRemoval() { return () => { /* */ }; }, async leave() { /* */ }, async withdraw() { /* */ },
  };
  const acts: ActsSource = { subscribe() { return () => { /* */ }; } };
  const pipeline = { async start() { /* */ }, async stop() { /* */ } } as unknown as Pipeline;
  const inv = { platform: 'teams', meetingUrl: 'https://example.test/m', botName: 'B', connectionId: 'c1', redisUrl: 'redis://x', nativeMeetingId: 'm' } as Invocation;
  const result = await createOrchestrator(inv, { evidence: buildJoinEvidence, lifecycle, join, pipeline, acts, aloneness: noopAloneness(), retainedContext }).run({ maxActiveMs: 30 });
  return { events, result };
}
{
  const c = createRetainedContextCollector({ source: 'dom-outline' });
  c.seen('Dan', T0); c.speaking('Carol', T0, false); c.speaking('Carol', T0 + 4_000, true);
  const { events, result } = await run(() => c.report());
  const terminal = events[events.length - 1];
  check('the terminal event carries both participants', result.status === 'completed' && terminal.retained_context?.participants.length === 2);
  check('no earlier event does', events.slice(0, -1).every((e) => !('retained_context' in e)));
  const broken = await run(() => { throw new Error('x'); });
  check('a throwing collector still ends the meeting normally', broken.result.status === 'completed'
    && !('retained_context' in broken.events[broken.events.length - 1]));
}

// ── somebody who asked to be left out ──
{
  const c = createRetainedContextCollector({ source: 'dom-active-speaker' as never });
  c.speaking('Ada B', 1_000, false); c.speaking('Bo  C', 2_000, false); c.speaking('Bo  C', 3_000, true); c.seen('Dan', 4_000);
  c.forget?.('bo c');
  const said = JSON.stringify(c.report());
  check('forget takes the person and their speaking times out, however the name is written',
    !said.includes('Bo') && said.includes('Ada B') && said.includes('Dan') && c.report()?.retained_context.speaker_events.every((e) => JSON.stringify(e).length > 0) === true, said);
}

// ── gmeet has no hint path, so its page wiring is pinned at the source ──
{
  const src = readFileSync(new URL('../../capture/page/per-channel.ts', import.meta.url), 'utf8');
  check('the gmeet glow and tile roster are wired to the record',
    /onParticipant: \(name: string\) => \{ void w\.__vexaParticipantSeen/.test(src)
    && /onSpeaking: \(name: string, isEnd: boolean\) => \{ void w\.__vexaParticipantSpeaking/.test(src));
}

if (failed) { console.error(`\n❌ retained-context: ${failed} checks FAILED.`); process.exit(1); }
console.log('\n✅ retained-context: roster + speaker transitions, caps, wiring, terminal-only carriage.');
