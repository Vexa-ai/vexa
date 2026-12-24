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

/** The reason text on the terminal event when the meeting had to be told first and could not be. */
export const NOTICE_NOT_POSTED = 'chat_notice_not_posted';

export interface MeetingChat {
  /** One line another participant wrote. */
  onLine(sender: string, text: string): void;
  /** Post the consent notice, when the launch has one. When the meeting has to be told first, this resolves once the
   *  notice is posted and the gate open, or once the bot was told to leave because it could not be posted, or because
   *  no answer could be read: `heard` is false when the capture, and with it the chat reader, did not start.
   *  `onNotice` is told once whether the notice was seen in the chat, whoever has to wait for it. */
  announce(heard?: boolean, onNotice?: (seen: boolean) => void): Promise<void>;
  /** Bind the stop. A stop line read before is applied at once. */
  onReady(run: Pick<Orchestrator, 'stop'>): void;
}

export function wireMeetingChat(
  inv: Invocation, transcript: TranscriptSink, sender: ChatSender, gate: Pick<RefusalGate, 'open' | 'closeAll' | 'state'>,
): MeetingChat {
  let stop: ((why: string) => void) | null = null;
  let leaveFor: string | undefined;
  const leave = (why: string): void => { leaveFor ??= why; stop?.(leaveFor); };
  const consent = inv.chatNotice || inv.chatStopWords?.length
    ? createChatConsent({
      notice: inv.chatNotice,
      stopWords: inv.chatStopWords,
      send: (t) => sender.send(t),
      stop: (word) => { try { gate.closeAll('participant_refused'); } finally { leave(`${CHAT_STOP_REASON_PREFIX}${word}`); } },
    })
    : null;
  let seq = 0;
  return {
    // The sender is the speaker, the wall clock is the time (epoch seconds, like the audio lanes), and a chat line has
    // no draft: it is complete at once.
    onLine(sender, text) {
      consent?.onChat(sender, text);
      if (gate.state !== 'open') return;     // the line that said no is not kept, nor who wrote it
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
    async announce(heard = true, onNotice = () => {}) {
      if (!inv.chatNoticeFirst) { void (consent?.announce() ?? Promise.resolve(false)).then((seen) => onNotice(heard && seen)); return; }
      const told = heard && await consent?.announce() === true;
      onNotice(told);
      if (gate.state === 'closed') return;   // somebody said no meanwhile
      if (told) { gate.open(); return; }
      try { gate.closeAll('notice_not_posted'); } finally { leave(NOTICE_NOT_POSTED); }
    },
    onReady(run) {
      stop = (why) => run.stop('stopped', why);
      if (leaveFor) stop(leaveFor);
    },
  };
}
