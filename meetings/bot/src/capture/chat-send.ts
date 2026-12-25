/**
 * The bot writes a chat line, and says whether it showed in the meeting.
 */
import type { Page } from '@vexa/remote-browser';
import type { Invocation } from '../config/index.js';
import type { ChatSendResult } from '../orchestrator/ports.js';
import { meetingFrame } from './meeting-frame.js';

export interface ChatSender {
  /** Send `text` into the meeting chat. Resolves `sent: true` only once the line is in the meeting. */
  send(text: string): Promise<ChatSendResult>;
}

/** How long a sent line may take to show in the message list before the send is a failure. */
const GMEET_CHAT_LAND_WAIT_MS = Number(process.env.VEXA_GMEET_CHAT_LAND_WAIT_MS || 8000);

/** The longest one line may take, at least: a send may wait for its line to land twice, once per path, so the limit
 *  grows with the land wait. The next line waits for it, since all of them go through the page's one text field. */
const LINE_LIMIT_MS = 45_000;
const lineLimitFor = (landWaitMs: number): number => Math.max(LINE_LIMIT_MS, 2 * landWaitMs + 20_000);

/** What went wrong, without the call log below it: Playwright writes the text it was typing there. */
const firstLine = (e: unknown): string => String(e).split('\n', 1)[0];

/** google_meet's trusted send: page-side lookup + marks, then Playwright input on the marks, then the
 *  landing check. Resolves the outcome, or null when the trusted path could not put the line out (the
 *  caller falls back to the page-side sender). */
async function sendGmeetTrusted(page: Page, text: string, landWaitMs: number): Promise<ChatSendResult | null> {
  if (typeof (page as { locator?: unknown }).locator !== 'function') return null;
  let found: { composer: string | null; send: string | null; before: number } | null = null;
  const landed = () => page.evaluate(async ({ text, before, waitMs }) => {
    const u = (globalThis as any).VexaBrowserUtils;
    return u?.awaitGmeetChatLanded ? !!(await u.awaitGmeetChatLanded(text, before, waitMs)) : false;
  }, { text, before: found?.before ?? 0, waitMs: landWaitMs });
  try {
    found = await page.evaluate(async (text: string) => {
      const u = (globalThis as any).VexaBrowserUtils;
      if (!u?.prepareGmeetChatSend) return null;
      const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
      return await u.prepareGmeetChatSend(text, { log }) as { composer: string | null; send: string | null; before: number };
    }, text);
    if (!found) return null;
    if (!found.composer) return { sent: false, reason: 'no_composer' };
    const composer = page.locator('[data-vexa-chat-composer]').first();
    await composer.fill(text, { timeout: 5000 });
    const send = page.locator('[data-vexa-chat-send]').first();
    let how: string;
    if (found.send && await send.isEnabled({ timeout: 2000 }).catch(() => false)) {
      await send.click({ timeout: 5000 });
      how = `trusted fill + click (composer via ${found.composer}, send via ${found.send})`;
    } else {
      await composer.press('Enter', { timeout: 5000 });
      how = `trusted fill + Enter (composer via ${found.composer}, send via ${found.send ?? 'none'})`;
    }
    if (await landed()) return { sent: true, via: how };
    console.error(`[bot] chat_send: ${how} — the line did not show in the message list within ${landWaitMs} ms`);
    return { sent: false, reason: 'not_landed' };
  } catch (e) {
    // A step threw. If the line is in the list anyway it went out; otherwise the page-side sender retries.
    if (found?.composer && await landed().catch(() => false)) return { sent: true, via: 'trusted (a step threw after the line went out)' };
    console.error(`[bot] chat_send: trusted path failed, falling back to the page-side sender: ${firstLine(e)}`);
    return null;
  }
}

/**
 * The CHAT-SEND path — write a line into the meeting chat (acts.v1 `chat_send`).  // L4 (VM).
 *
 * google_meet sends with TRUSTED input: the page-side prepareGmeetChatSend opens the panel, finds the
 * visible composer and its send button by structure (language-independent, never a hidden field or
 * reCAPTCHA's — see chat/reader.ts) and marks them; Playwright then fills the marked composer and
 * clicks the marked button, or presses Enter when the row has no identifiable button. When that path
 * cannot run (no Playwright locator, or a step throws before the line went out), the page-side
 * sendGmeetChatMessage (DOM value + click / synthetic Enter) is the fallback. Either way the send
 * counts only when the line shows in Meet's message list (awaitGmeetChatLanded). jitsi calls the
 * conference's own sendTextMessage and waits for the line to come back (postJitsiChatMessage). Not gated on voiceAgentEnabled: chat is a
 * text act, not a voice one. Every other platform reports `unsupported_platform`.
 *
 * The outcome is logged here (`chat_send: sent …` once the line is in the meeting, else
 * `chat_send_failed reason=<ChatSendFailure>`) and returned; the act handler (act-dispatch.ts) reports
 * it to meeting-api when the act carried an `id`.
 */
export function createChatSender(page: Page, inv: Invocation, opts: { landWaitMs?: number; lineLimitMs?: number } = {}): ChatSender {
  const platform = inv.platform;
  const landWaitMs = opts.landWaitMs ?? GMEET_CHAT_LAND_WAIT_MS;
  const report = (text: string, r: ChatSendResult): ChatSendResult => {
    if (r.sent) console.log(`[bot] chat_send: sent via ${r.via} chars=${text.length}`);
    else console.error(`[bot] chat_send_failed reason=${r.reason} platform=${platform} chars=${text.length}`);
    return r;
  };
  const sendNow = async (text: string): Promise<ChatSendResult> => {
    if (platform !== 'google_meet' && platform !== 'jitsi') return report(text, { sent: false, reason: 'unsupported_platform' });
    const trusted = platform === 'google_meet' ? await sendGmeetTrusted(page, text, landWaitMs) : null;
    if (trusted) return report(text, trusted);
    // Runs IN THE BROWSER; the platform's sender lives on the injected bundle.
    const r = await (await meetingFrame(page, inv)).evaluate(async ({ text, platform, landWaitMs }): Promise<ChatSendResult> => {
      const u = (globalThis as any).VexaBrowserUtils;
      const log = (m: string) => (globalThis as any).logBot?.('[ChatSend] ' + m);
      if (platform === 'google_meet') {
        if (!u?.sendGmeetChatMessage) return { sent: false, reason: 'no_chat_api' };
        const res = await u.sendGmeetChatMessage(text, { log, landWaitMs });
        return res.ok ? { sent: true, via: `page-side ${res.send} (composer via ${res.composer})` } : { sent: false, reason: res.reason };
      }
      const post = u?.postJitsiChatMessage ? await u.postJitsiChatMessage(text, landWaitMs) : 'no_chat_api';
      if (post === 'shown') return { sent: true, via: 'jitsi conference API' };
      if (post === 'unseen') return { sent: true, via: 'jitsi conference API, not seen in the chat', unseen: true };
      return { sent: false, reason: post };
    }, { text, platform, landWaitMs }).catch((e): ChatSendResult => {
      console.error(`[bot] chat_send: page-side send threw: ${firstLine(e)}`);
      return { sent: false, reason: 'page_error' };
    });
    return report(text, r);
  };
  const lineLimitMs = opts.lineLimitMs ?? lineLimitFor(landWaitMs);
  /** Resolves when `work` settles, or after `ms`, whichever comes first. */
  const settledOrAfter = (work: Promise<unknown>, ms: number): Promise<void> => new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    work.then(() => { clearTimeout(timer); resolve(); }, () => { clearTimeout(timer); resolve(); });
  });
  let last: Promise<unknown> = Promise.resolve();
  return {
    send(text) {
      let attempt: Promise<ChatSendResult> | undefined;
      const sent = last.then(async () => {
        attempt = sendNow(text);
        let timer: NodeJS.Timeout | undefined;
        const late = new Promise<ChatSendResult>((resolve) => {
          timer = setTimeout(() => resolve(report(text, { sent: false, reason: 'page_error' })), lineLimitMs);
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
