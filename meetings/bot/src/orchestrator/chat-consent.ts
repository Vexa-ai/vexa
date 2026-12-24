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
 * Only another participant's lines reach `onChat` — the chat readers skip the bot's own lines
 * (chat/reader.ts `rememberGmeetChatSent`, the Jitsi chat reader), so the notice can never stop its own bot.
 */
import type { ChatSendResult } from './ports.js';

/** The reason text a chat stop puts on the terminal event: `chat_stop:<the stop word as configured>`. */
export const CHAT_STOP_REASON_PREFIX = 'chat_stop:';

export interface ChatConsentOptions {
  /** The line posted once, on admission. Absent or blank: no notice. */
  notice?: string;
  /** Whole lines that make the bot leave, compared after normalizeChatLine. Absent or empty: chat never stops it. */
  stopWords?: string[];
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
  /** Feed one chat line from another participant. */
  onChat(sender: string, text: string): void;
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
        if (r.reason === 'unsupported_platform') return false;
        if (i < attempts) await sleep(retryDelayMs);
      }
      return false;
    },
    onChat(_sender: string, text: string): void {
      if (stoppedBy) return;
      const word = matchStopWord(text, opts.stopWords);
      if (!word) return;
      stoppedBy = word;
      log(`[bot] chat stop: a participant wrote "${word}"; leaving`);
      try { opts.stop(word); } catch (e) { log(`[bot] chat stop: stop threw: ${String(e)}`); }
    },
    get stoppedBy() { return stoppedBy; },
  };
}
