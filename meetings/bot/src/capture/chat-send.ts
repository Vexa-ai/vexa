/**
 * The bot writes a chat line, and says whether it showed in the meeting.
 */
import type { Page } from '@vexa/remote-browser';
import type { Invocation } from '../config/index.js';
import { matchStopWord } from '../orchestrator/chat-consent.js';
import type { ChatSendFailure, ChatSendResult } from '../orchestrator/ports.js';
import { meetingFrame } from './meeting-frame.js';
import { sendEmbeddedChat } from './gmeet-embedded-chat.js';

export interface ChatSender {
  /** Send `text` into the meeting chat. Resolves `sent: true` only once the line is in the meeting. */
  send(text: string): Promise<ChatSendResult>;
}

/** How long a sent line may take to show in the message list before the send is a failure. */
const LAND_WAIT_MS = Number(process.env.VEXA_GMEET_CHAT_LAND_WAIT_MS || 8000);

/** The longest one line may take, at least: a send may wait for its line to land three times (the trusted path, its
 *  check again after a step threw, then the page-side sender), so the limit grows with the land wait. The next line
 *  waits for it, since all of them go through the page's one text field. */
const LINE_LIMIT_MS = 45_000;
export const lineLimitFor = (landWaitMs: number): number => Math.max(LINE_LIMIT_MS, 3 * landWaitMs + 20_000);

/** A platform whose chat is written in a field of the page. The names are functions of the page's capture script. */
interface PanelSender {
  /** Open the panel, mark the field and the send button. */
  prepare: string;
  /** The last look at the filled field: null when it may go, else why not. */
  confirm?: string;
  /** Wait until the line shows. */
  landed: string;
  /** The whole send from inside the page, for when trusted input cannot run. */
  inPage?: string;
  /** The reader cannot always tell the bot's own line from somebody else's, so the bot must not write a stop word
   *  or a leave-out word. */
  noStopWord?: true;
  /** A line break in the field would send what stands before it, so the text goes out as one line. */
  oneLine?: true;
}

/** The same words with every line break made a space. */
const joinLines = (text: string): string => text.split(/[\r\n\v\f\u0085\u2028\u2029]+/).map((l) => l.trim()).filter(Boolean).join(' ');

const PANEL_SENDERS: Partial<Record<Invocation['platform'], PanelSender>> = {
  google_meet: { prepare: 'prepareGmeetChatSend', landed: 'awaitGmeetChatLanded', inPage: 'sendGmeetChatMessage' },
  zoom: {
    prepare: 'prepareZoomChatSend', confirm: 'confirmZoomChatSend', landed: 'awaitZoomChatLanded', inPage: 'sendZoomChatMessage',
    noStopWord: true,
  },
  // The editor takes no text from the page, so there is no send from inside it.
  teams: { prepare: 'prepareTeamsChatSend', landed: 'awaitTeamsChatLanded', noStopWord: true, oneLine: true },
};

/** What `prepare` answers. Without a `composer` nothing can be sent; `reason` says why when the page can tell. */
interface Prepared { composer: string | null; send: string | null; before: number; reason?: ChatSendFailure }

/** The trusted send: page-side lookup + marks, then Playwright input on the marks, then the landing check. Resolves the
 *  outcome, or null when the trusted path could not put the line out (the caller falls back to the page-side sender). */
async function sendTrusted(
  meeting: Page, how: PanelSender, text: string, landWaitMs: number, abandoned: () => boolean,
): Promise<ChatSendResult | null> {
  if (typeof (meeting as { locator?: unknown }).locator !== 'function') return null;
  let found: Prepared | null = null;
  const landed = () => meeting.evaluate(async ({ name, text, before, waitMs }) => {
    const u = (globalThis as any).VexaBrowserUtils;
    return u?.[name] ? !!(await u[name](text, before, waitMs)) : false;
  }, { name: how.landed, text, before: found?.before ?? 0, waitMs: landWaitMs });
  try {
    found = await meeting.evaluate(async ({ name, text }) => {
      const u = (globalThis as any).VexaBrowserUtils;
      if (!u?.[name]) return null;
      const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
      return await u[name](text, { log }) as Prepared;
    }, { name: how.prepare, text });
    if (!found) return null;
    if (!found.composer) return { sent: false, reason: found.reason ?? 'no_composer' };
    if (abandoned()) return { sent: false, reason: 'page_error' };
    const composer = meeting.locator('[data-vexa-chat-composer]').first();
    await composer.fill(text, { timeout: 5000 });
    if (how.confirm) {
      const refused = await meeting.evaluate(async ({ name, text }) =>
        await (globalThis as any).VexaBrowserUtils[name](text) as ChatSendFailure | null, { name: how.confirm, text });
      if (refused) {
        await composer.fill('', { timeout: 5000 }).catch(() => { /* the draft stays; the next send replaces it */ });
        return { sent: false, reason: refused };
      }
    }
    const send = meeting.locator('[data-vexa-chat-send]').first();
    // A send given up while it waited on the page types nothing more and presses nothing: the next line has the field.
    if (abandoned()) return { sent: false, reason: 'page_error' };
    let via: string;
    if (found.send && await send.isEnabled({ timeout: 2000 }).catch(() => false)) {
      await send.click({ timeout: 5000 });
      via = `trusted fill + click (composer via ${found.composer}, send via ${found.send})`;
    } else {
      await composer.press('Enter', { timeout: 5000 });
      via = `trusted fill + Enter (composer via ${found.composer}, send via ${found.send ?? 'none'})`;
    }
    if (await landed()) return { sent: true, via };
    console.error(`[bot] chat_send: ${via} — the line did not show in the message list within ${landWaitMs} ms`);
    return { sent: false, reason: 'not_landed' };
  } catch (e) {
    // A step threw. If the line is in the list anyway it went out; otherwise the page-side sender retries.
    if (found?.composer && await landed().catch(() => false)) return { sent: true, via: 'trusted (a step threw after the line went out)' };
    // The kind of the error only: its message may quote what was typed.
    console.error(`[bot] chat_send: trusted path failed (${e instanceof Error ? e.name : typeof e})`);
    return null;
  }
}

/** The page-side sender. Runs IN THE BROWSER; the platform's sender lives on the injected bundle. */
function sendInPage(meeting: Page, name: string, text: string, landWaitMs: number): Promise<ChatSendResult> {
  return meeting.evaluate(async ({ name, text, landWaitMs }): Promise<ChatSendResult> => {
    const u = (globalThis as any).VexaBrowserUtils;
    if (!u?.[name]) return { sent: false, reason: 'no_chat_api' };
    const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
    const res = await u[name](text, { log, landWaitMs });
    return res.ok ? { sent: true, via: `page-side ${res.send} (composer via ${res.composer})` } : { sent: false, reason: res.reason };
  }, { name, text, landWaitMs });
}

function sendThroughJitsi(meeting: Page, text: string, landWaitMs: number): Promise<ChatSendResult> {
  return meeting.evaluate(async ({ text, landWaitMs }): Promise<ChatSendResult> => {
    const u = (globalThis as any).VexaBrowserUtils;
    const post = u?.postJitsiChatMessage ? await u.postJitsiChatMessage(text, landWaitMs) : 'no_chat_api';
    if (post === 'shown') return { sent: true, via: 'jitsi conference API' };
    if (post === 'unseen') return { sent: true, via: 'jitsi conference API, not seen in the chat', unseen: true };
    return { sent: false, reason: post };
  }, { text, landWaitMs });
}

/**
 * The CHAT-SEND path — write a line into the meeting chat (acts.v1 `chat_send`).  // L4 (VM).
 *
 * Where the chat is a panel of the page (PANEL_SENDERS) the line goes out with TRUSTED input: the platform's `prepare`
 * opens the panel, finds the composer and its send button and marks them; Playwright then fills the marked composer and
 * clicks the marked button, or presses Enter when there is none to click. When that path cannot run (no Playwright
 * locator, or a step throws before the line went out), the page-side sender (DOM value + click / synthetic Enter) is the
 * fallback, where the platform has one: Teams has none, and its text goes out as one line. Either way the send counts only when the line shows in the message list. jitsi calls the conference's own
 * sendTextMessage and waits for the line to come back (postJitsiChatMessage). Not gated on voiceAgentEnabled: chat is a
 * text act, not a voice one. Every other platform reports `unsupported_platform`.
 *
 * One line at a time: a second one waits until the first is out, as both are typed in one field. A send that takes
 * longer than its limit (LINE_LIMIT_MS at least) is a `page_error`, and the next one goes once it has ended, or after
 * one more limit; the one given up types and presses nothing after that.
 *
 * The outcome is logged here (`chat_send: sent …` once the line is in the meeting, else
 * `chat_send_failed reason=<ChatSendFailure>`; never the text) and returned; the act handler (act-dispatch.ts) reports
 * it to meeting-api when the act carried an `id`.
 */
export function createChatSender(page: Page, inv: Invocation, opts: { landWaitMs?: number; lineLimitMs?: number; stepsMs?: number } = {}): ChatSender {
  const { platform } = inv;
  const landWaitMs = opts.landWaitMs ?? LAND_WAIT_MS;
  const panel = PANEL_SENDERS[platform];

  const deliver = async (asked: string, abandoned: () => boolean): Promise<ChatSendResult> => {
    if (!panel && platform !== 'jitsi') return { sent: false, reason: 'unsupported_platform' };
    const text = panel?.oneLine ? joinLines(asked) : asked;
    if (panel?.noStopWord && matchStopWord(text, [...inv.chatStopWords ?? [], ...inv.chatLeaveOutWords ?? []])) return { sent: false, reason: 'stop_word' };
    try {
      // Google Meet with continuous chat: the panel is a Google Chat frame the page-side sender cannot reach.
      if (platform === 'google_meet') {
        const embedded = await sendEmbeddedChat(page, text, landWaitMs, abandoned);
        if (embedded) return embedded;
      }
      const meeting = await meetingFrame(page, inv);
      if (!panel) return await sendThroughJitsi(meeting, text, landWaitMs);
      const trusted = await sendTrusted(meeting, panel, text, landWaitMs, abandoned);
      if (trusted) return trusted;
      if (abandoned()) return { sent: false, reason: 'page_error' };
      return panel.inPage ? await sendInPage(meeting, panel.inPage, text, landWaitMs) : { sent: false, reason: 'page_error' };
    } catch (e) {
      console.error(`[bot] chat_send: page-side send threw (${e instanceof Error ? e.name : typeof e})`);
      return { sent: false, reason: 'page_error' };
    }
  };

  // A page that stops answering ends that send, so the lines after it are not held for the rest of the meeting.
  const lineLimitMs = opts.lineLimitMs ?? (opts.stepsMs === undefined ? lineLimitFor(landWaitMs) : landWaitMs + opts.stepsMs);
  const report = (text: string, r: ChatSendResult): ChatSendResult => {
    if (r.sent) console.log(`[bot] chat_send: sent via ${r.via}, chars=${text.length}`);
    else console.error(`[bot] chat_send_failed reason=${r.reason} platform=${platform} chars=${text.length}`);
    return r;
  };
  /** Resolves when `work` settles, or after `ms`, whichever comes first. */
  const settledOrAfter = (work: Promise<unknown>, ms: number): Promise<void> => new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    work.then(() => { clearTimeout(timer); resolve(); }, () => { clearTimeout(timer); resolve(); });
  });
  let last: Promise<unknown> = Promise.resolve();
  return {
    send(text: string): Promise<ChatSendResult> {
      let attempt: Promise<ChatSendResult> | undefined;
      const sent = last.then(async () => {
        let givenUp = false;
        attempt = deliver(text, () => givenUp).then((r) => report(text, r));
        let timer: NodeJS.Timeout | undefined;
        const late = new Promise<ChatSendResult>((resolve) => {
          timer = setTimeout(() => { givenUp = true; resolve(report(text, { sent: false, reason: 'page_error' })); }, lineLimitMs);
        });
        try { return await Promise.race([attempt, late]); } finally { clearTimeout(timer); }
      });
      // A send past its limit may still be typing into the field: the next line waits for it to end, for one more limit
      // at most, so two lines are never typed at once while the page still answers.
      last = sent.then(() => undefined, () => undefined).then(() => attempt && settledOrAfter(attempt, lineLimitMs));
      return sent;
    },
  };
}
