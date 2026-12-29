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
const SETTLE_MS = Number(process.env.VEXA_GMEET_EMBEDDED_CHAT_SETTLE_MS || 2000);
const SETTLE_CAP_MS = 4 * SETTLE_MS;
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
  /** `unkept`: a line that may be from this meeting or not. A refusal in it counts, its text is not kept. */
  onLine?: (sender: string, text: string, facts?: { unkept?: boolean }) => void;
  onFirstLook?: (lines: number) => void;
}

/** Per page: whether the meeting uses the embedded chat, and the reader's state. */
interface EmbeddedState {
  /** The embedded layout was seen in this meeting. */
  embedded: boolean;
  /** The first look was taken: lines seen from then on are new. */
  primed: boolean;
  /** When the reader last read the list (ms), and how many lines stood in it. */
  lastLook: number;
  standing: number;
  /** Whether a line could be written then: the composer was on screen. */
  composer: boolean;
  /** Stops the page-side reader; null once it is stopped, or while no reader has started. */
  stopPageReader: (() => Promise<void>) | null;
  /** The bot's line that landed before the first look: what stands below it is new. */
  landed: string | null;
  /** The bot's own Google user id, learned from its first line that landed. */
  ownUserId: string | null;
  /** Texts the bot just sent (wordsOf) → when. */
  sent: Map<string, number>;
}
const states = new WeakMap<object, EmbeddedState>();
const stateOf = (page: Page): EmbeddedState => {
  let s = states.get(page as object);
  if (!s) {
    s = { embedded: false, primed: false, lastLook: 0, standing: 0, composer: false, stopPageReader: null, landed: null, ownUserId: null, sent: new Map() };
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

/** Whether a line somebody writes now would be read by the embedded reader: the composer is on screen, and at least
 *  one line stands in the list, as an empty one looks the same as one that is not loaded. Null when the meeting does not use the embedded chat. */
export function embeddedChatReading(page: Page): boolean | null {
  const s = stateOf(page);
  if (!s.embedded) return null;
  return s.primed && s.composer && s.standing > 0 && Date.now() - s.lastLook <= 3 * POLL_MS;
}

/** The embedded layout is in use: from here on the page-side reader must not click the toggle, which would close the
 *  panel. Called by whoever sees the layout first, the reader or a send. A page too busy to answer is asked again. */
async function takeOver(s: EmbeddedState): Promise<void> {
  s.embedded = true;
  const stop = s.stopPageReader;
  if (!stop) return;
  s.stopPageReader = null;
  await stop().catch(() => { s.stopPageReader ??= stop; });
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

/** The lines in the list, or null when it cannot be read. */
const linesOf = (frame: FrameLike): Promise<Line[] | null> => frame.evaluate(readLines, undefined).catch(() => null);
const keyOf = (l: Line): string => l.id || l.text;

/**
 * Read the embedded chat while the meeting lasts. Each new line from somebody else goes to the sink once.
 *
 * Continuous chat keeps its conversation between meetings, so most of the list may be older than this meeting. The
 * lines at the first look are old. So is a line that shows later above one of those, or with no line above it that was
 * read. An empty list is no first look: it looks the same as one that is not loaded, and `embeddedChatReading` says no
 * until a line stands in it. Where it stood empty for the whole wait and then lines come one at a time, somebody is most
 * likely writing them now: they are handed on as `unkept`, so that a refusal is heard. A history comes many at a time.
 *
 * When none of the lines that were read is in the list any more, it was drawn anew: a first look is taken again.
 *
 * `stopPageReader` is called once when the embedded layout is seen, so the page-side reader stops clicking the toggle.
 */
export function startEmbeddedChatReader(
  page: Page, sink: EmbeddedChatSink, stopPageReader: () => Promise<void>, log: (m: string) => void = () => {},
): () => void {
  const s = stateOf(page);
  s.stopPageReader = stopPageReader;
  s.primed = false;
  const seen = new Set<string>();
  const old = new Set<string>();   // of those, the lines from before the bot came
  const names = new Map<string, string>();   // user id → the last name shown for it
  let stopped = false;
  let lastReopen = 0;
  let lookBefore = '';
  let lookSince = 0;
  let firstLookAt = 0;
  let emptySince = 0;
  let linesLook = 0;       // how many lines the look before showed, until the first look is taken
  let oneByOne = false;    // the list stood empty for the whole wait, and lines came one at a time since

  // The bot's own line: by its user id once known, until then by the words it just sent. A person may write the same.
  const isOwn = (l: Line): boolean => (s.ownUserId ? l.user === s.ownUserId : s.sent.has(wordsOf(l.text)));
  const handOn = (l: Line, facts?: { unkept: boolean }): void => {
    log(`embedded chat: a line of ${l.text.length} characters${facts?.unkept ? ', not kept' : ''}`);   // not who wrote it, nor what
    try { sink.onLine?.(l.sender || names.get(l.user) || 'Unknown', l.text, facts); } catch { /* never break capture */ }
  };

  const tick = async (): Promise<void> => {
    let frame = embeddedChatFrame(page);
    if (!frame && !s.embedded) return;   // classic chat: the page-side reader does the work
    if (!s.embedded) log('embedded chat: Google Chat frame found, reading it from the bot side');
    await takeOver(s);
    if (!frame) {
      // The panel was closed (by a person, or a leftover click): open it again, not too often.
      if (Date.now() - lastReopen >= REOPEN_MS) {
        lastReopen = Date.now();
        log('embedded chat: panel closed, opening it');
        frame = await openPanel(page, 5000);
      }
      if (!frame) return;
    }
    if (await toggleOpen(page) === false && Date.now() - lastReopen >= REOPEN_MS) {
      lastReopen = Date.now();
      await openPanel(page, 5000);
    }
    const lines = await linesOf(frame);
    if (!lines) return;
    s.lastLook = Date.now();
    s.standing = lines.length;
    s.composer = await frame.locator(COMPOSER).first().isVisible().catch(() => false);
    if (!lines.length) {
      if (s.primed) return;
      emptySince ||= Date.now();
      linesLook = 0;
      oneByOne = Date.now() - emptySince >= SETTLE_CAP_MS;
      return;
    }
    if (s.primed && !lines.some((l) => seen.has(keyOf(l)))) {
      log('embedded chat: the list was drawn anew, taking a first look again');
      s.primed = false;
      lookBefore = '';
      firstLookAt = emptySince = 0;
      oneByOne = false;
    }
    if (!s.primed) {
      const others = lines.filter((l) => keyOf(l) !== s.landed).length;   // the bot's own may show in the same look
      if (others - linesLook > 1) oneByOne = false;
      linesLook = others;
      // The bot's own line that landed parts old from new. Without one, wait until the list looks the same for a moment.
      const own = s.landed === null ? -1 : lines.findIndex((l) => keyOf(l) === s.landed);
      if (own < 0) {
        firstLookAt ||= Date.now();
        const look = `${lines.length}\u0000${keyOf(lines[lines.length - 1])}`;
        if (look !== lookBefore) { lookBefore = look; lookSince = Date.now(); }
        if (Date.now() - lookSince < SETTLE_MS && Date.now() - firstLookAt < SETTLE_CAP_MS) return;
      }
      const standing = own < 0 ? lines : lines.slice(0, own + 1);
      for (const l of standing) {
        if (l.sender) names.set(l.user, l.sender);
        if (oneByOne && !seen.has(keyOf(l)) && !isOwn(l)) handOn(l, { unkept: true });
        seen.add(keyOf(l));
        old.add(keyOf(l));
      }
      s.primed = true;
      s.landed = null;
      log(`embedded chat: primed (${standing.length} line(s) already there)`);
      try { sink.onFirstLook?.(standing.length); } catch { /* never break capture */ }
    }
    const now = Date.now();
    for (const [t, at] of s.sent) if (now - at > OWN_TTL_MS) s.sent.delete(t);
    const firstSeen = lines.findIndex((l) => seen.has(keyOf(l)));
    const lastOld = lines.map((l) => old.has(keyOf(l))).lastIndexOf(true);
    for (const [i, l] of lines.entries()) {
      const key = keyOf(l);
      if (seen.has(key)) continue;
      seen.add(key);
      if (l.sender) names.set(l.user, l.sender);
      if (firstSeen < 0 || i < firstSeen || i < lastOld) { old.add(key); continue; }
      if (!isOwn(l)) handOn(l);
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

/** The lines that stand in the list before a send. An empty list may not be loaded yet, and one that has just shown may
 *  still fill in, so both are given time. Null when the list cannot be read. */
async function linesBefore(frame: FrameLike, s: EmbeddedState, abandoned: () => boolean): Promise<Line[] | null> {
  const start = Date.now();
  let look = '';
  let since = start;
  for (;;) {
    const lines = await linesOf(frame);
    if (lines?.length && s.primed) return lines;
    const now = Date.now();
    const is = lines ? `${lines.length}\u0000${lines.length ? keyOf(lines[lines.length - 1]) : ''}` : 'unreadable';
    if (is !== look) { look = is; since = now; }
    if (abandoned() || now - start >= SETTLE_CAP_MS || (lines?.length && now - since >= SETTLE_MS)) return lines;
    await new Promise((r) => setTimeout(r, Math.min(300, SETTLE_MS)));
  }
}

/**
 * Send one line in the embedded chat: type it in the composer and click send (Enter when the button is not there).
 * Counts as sent only once the line shows in the list below the lines that stood there: the same words from an earlier
 * meeting are not this line. Where none stood there for as long as linesBefore waits, it has to be the last one when lines
 * first show, with the composer empty again. One case stays open: a history that loads only after that wait, ends with
 * the same words, and a chat that emptied the composer and still lost the line. Returns null when this meeting does not use the embedded chat,
 * so the caller goes on with the page-side sender. A send given up (`abandoned`) types and presses nothing more.
 */
export async function sendEmbeddedChat(
  page: Page, text: string, landWaitMs: number, abandoned: () => boolean = () => false,
): Promise<ChatSendResult | null> {
  if (!usesEmbeddedChat(page)) return null;
  const s = stateOf(page);
  await takeOver(s);
  const frame = embeddedChatFrame(page) && await embeddedChatFrame(page)!.locator(COMPOSER).first().isVisible().catch(() => false)
    ? embeddedChatFrame(page)
    : await openPanel(page, 15_000);
  if (!frame) return { sent: false, reason: 'no_composer' };
  const words = wordsOf(text);
  const stood = await linesBefore(frame, s, abandoned);
  if (!stood || abandoned()) return { sent: false, reason: 'page_error' };
  const composer = frame.locator(COMPOSER).first();
  await composer.click({ timeout: 5000 });
  if (abandoned()) return { sent: false, reason: 'page_error' };
  await composer.fill(text, { timeout: 5000 });
  const send = frame.locator(SEND).first();
  const enabled = await send.isEnabled({ timeout: 2000 }).catch(() => false);
  // Read again: what loaded or was written while the bot typed stood there before its line too.
  const before = new Set((await linesOf(frame) ?? stood).map(keyOf));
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
    const lines = await linesOf(frame) ?? [];
    const isMine = (l: Line): boolean => wordsOf(l.text) === words;
    let mine: Line | undefined;
    if (before.size) {
      const last = lines.map((l) => before.has(keyOf(l))).lastIndexOf(true);
      if (last >= 0) mine = lines.slice(last + 1).find(isMine);
    } else if (lines.length && isMine(lines[lines.length - 1])) {
      if (!(await composer.innerText({ timeout: 1000 }).catch(() => '')).trim()) mine = lines[lines.length - 1];
    } else {
      for (const l of lines) before.add(keyOf(l));   // somebody wrote first, or the history loaded: its line comes below
    }
    if (mine) {
      if (mine.user) s.ownUserId = mine.user;
      if (!s.primed) s.landed = keyOf(mine);
      return { sent: true, via };
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  return { sent: false, reason: 'not_landed' };
}
