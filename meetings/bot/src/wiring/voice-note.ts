/**
 * A voice note (#1783): no page and no admission. The note's redis stream is the capture; the lane, the speech-to-text
 * and the sinks are the meeting bot's own.
 *
 * | How the note ends | completion_reason |
 * |---|---|
 * | the end marker arrives | `stopped` |
 * | the stream goes idle | `left_alone` |
 */
import type { Invocation } from '../config/index.js';
import { teeActs } from '../orchestrator/index.js';
import { createActDispatch } from '../orchestrator/act-dispatch.js';
import {
  createVoiceNoteJoinDriver, createVoiceNotePipeline, createVoiceNoteSource, voiceNoteIdleMs, voiceNoteMaxActiveMs,
} from '../recording/voice-note.js';
import { createRedisAudioStreamReader, redisStreamClientFrom } from '../adapters/voice-note-redis.js';
import { pagelessControllers } from './meeting-backend.js';
import { engineFor, sourceDrivenAloneness, type SessionParts, type WiredSession } from './session.js';

export function wireVoiceNote(
  inv: Invocation, note: NonNullable<Invocation['voiceNote']>, parts: SessionParts,
  client = redisStreamClientFrom(inv.redisUrl, { session: parts.plane.redisSession }),
): WiredSession {
  const { plane } = parts;
  const engine = engineFor(inv, parts);
  plane.alsoQuit(client);
  const aloneness = sourceDrivenAloneness();
  let stopNote: (() => void) | undefined;
  const source = createVoiceNoteSource({
    reader: createRedisAudioStreamReader({ client, key: note.audioStream }),
    feed: (pcm, tsMs) => engine.feedAudio(0, note.speakerName, pcm, tsMs),
    onEnd: () => stopNote?.(),
    onIdle: () => aloneness.fire(),
    idleMs: voiceNoteIdleMs(inv),
    log: (m) => console.log(m),
  });
  const pipeline = createVoiceNotePipeline({ source, engine });
  console.log(`[bot] voice note: reading ${note.audioStream} (cap ${note.maxDurationSec}s)`);
  return {
    join: createVoiceNoteJoinDriver(),
    pipeline: {
      start: () => pipeline.start(),
      // The stream is read to its end before the lane flushes, and its connection is closed right then, before the
      // terminal report removes this bot's redis user: left open, it would reconnect with a refused login.
      async stop(budgetMs) { await pipeline.stop(budgetMs); await client.quit().catch(() => { /* best-effort */ }); },
      stopCapture: () => pipeline.stopCapture!(),
    },
    // Its language is set once, at the start.
    acts: teeActs(plane.acts, {
      'in-meeting': createActDispatch(pagelessControllers(inv.platform, plane.actAnswers, ['reconfigure'])),
    }),
    aloneness,
    maxActiveMs: voiceNoteMaxActiveMs(inv),
    onReady(run) { stopNote = () => run.stop('stopped'); },
  };
}
