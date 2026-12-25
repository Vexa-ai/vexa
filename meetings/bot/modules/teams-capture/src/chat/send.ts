/**
 * Write a line into the meeting's main chat, by the host's own keyboard and mouse.
 *
 * Teams' composer is a rich-text editor that keeps its own model and ignores text put into its element, so the page
 * only prepares: it opens the panel, marks the composer and the send button, and later says whether the line landed.
 */
import { readTeamsChatLines, type TeamsChatLine } from './message.js';
import { rememberTeamsChatSent } from './own-lines.js';
import {
  findTeamsChatPane, findTeamsChatSendButton, openTeamsChatPanel, whyNoTeamsChat, type TeamsChatBarrier, type TeamsChatHit,
} from './panel.js';
import { normalize } from './text.js';

/** Attributes the host addresses the composer and the send button by. */
export const TEAMS_CHAT_COMPOSER_MARK = 'data-vexa-chat-composer';
export const TEAMS_CHAT_SEND_MARK = 'data-vexa-chat-send';

export interface TeamsChatSendPrepared {
  /** What found the composer, or null: there is nothing to write in. */
  composer: string | null;
  /** What found the send button, or null: press Enter in the composer. */
  send: string | null;
  /** How many lines reading the text stand in the list already. */
  before: number;
  /** Why there is no composer: `no_composer` is a chat that shows its lines and takes none. */
  barrier: TeamsChatBarrier | 'no_composer' | null;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Lines that read `text`, but for another person's and for one Teams could not send. */
function linesReading(text: string): TeamsChatLine[] {
  const list = findTeamsChatPane().list?.el;
  const want = normalize(text);
  return list ? readTeamsChatLines(list).filter((l) => l.text === want && l.drawnAs !== 'others' && !l.failed) : [];
}

/** The ids of the lines that stood there when the text was prepared: a list may let an old line go as a new one comes,
 *  and the count stays the same. */
let standing: { text: string; ids: Set<string>; newestMs: number } | null = null;

export async function prepareTeamsChatSend(
  text: string,
  opts: { log?: (m: string) => void; waitMs?: number } = {},
): Promise<TeamsChatSendPrepared> {
  const log = opts.log || (() => {});
  for (const mark of [TEAMS_CHAT_COMPOSER_MARK, TEAMS_CHAT_SEND_MARK]) {
    for (const el of Array.from(document.querySelectorAll(`[${mark}]`))) el.removeAttribute(mark);
  }
  const deadline = Date.now() + (opts.waitMs ?? 5000);
  let composer: TeamsChatHit | null = null;
  for (;;) {
    openTeamsChatPanel();
    composer = findTeamsChatPane().composer;
    if (composer || Date.now() >= deadline) break;
    await sleep(100);
  }
  if (!composer) {
    const pane = findTeamsChatPane();
    const barrier = pane.barrier ?? (pane.list ? 'no_composer' : whyNoTeamsChat());
    log(`chat send: no composer: ${barrier}`);
    return { composer: null, send: null, before: 0, barrier };
  }
  composer.el.setAttribute(TEAMS_CHAT_COMPOSER_MARK, '1');
  const send = findTeamsChatSendButton(composer.el);
  send?.el.setAttribute(TEAMS_CHAT_SEND_MARK, '1');
  rememberTeamsChatSent(text);
  const now = linesReading(text);
  standing = {
    text: normalize(text),
    ids: new Set(now.flatMap((l) => (l.id ? [l.id] : []))),
    newestMs: Math.max(-Infinity, ...now.map((l) => l.time?.ms ?? -Infinity)),
  };
  log(`chat send: composer via ${composer.via}, send button via ${send?.via ?? 'none (Enter)'}`);
  return { composer: composer.via, send: send?.via ?? null, before: now.length, barrier: null };
}

/** Wait (up to `waitMs`) until the list shows one more line reading `text`. True once it does. */
export async function awaitTeamsChatLanded(text: string, before: number, waitMs = 8000): Promise<boolean> {
  const deadline = Date.now() + waitMs;
  const was = standing?.text === normalize(text) ? standing : null;
  for (;;) {
    const now = linesReading(text);
    if (now.length > before) return true;
    if (was && now.some((l) => l.id && !was.ids.has(l.id) && l.time && l.time.ms > was.newestMs)) return true;
    if (Date.now() >= deadline) return false;
    await sleep(Math.min(150, Math.max(1, deadline - Date.now())));
  }
}
