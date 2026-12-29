/**
 * Google Meet's embedded Google Chat: the in-call chat of a signed-in Workspace account whose host turned on
 * continuous chat ("Meeting messages are synced with a Google Chat conversation").
 *
 * In that layout the chat panel holds a cross-origin <iframe> (https://chat.google.com/.../embed/...). The page-side
 * reader and sender of gmeet-capture look for the composer and the message list in the Meet document, find neither,
 * and keep clicking the chat toggle, which closes the panel they just opened. A script of the Meet page cannot reach
 * into that frame, but Playwright can: this module finds the frame, reads its messages and writes in its composer
 * from the bot side.
 *
 * Message structure seen live (2026-12-29): each line is `[role="group"][data-id][data-user-id]`, its words are in
 * `[jsname="bgckF"]`, and `aria-labelledby` points at the sender's name. The composer is
 * `[role="textbox"][contenteditable="true"]` and the send button `button[jsname="GBTyxb"]`. The Meet toggle of the
 * panel (`button[data-panel-id="2"]`) says it is open with `aria-expanded="true"`, not `aria-pressed`.
 *
 * The classic chat panel (a guest bot, or a meeting without continuous chat) has no such frame: there nothing here
 * runs, and gmeet-capture's page-side reader and sender keep doing the work.
 */
import type { Page } from '@vexa/remote-browser';
import type { ChatSendResult } from '../orchestrator/ports.js';

/** The URL of the embedded Google Chat frame. */
const EMBED_URL = /^https:\/\/chat\.google\.com\/(?:u\/\d+\/)?(?:[^?]*\/)?embed\//;
/** The Meet button that opens and closes the chat panel. */
const TOGGLE = 'button[data-panel-id="2"]';
/** The composer and the send button inside the frame. */
const COMPOSER = '[role="textbox"][contenteditable="true"]';
const SEND = 'button[jsname="GBTyxb"]';

/** How long a text the bot sent stays recognisable as its own echo (ms). */
const OWN_TTL_MS = 120_000;
/** Poll interval of the reader (ms). */
const POLL_MS = Number(process.env.VEXA_GMEET_EMBEDDED_CHAT_POLL_MS || 1500);
/** How long the list must look the same before the lines on screen are taken as old (ms), and the longest wait. */
const SETTLE_MS = 2000;
const SETTLE_CAP_MS = 8000;
/** The least time between two clicks on the toggle to reopen the panel (ms). */
const REOPEN_MS = 8000;

/** A frame, as far as this module needs one. */
interface FrameLike {
  url(): string;
  evaluate<R, A>(fn: (arg: A) => R | Promise<R>, arg: A): Promise<R>;
  locator(selector: string): any;
}

/** One line of the embedded chat. */
interface Line { id: string; user: string; sender: string; text: string }

/** What the reader hands on. */
export interface EmbeddedChatSink {
  onLine?: (sender: string, text: string) => void;
  onFirstLook?: (lines: number) => void;
}

/** Per page: whether the meeting uses the embedded chat, and the reader's state. */
interface EmbeddedState {
  /** The embedded layout was seen in this meeting. */
  embedded: boolean;
  /** The first look was taken: lines seen from then on are new. */
  primed: boolean;
  /** When the reader last read the list (ms). */
  lastLook: number;
  /** The bot's own Google user id, learned from its first line that landed. */
  ownUserId: string | null;
  /** Texts the bot just sent (wordsOf) → when. */
  sent: Map<string, number>;
}
const states = new WeakMap<object, EmbeddedState>();
const stateOf = (page: Page): EmbeddedState => {
  let s = states.get(page as object);
  if (!s) {
    s = { embedded: false, primed: false, lastLook: 0, ownUserId: null, sent: new Map() };
    states.set(page as object, s);
  }
  return s;
};

/** What two texts are compared by: their letters and digits. The chat draws `*bold*`, lists and links without their
 *  marks. A text without any letter or digit (an emoji) is compared as it stands. */
const wordsOf = (t: string): string => t.replace(/[^\p{L}\p{N}]+/gu, '') || t.replace(/\s+/g, '');

/** The embedded chat frame of the page, when there is one. */
export function embeddedChatFrame(page: Page): FrameLike | null {
  const frames: FrameLike[] = (page as any).frames?.() ?? [];
  return frames.find((f) => EMBED_URL.test(f.url())) ?? null;
}

/** Whether this meeting's chat is the embedded Google Chat (seen at least once). */
export function usesEmbeddedChat(page: Page): boolean {
  return stateOf(page).embedded || !!embeddedChatFrame(page);
}

/** Whether a line somebody writes now would be read by the embedded reader. Null when the meeting does not use it. */
export function embeddedChatReading(page: Page): boolean | null {
  const s = stateOf(page);
  if (!s.embedded) return null;
  return s.primed && Date.now() - s.lastLook <= 3 * POLL_MS;
}

/** What the toggle says: true when open, false when closed, null when it says nothing or is not there. */
async function toggleOpen(page: Page): Promise<boolean | null> {
  return await page.evaluate((sel: string) => {
    // Runs in the page; the bot compiles without DOM types.
    const t = (globalThis as any).document.querySelector(sel);
    if (!t) return null;
    const v = t.getAttribute('aria-expanded') ?? t.getAttribute('aria-pressed');
    return v === 'true' ? true : v === 'false' ? false : null;
  }, TOGGLE).catch(() => null);
}

/** Open the chat panel when the toggle says it is closed, and wait for the frame's composer. */
async function openPanel(page: Page, waitMs: number): Promise<FrameLike | null> {
  if (await toggleOpen(page) === false) {
    await (page as any).locator(TOGGLE).first().click({ timeout: 5000 }).catch(() => { /* the next look tries again */ });
  }
  const until = Date.now() + waitMs;
  while (Date.now() < until) {
    const f = embeddedChatFrame(page);
    if (f && await f.locator(COMPOSER).first().isVisible().catch(() => false)) return f;
    await new Promise((r) => setTimeout(r, 300));
  }
  return null;
}

/** Every line in the frame's list, in order. Runs IN THE FRAME. */
function readLines(): Line[] {
  // The bot compiles without DOM types: the frame's document is reached through globalThis.
  const doc = (globalThis as any).document;
  const out: Line[] = [];
  for (const g of Array.from(doc.querySelectorAll('[role="group"][data-id][data-user-id]')) as any[]) {
    const words = g.querySelector('[jsname="bgckF"]');
    const text = (words?.innerText ?? '').replace(/\s+/g, ' ').trim();
    if (!text) continue;
    // The sender's name is the first labelled element that has text; a line in a run under one name may have none.
    let sender = '';
    for (const id of (g.getAttribute('aria-labelledby') || '').split(/\s+/)) {
      const el = id ? doc.getElementById(id) : null;
      const t = (el?.textContent ?? '').replace(/\s+/g, ' ').trim();
      if (t && t !== text) { sender = t; break; }
    }
    out.push({ id: g.getAttribute('data-id') || '', user: g.getAttribute('data-user-id') || '', sender, text });
  }
  return out;
}

/**
 * Read the embedded chat while the meeting lasts. Each new line from somebody else goes to the sink once.
 * Lines on screen at the first look were written before the bot came and are not handed on.
 * `stopPageReader` is called once when the embedded layout is seen, so the page-side reader stops clicking the toggle.
 */
export function startEmbeddedChatReader(
  page: Page, sink: EmbeddedChatSink, stopPageReader: () => Promise<void>, log: (m: string) => void = () => {},
): () => void {
  const s = stateOf(page);
  const seen = new Set<string>();
  const names = new Map<string, string>();   // user id → the last name shown for it
  let stopped = false;
  let lastReopen = 0;
  let lookBefore = '';
  let lookSince = 0;
  let firstLookAt = 0;

  const tick = async (): Promise<void> => {
    let frame = embeddedChatFrame(page);
    if (!frame) {
      if (!s.embedded) return;   // classic chat: the page-side reader does the work
      // The panel was closed (by a person, or a leftover click): open it again, not too often.
      if (Date.now() - lastReopen >= REOPEN_MS) {
        lastReopen = Date.now();
        log('embedded chat: panel closed, opening it');
        frame = await openPanel(page, 5000);
      }
      if (!frame) return;
    }
    if (!s.embedded) {
      s.embedded = true;
      log('embedded chat: Google Chat frame found, reading it from the bot side');
      await stopPageReader().catch(() => { /* the page may be busy; its reader is harmless once the panel is open */ });
    }
    if (await toggleOpen(page) === false && Date.now() - lastReopen >= REOPEN_MS) {
      lastReopen = Date.now();
      await openPanel(page, 5000);
    }
    const lines = await frame.evaluate(readLines, undefined).catch(() => null);
    if (!lines) return;
    s.lastLook = Date.now();
    if (!s.primed) {
      // The list fills in after the frame loads: wait until it looks the same for a moment.
      firstLookAt ||= Date.now();
      const look = `${lines.length}\u0000${lines[lines.length - 1]?.id ?? ''}`;
      if (look !== lookBefore) { lookBefore = look; lookSince = Date.now(); }
      if (Date.now() - lookSince < SETTLE_MS && Date.now() - firstLookAt < SETTLE_CAP_MS) return;
      for (const l of lines) { seen.add(l.id || l.text); if (l.sender) names.set(l.user, l.sender); }
      s.primed = true;
      log(`embedded chat: primed (${lines.length} line(s) already there)`);
      try { sink.onFirstLook?.(lines.length); } catch { /* never break capture */ }
      return;
    }
    const now = Date.now();
    for (const [t, at] of s.sent) if (now - at > OWN_TTL_MS) s.sent.delete(t);
    for (const l of lines) {
      const key = l.id || l.text;
      if (seen.has(key)) continue;
      seen.add(key);
      if (l.sender) names.set(l.user, l.sender);
      // The bot's own line: by its user id once known, until then by the words it just sent. A person may write the same.
      if (s.ownUserId ? l.user === s.ownUserId : s.sent.has(wordsOf(l.text))) continue;
      log(`embedded chat: a line of ${l.text.length} characters`);   // not who wrote it, nor what
      try { sink.onLine?.(l.sender || names.get(l.user) || 'Unknown', l.text); } catch { /* never break capture */ }
    }
  };

  let busy = false;
  const timer = setInterval(() => {
    if (stopped || busy) return;
    busy = true;
    tick().catch(() => { /* a closing page; the next tick tries again */ }).finally(() => { busy = false; });
  }, POLL_MS);
  return () => { stopped = true; clearInterval(timer); };
}

/**
 * Send one line in the embedded chat: type it in the composer and click send (Enter when the button is not there).
 * Counts as sent only once the line shows in the list. Returns null when this meeting does not use the embedded chat,
 * so the caller goes on with the page-side sender. A send given up (`abandoned`) types and presses nothing more.
 */
export async function sendEmbeddedChat(
  page: Page, text: string, landWaitMs: number, abandoned: () => boolean = () => false,
): Promise<ChatSendResult | null> {
  if (!usesEmbeddedChat(page)) return null;
  const s = stateOf(page);
  s.embedded = true;
  const frame = embeddedChatFrame(page) && await embeddedChatFrame(page)!.locator(COMPOSER).first().isVisible().catch(() => false)
    ? embeddedChatFrame(page)
    : await openPanel(page, 15_000);
  if (!frame) return { sent: false, reason: 'no_composer' };
  const words = wordsOf(text);
  const before = new Set(((await frame.evaluate(readLines, undefined).catch(() => [])) as Line[]).map((l) => l.id));
  const composer = frame.locator(COMPOSER).first();
  await composer.click({ timeout: 5000 });
  if (abandoned()) return { sent: false, reason: 'page_error' };
  await composer.fill(text, { timeout: 5000 });
  const send = frame.locator(SEND).first();
  const enabled = await send.isEnabled({ timeout: 2000 }).catch(() => false);
  if (abandoned()) return { sent: false, reason: 'page_error' };
  // Remembered before the line goes out, so the reader never hands the bot's own line on.
  s.sent.set(words, Date.now());
  let via: string;
  if (enabled) {
    await send.click({ timeout: 5000 });
    via = 'embedded Google Chat: fill + click';
  } else {
    await composer.press('Enter', { timeout: 5000 });
    via = 'embedded Google Chat: fill + Enter';
  }
  const until = Date.now() + landWaitMs;
  while (Date.now() < until) {
    const lines = (await frame.evaluate(readLines, undefined).catch(() => [])) as Line[];
    const mine = lines.find((l) => !before.has(l.id) && wordsOf(l.text) === words);
    if (mine) {
      if (mine.user) s.ownUserId = mine.user;
      return { sent: true, via };
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  return { sent: false, reason: 'not_landed' };
}
