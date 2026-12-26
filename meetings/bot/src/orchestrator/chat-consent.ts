/**
 * Chat consent — the bot says who it is in the meeting chat the moment it is admitted, and leaves when
 * another participant writes one of the stop words it was given. Both are opt-in per bot
 * (invocation.v1 `chatNotice`, `chatStopWords`); with neither set this does nothing.
 *
 * Why in the bot and not in the caller: a notice that waits on the caller's polling can come late or not
 * at all, and a "stop" that waits on it can be missed while the caller is down. Here the notice goes out
 * as soon as the bot is seated, and a stop line ends the bot at once — the caller learns of it from the
 * terminal lifecycle event (`completed`, `completion_reason: stopped`, `reason: chat_stop:<word>`).
 *
 * Pure: the sender, the stop and the sleep are injected, so it is tested offline (chat-consent.test.ts).
 *
 * WHICH LINES CAN STOP THE BOT, on every platform (`canStop`): a line written after the bot was let in. Where the page
 * gives a line's time, the time decides. Where it does not, the line's place does: one that stood in the list at the chat
 * reader's first look cannot stop the bot, and one that appears later can, whether or not a notice was posted. A reader of a
 * list that keeps only a part of itself in the page says so of an old line that scrolls into view, too.
 *
 * On Teams the page's reader applies the same rule itself, with the time from `countsFrom`, and hands over only lines that
 * count (modules/teams-capture/README.md).
 *
 * The bot's own lines never stop it. On Google Meet and Teams the chat readers skip them, and on Jitsi the reader of the
 * app's state does; Jitsi's page reader, used when that state is not there, does not. On Zoom every line is looked
 * at, whoever's name it stands under. On Teams and Zoom the chat sender refuses to write a line that is a stop word
 * or a leave-out word (capture/chat-send.ts).
 */
import type { ChatSendResult } from './ports.js';

/** What a chat reader knows of a line beside its sender and text. */
export interface ChatLineFacts {
  /** When it was written, in epoch milliseconds, where the page says so to a machine. */
  at?: number;
  /** It stood in the list at the reader's first look, or scrolled into view above lines that did. */
  standing?: boolean;
  /** It is no line to keep: from before the reader came, or the bot's own. */
  unkept?: boolean;
}

/** The clock that gives a line its time and the bot's own may differ by seconds. A line this much older than the moment
 *  the bot was let in still counts: a stop word is rather heard once too often than missed. */
const CLOCK_SLACK_MS = 5000;

/** The time from which a line counts as written after the bot was let in. */
export const countsFrom = (letInAt: number): number => letInAt - CLOCK_SLACK_MS;

/** Whether a line was written after the bot was let in, so that a stop word in it counts. */
export function canStop({ at, standing }: ChatLineFacts, letInAt: number | undefined): boolean {
  if (at !== undefined && letInAt !== undefined) return at >= countsFrom(letInAt);
  return standing !== true;
}

/** The reason text a chat stop puts on the terminal event: `chat_stop:<the stop word as configured>`. */
export const CHAT_STOP_REASON_PREFIX = 'chat_stop:';

export interface ChatConsentOptions {
  /** The line posted once, on admission. Absent or blank: no notice. */
  notice?: string;
  /** Whole lines that make the bot leave, compared after normalizeChatLine. Absent or empty: chat never stops it. */
  stopWords?: string[];
  /** Whole lines that leave their writer out while the bot stays, compared the same way. A stop word goes first. */
  leaveOutWords?: string[];
  /** Leave this person out. */
  leaveOut?: (sender: string, word: string) => void;
  /** The meeting-chat sender (capture/chat-send.ts). */
  send: (text: string) => Promise<ChatSendResult>;
  /** End the meeting; called at most once, with the stop word that matched. */
  stop: (word: string) => void;
  log?: (message: string) => void;
  /** Tries for the notice: Meet's chat panel may not be ready the instant the bot is admitted. */
  attempts?: number;
  retryDelayMs?: number;
  sleep?: (ms: number) => Promise<void>;
}

export interface ChatConsent {
  /** Post the notice (with retries). Resolves true once it was seen in the meeting's chat, false otherwise; never
   *  throws. */
  announce(): Promise<boolean>;
  /** The bot was let in: what was written before cannot stop it. */
  letIn(at: number): void;
  /** Feed one chat line. */
  onChat(sender: string, text: string, facts?: ChatLineFacts): void;
  /** The stop word that ended the meeting, if one did. */
  readonly stoppedBy: string | undefined;
}

/** Lower case, NFC, punctuation and symbols to spaces, runs of space to one, trimmed: "Stop!" → "stop". */
export function normalizeChatLine(text: string): string {
  return text.normalize('NFC').toLowerCase().replace(/[\p{P}\p{S}]+/gu, ' ').replace(/\s+/g, ' ').trim();
}

/** The configured stop word a line IS (the whole line, after normalizing), or undefined. A line that only
 *  contains a stop word ("don't stop now") is not a stop. */
export function matchStopWord(text: string, stopWords: readonly string[] | undefined): string | undefined {
  if (!stopWords?.length) return undefined;
  const line = normalizeChatLine(text);
  if (!line) return undefined;
  return stopWords.find((w) => normalizeChatLine(w) === line);
}

export function createChatConsent(opts: ChatConsentOptions): ChatConsent {
  const log = opts.log ?? ((m: string) => console.log(m));
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const attempts = Math.max(1, opts.attempts ?? 3);
  const retryDelayMs = opts.retryDelayMs ?? 3000;
  let stoppedBy: string | undefined;
  let announced = false;
  let seen = false;
  let letInAt: number | undefined;

  return {
    async announce(): Promise<boolean> {
      const notice = opts.notice?.trim();
      if (!notice || announced) return seen;
      for (let i = 1; i <= attempts; i++) {
        if (stoppedBy) return false;
        let r: ChatSendResult;
        try { r = await opts.send(notice); } catch (e) { r = { sent: false, reason: 'page_error' }; log(`[bot] chat notice: send threw: ${String(e)}`); }
        if (r.sent) {
          announced = true;
          seen = !r.unseen;
          log(`[bot] chat notice: posted (try ${i})${r.unseen ? ', not seen in the chat' : ''}`);
          return seen;
        }
        log(`[bot] chat notice: not posted (try ${i}/${attempts}, reason=${r.reason})`);
        if (r.reason === 'unsupported_platform' || r.reason === 'stop_word') return false;   // no later try could differ
        if (i < attempts) await sleep(retryDelayMs);
      }
      return false;
    },
    letIn(at: number): void { letInAt ??= at; },
    onChat(sender: string, text: string, facts: ChatLineFacts = {}): void {
      if (stoppedBy) return;
      const word = matchStopWord(text, opts.stopWords);
      const out = word ? undefined : matchStopWord(text, opts.leaveOutWords);
      if (!word && !out) return;
      if (!canStop(facts, letInAt)) {
        log(`[bot] chat stop: a ${word ? 'stop' : 'leave-out'} word from before the bot was let in does not count`);
        return;
      }
      if (!word) {
        opts.leaveOut?.(sender, out!);
        return;
      }
      stoppedBy = word;
      log(`[bot] chat stop: a participant wrote "${word}"; leaving`);
      try { opts.stop(word); } catch (e) { log(`[bot] chat stop: stop threw: ${String(e)}`); }
    },
    get stoppedBy() { return stoppedBy; },
  };
}
