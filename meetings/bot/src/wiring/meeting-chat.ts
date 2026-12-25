/**
 * The meeting's chat, read: each line becomes a transcript.v1 segment, and a line that asks the bot to leave ends the
 * session as a stop does. Such a line closes the gate first, so that nothing is captured while the bot leaves.
 */
import { readsChatFirst, type Invocation } from '../config/index.js';
import type { TranscriptSink } from '../orchestrator/ports.js';
import type { Orchestrator } from '../orchestrator/index.js';
import { CHAT_STOP_REASON_PREFIX, countsFrom, createChatConsent, type ChatLineFacts } from '../orchestrator/chat-consent.js';
import type { ChatSender, ChatSink } from '../capture/index.js';
import type { RefusalGate } from '../refusal/gate.js';
import { nameKey } from '../refusal/person-filter.js';

/** The reason text on the terminal event when the meeting had to be told first and could not be. */
export const NOTICE_NOT_POSTED = 'chat_notice_not_posted';
/** The same, when the chat had to be readable first and was not, or no longer is. */
export const CHAT_NOT_READABLE = 'chat_not_readable';

export interface MeetingChat {
  /** The bot was let in. A stop word written before does not count (orchestrator/chat-consent.ts). */
  letIn(): void;
  /** When it was let in, in epoch milliseconds. */
  readonly letInAt: number | undefined;
  /** From when a line counts as written after that, for a reader that judges it in the page. */
  readonly countsFrom: number | undefined;
  /** The chat shows a field to write in and no list: post the notice now, when the launch has one, as its line may bring
   *  the list. Resolves whether it is seen in the chat. `announce` does not post it again. */
  noList(): Promise<boolean>;
  /** The chat reader took its first look, with that many lines in the list. */
  onFirstLook(lines: number): void;
  /** One line of the chat. */
  onLine(sender: string, text: string, facts?: ChatLineFacts): void;
  /** Post the consent notice, when the launch has one, and open a gate that waits. `heard` is false when the capture,
   *  and with it the chat reader, did not start. When the meeting has to be told first, this resolves once the notice
   *  is posted and the gate open, or once the bot was told to leave because the notice could not be posted or no
   *  answer could be read. When only the chat has to be readable first, the gate opens as soon as it is.
   *  `onNotice` is told once whether the notice was seen in the chat, whoever has to wait for it. */
  announce(heard?: boolean, onNotice?: (seen: boolean) => void): Promise<void>;
  /** The chat had to be readable and no longer is: a line that says no would go unread, so the bot leaves. */
  lost(): void;
  /** Bind the stop. A stop line read before is applied at once. */
  onReady(run: Pick<Orchestrator, 'stop'>): void;
}

export function wireMeetingChat(
  inv: Invocation, transcript: TranscriptSink, sender: ChatSender,
  gate: Pick<RefusalGate, 'open' | 'closeAll' | 'state' | 'refuse' | 'isOut'>,
  /** Take a person who refused out of what is remembered of the meeting. */
  forget?: (name: string) => void,
  /** Tell the meetings API who refused, so that what they said before is erased after the meeting. */
  report?: (name: string) => Promise<void>,
): MeetingChat {
  let stop: ((why: string) => void) | null = null;
  let leaveFor: string | undefined;
  const leave = (why: string): void => { leaveFor ??= why; stop?.(leaveFor); };
  const stopFor = (word: string): void => {
    try { gate.closeAll('participant_refused'); } finally { leave(`${CHAT_STOP_REASON_PREFIX}${word}`); }
  };
  const consent = inv.chatNotice || inv.chatStopWords?.length || inv.chatLeaveOutWords?.length
    ? createChatConsent({
      notice: inv.chatNotice,
      stopWords: inv.chatStopWords,
      send: (t) => sender.send(t),
      stop: stopFor,
      leaveOutWords: inv.chatLeaveOutWords,
      // Whoever cannot be told apart from the others is respected all the same: the bot leaves.
      leaveOut: (name, word) => {
        if (nameKey(name)) report?.(name.trim()).catch((e) => console.error(`[bot] a refusal was not reported: ${String(e)}`));
        let left = false;
        try { left = gate.refuse(name); } catch (e) { console.error(`[bot] leaving a participant out failed: ${String(e)}`); }
        if (!left) { console.log('[bot] chat: a participant asked to be left out and cannot be; leaving'); stopFor(word); return; }
        forget?.(name);
        console.log('[bot] chat: a participant is left out from now on');   // not who
      },
    })
    : null;
  const lost = (): void => { try { gate.closeAll('chat_not_readable'); } finally { leave(CHAT_NOT_READABLE); } };
  let seq = 0;
  let letInAt: number | undefined;
  return {
    lost,
    letIn() {
      letInAt ??= Date.now();
      consent?.letIn(letInAt);
    },
    get letInAt() { return letInAt; },
    get countsFrom() { return letInAt === undefined ? undefined : countsFrom(letInAt); },
    noList: async () => await consent?.announce() ?? false,
    onFirstLook(lines) {
      const late = letInAt === undefined ? '' : ` ${((Date.now() - letInAt) / 1000).toFixed(1)} s after the bot was let in`;
      console.log(`[bot] chat: first look${late}, ${lines} line(s) stood there`);
    },
    // The sender is the speaker, the wall clock is the time (epoch seconds, like the audio lanes), and a chat line has
    // no draft: it is complete at once.
    onLine(sender, text, facts = {}) {
      consent?.onChat(sender, text, facts);
      // The line that said no is not kept, nor who wrote it, nor anything that person writes later.
      if (facts.unkept || gate.state !== 'open' || gate.isOut({ name: sender })) return;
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
      const chatFirst = readsChatFirst(inv);
      if (chatFirst && !heard) { onNotice(false); lost(); return; }
      if (!inv.chatNoticeFirst) {
        if (chatFirst) gate.open();
        void (consent?.announce() ?? Promise.resolve(false)).then((seen) => onNotice(heard && seen));
        return;
      }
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

/**
 * What the chat reader of each page tells the meeting's chat, for a meeting whose page may change once. The result starts
 * a page's reader with the sink made for that page.
 *
 * A reader reads from when the bot was let in, so that a line written while the pages change is not missed. The lines a
 * page before it read already are passed over once each. A page that is left no longer says that the chat is lost.
 * When the reader of a later page does not start and the chat has to be readable, the bot leaves; for the first page
 * `announce` does that.
 */
export function chatPerPage(chat: MeetingChat, inv: Invocation): <T>(start: (sink: ChatSink) => Promise<T>) => Promise<T> {
  const read = new Map<string, number>();
  const more = (lines: Map<string, number>, line: string, by: number): void => { lines.set(line, (lines.get(line) ?? 0) + by); };
  let inUse = 0;
  const sinkFor = (page: number): ChatSink => {
    const before = new Map(read);
    return {
      get countsFrom() { return chat.countsFrom; },
      onFirstLook: chat.onFirstLook,
      noList: chat.noList,
      onLine(sender, text, facts) {
        const line = JSON.stringify([sender, text]);
        if (before.get(line)) { more(before, line, -1); return; }
        more(read, line, 1);
        chat.onLine(sender, text, facts);
      },
      lost: () => { if (page === inUse) chat.lost(); },
    };
  };
  return async (start) => {
    const page = ++inUse;
    try { return await start(sinkFor(page)); } catch (e) {
      if (page > 1 && readsChatFirst(inv)) chat.lost();
      throw e;
    }
  };
}
