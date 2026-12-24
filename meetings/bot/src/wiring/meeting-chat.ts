/**
 * The meeting's chat, read: each line becomes a transcript.v1 segment, and a line that asks the bot to leave ends the
 * session as a stop does. Such a line closes the gate first, so that nothing is captured while the bot leaves.
 */
import type { Invocation } from '../config/index.js';
import type { TranscriptSink } from '../orchestrator/ports.js';
import type { Orchestrator } from '../orchestrator/index.js';
import { CHAT_STOP_REASON_PREFIX, createChatConsent } from '../orchestrator/chat-consent.js';
import type { ChatSender } from '../capture/index.js';
import type { RefusalGate } from '../refusal/gate.js';

export interface MeetingChat {
  /** One line another participant wrote. */
  onLine(sender: string, text: string): void;
  /** Post the consent notice, when the launch has one. */
  announce(): void;
  /** Bind the stop. A stop line read before is applied at once. */
  onReady(run: Pick<Orchestrator, 'stop'>): void;
}

export function wireMeetingChat(
  inv: Invocation, transcript: TranscriptSink, sender: ChatSender, gate: Pick<RefusalGate, 'closeAll' | 'state'>,
): MeetingChat {
  let stop: ((word: string) => void) | null = null;
  const consent = inv.chatNotice || inv.chatStopWords?.length
    ? createChatConsent({
      notice: inv.chatNotice,
      stopWords: inv.chatStopWords,
      send: (t) => sender.send(t),
      stop: (word) => { try { gate.closeAll('participant_refused'); } finally { stop?.(word); } },
    })
    : null;
  let seq = 0;
  return {
    // The sender is the speaker, the wall clock is the time (epoch seconds, like the audio lanes), and a chat line has
    // no draft: it is complete at once.
    onLine(sender, text) {
      consent?.onChat(sender, text);
      if (gate.state === 'closed') return;   // the line that said no is not kept, nor who wrote it
      const nowMs = Date.now();
      void transcript.publish({
        segment_id: `${inv.connectionId ?? 'session'}:chat:${nowMs}:${seq++}`,
        speaker: sender,
        speaker_key: `chat:${sender}`,
        text,
        start: nowMs / 1000,
        end: nowMs / 1000,
        completed: true,
        source: 'chat',
        absolute_start_time: new Date(nowMs).toISOString(),
        absolute_end_time: new Date(nowMs).toISOString(),
      }).catch((e) => console.error(`[bot] chat publish rejected: ${String(e)}`));
    },
    announce() { if (consent) void consent.announce(); },
    onReady(run) {
      stop = (word) => run.stop('stopped', `${CHAT_STOP_REASON_PREFIX}${word}`);
      if (consent?.stoppedBy) stop(consent.stoppedBy);
    },
  };
}
