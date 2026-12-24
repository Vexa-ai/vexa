/**
 * L3 — transcript-redis adapter (redis stream + pub/sub egress). OFFLINE, NO real redis.
 *
 * Injects a fake client recording every xAdd/publish and asserts:
 *   • XADD hits the `transcription_segments` stream with id '*' and ONE `payload` field whose
 *     JSON is `{ type: 'transcription', ...segment }`;
 *   • that payload round-trips a transcript.v1-VALID TranscriptSegment (ajv against the published
 *     transcript.schema.json — same pattern as orchestrator.test.ts);
 *   • PUBLISH hits `tc:meeting:{meetingId}:mutable` with `{ type: 'transcript', meeting:{id}, segment }`;
 *   • with the session token, every stream entry carries `auth` (the token's header.payload) and
 *     `sig` (HMAC-SHA256 of the payload keyed with the token) — the vector the collector pins too.
 * Run: npx tsx src/adapters/tests/transcript-redis.test.ts
 */
import Ajv2020, { type ValidateFunction } from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHmac } from 'node:crypto';
import { createRedisTranscriptSink, entryAuth, TRANSCRIPTION_STREAM, mutableChannel, type RedisTranscriptClient } from '../transcript-redis.js';
import type { TranscriptSegment } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

// ── transcript.v1 validator (ajv against the PUBLISHED schema, loaded by path; P8) ──
const HERE = dirname(fileURLToPath(import.meta.url));
const TX_SCHEMA = join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'transcript.v1', 'transcript.schema.json');
const txSchema = JSON.parse(readFileSync(TX_SCHEMA, 'utf8'));
const SIGNED_ENTRY_VECTOR = JSON.parse(readFileSync(join(HERE, '..', '..', '..', '..', 'shared', 'contracts', 'transcript.v1', 'golden', 'SignedEntryVector.meeting-42.json'), 'utf8'));
const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats(ajv);
ajv.addSchema(txSchema);
const validateSeg: ValidateFunction = ajv.compile({ $ref: `${txSchema.$id}#/$defs/TranscriptSegment` });

interface XAddCall { key: string; id: string; fields: Record<string, string> }
interface PubCall { channel: string; message: string }
function fakeClient() {
  const xadds: XAddCall[] = [];
  const pubs: PubCall[] = [];
  const client: RedisTranscriptClient = {
    async xAdd(key, id, fields) { xadds.push({ key, id, fields }); return '1-0'; },
    async publish(channel, message) { pubs.push({ channel, message }); return 1; },
  };
  return { client, xadds, pubs };
}

async function main(): Promise<void> {
  const seg: TranscriptSegment = {
    segment_id: 'sess-uid:s1:0', speaker: 'Alice', speaker_key: 's1', text: 'hello world',
    start: 0, end: 1.2, language: 'en', completed: true, source: 'glow-bound', confidence: 0.97,
    words: [{ word: 'hello', start: 0, end: 0.5, probability: 0.99 }, { word: 'world', start: 0.6, end: 1.2 }],
  };

  // ── publish one segment → assert both legs ──
  {
    const { client, xadds, pubs } = fakeClient();
    const sink = createRedisTranscriptSink({ client, meetingId: 42 });
    await sink.publish(seg);

    // Leg 1 — durable stream
    check('xAdd: exactly one', xadds.length === 1, String(xadds.length));
    check('xAdd: key = transcription_segments', xadds[0]?.key === TRANSCRIPTION_STREAM, xadds[0]?.key);
    check('xAdd: id = *', xadds[0]?.id === '*', xadds[0]?.id);
    check('xAdd: single `payload` field', JSON.stringify(Object.keys(xadds[0]?.fields ?? {})) === JSON.stringify(['payload']), JSON.stringify(Object.keys(xadds[0]?.fields ?? {})));

    const payload = JSON.parse(xadds[0]!.fields.payload) as Record<string, unknown>;
    check('xAdd: payload type = transcription', payload.type === 'transcription', String(payload.type));
    // The collector ingest envelope: { type, meeting_id, segments:[…] } — meeting_id routes, the list drains.
    check('xAdd: payload carries meeting_id', payload.meeting_id !== undefined && payload.meeting_id !== null, String(payload.meeting_id));
    const segs = payload.segments as Array<Record<string, unknown>>;
    check('xAdd: payload.segments is a one-element list with the segment',
      Array.isArray(segs) && segs.length === 1 && segs[0]?.segment_id === seg.segment_id && segs[0]?.text === 'hello world',
      JSON.stringify(payload.segments));

    // segments[0] round-trips a transcript.v1-VALID segment (P8)
    check('xAdd: payload.segments[0] round-trips a transcript.v1-valid segment', !!validateSeg(segs?.[0]), ajv.errorsText(validateSeg.errors));

    // Leg 2 — live mutable channel
    check('publish: exactly one', pubs.length === 1, String(pubs.length));
    check('publish: channel = tc:meeting:42:mutable', pubs[0]?.channel === mutableChannel(42), pubs[0]?.channel);
    check('publish: channel matches the documented format', pubs[0]?.channel === 'tc:meeting:42:mutable', pubs[0]?.channel);
    const msg = JSON.parse(pubs[0]!.message) as { type: string; meeting: { id: unknown }; segment: TranscriptSegment };
    check('publish: type = transcript', msg.type === 'transcript', msg.type);
    check('publish: meeting.id threaded', msg.meeting.id === 42, String(msg.meeting.id));
    check('publish: segment carried verbatim', JSON.stringify(msg.segment) === JSON.stringify(seg));
    check('publish: nested segment is transcript.v1-valid', !!validateSeg(msg.segment), ajv.errorsText(validateSeg.errors));
  }

  // ── string meetingId (self-host fallback) → channel still well-formed ──
  {
    const { client, pubs } = fakeClient();
    const sink = createRedisTranscriptSink({ client, meetingId: 'abc-defg-hij' });
    await sink.publish(seg);
    check('string-id: channel = tc:meeting:abc-defg-hij:mutable', pubs[0]?.channel === 'tc:meeting:abc-defg-hij:mutable', pubs[0]?.channel);
  }

  // ── Teams/GMeet-compatible live envelope: same-id mutates, distinct pending ids coexist ──
  {
    const { client, pubs } = fakeClient();
    const sink = createRedisTranscriptSink({ client, meetingId: 42, liveEnvelope: 'speaker-snapshot' });
    const draftA = { ...seg, segment_id: 'csrc-201:1000', speaker: '', speaker_key: 'csrc:201', text: 'hello', completed: false };
    const draftAGrown = { ...draftA, text: 'hello world' };
    const draftB = { ...seg, segment_id: 'csrc-201:2000', speaker: '', speaker_key: 'csrc:201', text: 'next thought', completed: false };
    await sink.publish(draftA);
    await sink.publish(draftAGrown);
    await sink.publish(draftB);

    const first = JSON.parse(pubs[0]!.message);
    const grown = JSON.parse(pubs[1]!.message);
    const coexist = JSON.parse(pubs[2]!.message);
    check('snapshot: stable CSRC key is the replacement scope', first.speaker === 'csrc:201', String(first.speaker));
    check('snapshot: same id replaces its draft text', grown.pending.length === 1 && grown.pending[0].text === 'hello world', JSON.stringify(grown.pending));
    check('snapshot: distinct pending ids coexist', coexist.pending.length === 2, JSON.stringify(coexist.pending));

    await sink.publish({ ...draftAGrown, completed: true });
    const confirmed = JSON.parse(pubs[3]!.message);
    check('snapshot: confirmation replaces only its own draft',
      confirmed.confirmed.length === 1 && confirmed.confirmed[0].segment_id === draftA.segment_id
        && confirmed.pending.length === 1 && confirmed.pending[0].segment_id === draftB.segment_id,
      JSON.stringify(confirmed));

    await sink.retract?.([draftB.segment_id]);
    const withdrawal = JSON.parse(pubs[4]!.message);
    check('snapshot: retract announces the withdrawn ids on the mutable channel',
      withdrawal.type === 'transcript_retract' && JSON.stringify(withdrawal.segment_ids) === JSON.stringify([draftB.segment_id]),
      JSON.stringify(withdrawal));
    const cleared = JSON.parse(pubs[5]!.message);
    check('snapshot: retract publishes the surviving complete pending set',
      cleared.speaker === 'csrc:201' && cleared.confirmed.length === 0 && cleared.pending.length === 0,
      JSON.stringify(cleared));
  }

  // ── retract of a CONFIRMED id (in no pending map) still reaches the live channel ──
  // A timeout-promoted draft that a later ownership check rejects is confirmed, not pending; the
  // snapshot republish can withdraw nothing, so the id-addressed message is what clears the row.
  {
    const { client, pubs } = fakeClient();
    const sink = createRedisTranscriptSink({ client, meetingId: 42, liveEnvelope: 'speaker-snapshot' });
    const confirmed = { ...seg, segment_id: 'csrc-201:1000', speaker: '', speaker_key: 'csrc:201', completed: true };
    await sink.publish(confirmed);
    const before = pubs.length;

    await sink.retract?.([confirmed.segment_id]);
    check('confirmed-retract: exactly one live message', pubs.length === before + 1, String(pubs.length - before));
    const msg = JSON.parse(pubs[before]!.message);
    check('confirmed-retract: type = transcript_retract', msg.type === 'transcript_retract', String(msg.type));
    check('confirmed-retract: carries the segment id',
      JSON.stringify(msg.segment_ids) === JSON.stringify([confirmed.segment_id]), JSON.stringify(msg.segment_ids));
    check('confirmed-retract: meeting.id threaded', msg.meeting?.id === 42, String(msg.meeting?.id));
  }

  // ── retract/publish interleave: a publish that lands mid-retract must not resurrect the id ──
  // The transcriber retracts a draft and re-publishes the same speaker key in one synchronous
  // stack, and the pipeline fires both fire-and-forget onto one FIFO connection.
  {
    const xadds: Array<{ resolve: () => void }> = [];
    const pubs: string[] = [];
    const client: RedisTranscriptClient = {
      // Hold every XADD open so the retract is provably still mid-flight when the publish runs.
      xAdd() { return new Promise((resolve) => { xadds.push({ resolve: () => resolve('1-0') }); }); },
      async publish(_channel, message) { pubs.push(message); return 1; },
    };
    const sink = createRedisTranscriptSink({ client, meetingId: 42, liveEnvelope: 'speaker-snapshot' });

    const stale = { ...seg, segment_id: 'csrc-201:1000', speaker: '', speaker_key: 'csrc:201', text: 'stale', completed: false };
    const fresh = { ...seg, segment_id: 'csrc-201:3000', speaker: '', speaker_key: 'csrc:201', text: 'fresh', completed: false };
    const published = sink.publish(stale);
    xadds[0]!.resolve();
    await published;

    const retracting = sink.retract!([stale.segment_id]);   // fire-and-forget: XADD still pending
    const republishing = sink.publish(fresh);               // interleaves on the same speaker key
    xadds[1]!.resolve();
    xadds[2]!.resolve();
    await Promise.all([retracting, republishing]);

    const snapshots = pubs.map((m) => JSON.parse(m)).filter((m) => m.type === 'transcript');
    const carriesRetracted = snapshots.some(
      (m) => (m.pending ?? []).some((s: TranscriptSegment) => s.segment_id === stale.segment_id)
        && m.pending.some((s: TranscriptSegment) => s.segment_id === fresh.segment_id),
    );
    check('interleave: the mid-retract publish snapshots WITHOUT the retracted id', !carriesRetracted, JSON.stringify(snapshots));
    const last = snapshots[snapshots.length - 1];
    check('interleave: the surviving pending set is the fresh draft alone',
      last.pending.length === 1 && last.pending[0].segment_id === fresh.segment_id, JSON.stringify(last?.pending));
  }

  // ── the session signs every stream entry; the collector pins the same vector ──
  {
    // The fixture token is read from the contract's golden vector rather than repeated here as a
    // token-shaped literal (it is not a minted token; see golden/README.md).
    const token: string = SIGNED_ENTRY_VECTOR.token;
    const vector = entryAuth(token, '{"type":"transcription","meeting_id":42}');
    check('entryAuth: auth is the token without its signature', vector.auth === 'eyJhbGciOiJIUzI1NiJ9.eyJtZWV0aW5nX2lkIjo0Mn0', vector.auth);
    check('entryAuth: the pinned signature vector',
      vector.sig === 'ea8b616bd36e85dbc3f3c5aeb36f7bc2391f6a759d425355abfef2430516963d', vector.sig);
    check('entryAuth: no token, no fields', Object.keys(entryAuth(undefined, '{}')).length === 0);
    check('entryAuth: a malformed token, no fields', Object.keys(entryAuth('not-a-jwt', '{}')).length === 0);

    const { client, xadds } = fakeClient();
    const sink = createRedisTranscriptSink({ client, meetingId: 42, token });
    await sink.publish(seg);
    await sink.retract!(['sess-uid:s1:0']);
    for (const [i, call] of xadds.entries()) {
      const fields = call.fields;
      check(`signed entry ${i}: payload, auth and sig`, JSON.stringify(Object.keys(fields).sort()) === JSON.stringify(['auth', 'payload', 'sig']), JSON.stringify(Object.keys(fields)));
      check(`signed entry ${i}: sig covers this payload`,
        fields.sig === createHmac('sha256', token).update(fields.payload!).digest('hex'), fields.sig);
      check(`signed entry ${i}: the token itself is not in the entry`, !JSON.stringify(fields).includes('c2lnbmF0dXJl'));
    }
  }

  // ── progress: a signed stream entry the collector forwards, never a segment ──
  {
    const { client, xadds } = fakeClient();
    const token = 'eyJhbGciOiJIUzI1NiJ9.eyJtZWV0aW5nX2lkIjo1fQ.c2lnbmF0dXJl';
    const sink = createRedisTranscriptSink({ client, meetingId: 5, token });
    await sink.progress!({ backlog_s: 31.5, silence_s: 0.2, finishing: true });
    const p = JSON.parse(xadds[0]?.fields.payload ?? '{}');
    check('progress: one signed entry on the transcription stream', xadds.length === 1 && xadds[0].key === TRANSCRIPTION_STREAM && !!xadds[0].fields.sig, JSON.stringify(xadds));
    check('progress: type, meeting and numbers', p.type === 'transcription_progress' && p.meeting_id === 5 && p.backlog_s === 31.5 && p.silence_s === 0.2 && p.finishing === true, JSON.stringify(p));
  }

  // ── participant_refused: who asked to be left out, signed on the same stream, held until it is taken ──
  {
    const { client, xadds, pubs: publishes } = fakeClient();
    const token = 'eyJhbGciOiJIUzI1NiJ9.eyJtZWV0aW5nX2lkIjo1fQ.c2lnbmF0dXJl';
    let down = true;
    const flaky = { ...client, xAdd: async (k: string, i: string, f: Record<string, string>) => {
      if (down) { down = false; throw new Error('redis is away'); }
      return client.xAdd(k, i, f);
    } };
    const sink = createRedisTranscriptSink({ client: flaky, meetingId: 5, token, outbox: { retryMs: 1, log: () => {} } });
    await sink.participantRefused('Ada');
    await sink.settle!(500);
    check('participant_refused: sent again until taken, signed, as the contract has it', xadds.length === 1 && !!xadds[0].fields.sig
      && xadds[0].fields.payload === JSON.stringify({ type: 'participant_refused', meeting_id: 5, speaker: 'Ada' }), JSON.stringify(xadds));
    check('participant_refused: nothing on the live channel', publishes.length === 0, JSON.stringify(publishes));
  }

  // ── chat_send_result: the outcome of one chat send, signed on the same stream, nothing live ──
  {
    const { client, xadds, pubs: publishes } = fakeClient();
    const token = 'eyJhbGciOiJIUzI1NiJ9.eyJtZWV0aW5nX2lkIjo1fQ.c2lnbmF0dXJl';
    const sink = createRedisTranscriptSink({ client, meetingId: 5, token });
    await sink.chatSendResult({ id: 'req-1', posted: false, reason: 'not_landed' });
    await sink.chatSendResult({ id: 'req-2', posted: true });
    const [a, b] = xadds.map((x) => JSON.parse(x.fields.payload ?? '{}'));
    check('chat_send_result: two signed entries on the transcription stream',
      xadds.length === 2 && xadds.every((x) => x.key === TRANSCRIPTION_STREAM
        && x.fields.sig === createHmac('sha256', token).update(x.fields.payload!).digest('hex')), JSON.stringify(xadds));
    check('chat_send_result: a failure carries its reason',
      JSON.stringify(a) === JSON.stringify({ type: 'chat_send_result', meeting_id: 5, id: 'req-1', posted: false, reason: 'not_landed' }), JSON.stringify(a));
    check('chat_send_result: a posted line carries no reason',
      JSON.stringify(b) === JSON.stringify({ type: 'chat_send_result', meeting_id: 5, id: 'req-2', posted: true }), JSON.stringify(b));
    check('chat_send_result: nothing on the live channel', publishes.length === 0, JSON.stringify(publishes));
  }

  // ── act_result: a command the bot cannot carry out, signed on the same stream ──
  {
    const { client, xadds, pubs: publishes } = fakeClient();
    const token = 'eyJhbGciOiJIUzI1NiJ9.eyJtZWV0aW5nX2lkIjo1fQ.c2lnbmF0dXJl';
    await createRedisTranscriptSink({ client, meetingId: 5, token }).actResult({ action: 'screen_show', outcome: 'not_supported' });
    const x = xadds[0]!;
    check('act_result: one signed entry on the transcription stream, nothing on the live channel',
      xadds.length === 1 && publishes.length === 0 && x.key === TRANSCRIPTION_STREAM
        && x.fields.sig === createHmac('sha256', token).update(x.fields.payload!).digest('hex'));
    check('act_result: the command and its outcome',
      x.fields.payload === '{"type":"act_result","meeting_id":5,"action":"screen_show","outcome":"not_supported"}', x.fields.payload);
  }

  if (failed) { console.error(`\n❌ transcript-redis (L3): ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ transcript-redis (L3): XADDs the transcription_segments stream + PUBLISHes tc:meeting:{id}:mutable, payload round-trips a schema-valid transcript.v1 segment.');
}

void main();
