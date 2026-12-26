/**
 * The chat reader: each new line another person writes in the meeting's main chat, once, as `{ sender, text }`, and
 * whether the chat can be read at all.
 *
 * Lines are in the page only while the chat panel is open. Asked to (`openPanel`), the reader opens it, opens it again
 * when it closes, and keeps the list at its newest line.
 *
 * A meeting's chat may hold lines from before the bot came, and from earlier meetings of a series. A line whose id or
 * `datetime` says when it was written counts if that was after the bot was let in, whenever the reader sees it, and
 * never if it was before. Where nothing proves the time, what stands in the list at the first look does not count, and
 * what appears below it later does (line-order.ts).
 *
 * What it logs never holds a name or a text.
 */
import { placeLines, type KnownLine } from './line-order.js';
import { writtenWhen } from './line-time.js';
import { messageNodes, readTeamsChatLines, readText, type TeamsChatLine } from './message.js';
import { isOwnLine } from './own-lines.js';
import {
  findTeamsChatPane, isAtNewest, openTeamsChatPanel, showNewest, whyNoTeamsChat, type TeamsChatBarrier, type TeamsChatPane,
} from './panel.js';
import { teamsChatListSelectors, teamsChatLoaderSelector, teamsChatNoticeSelector } from './selectors.js';
import { isShown } from './visible.js';

export interface TeamsChatMessage { sender: string; text: string }

export interface TeamsChatOptions {
  /** Takes structure and counts, never a name or a text. */
  log?: (m: string) => void;
  onMessage: (msg: TeamsChatMessage) => void;
  /** The bot's display name, to know its own lines where the page does not mark them. */
  selfName?: string;
  /** When the bot was let into the meeting (epoch ms). Left out, it is when the reader is made. */
  admittedAt?: number;
  /** Open the panel and keep it open. Left out, the reader only reads a panel that somebody opened. */
  openPanel?: boolean;
  /** `true` once the chat can be read, after every line on screen that counts was reported. `false`, with the reason,
   *  once it could not be read for `patienceMs`: a line somebody writes now may go unread. */
  onReadable?: (readable: boolean, barrier: TeamsChatBarrier | null) => void;
  /** The first look is taken, with that many lines on screen: what appears below them later is new. */
  onFirstLook?: (lines: number) => void;
  patienceMs?: number;
  /** Interval (ms) of the panel check and rescan. New lines are read as they appear. */
  pollMs?: number;
}

export interface TeamsChat {
  destroy(): void;
  /** Structure only, to adjust the selectors on a real call: no name and no text. */
  getState(): {
    readable: boolean;
    /** What stands in the way now, or null. */
    barrier: TeamsChatBarrier | null;
    matchedContainer: string | null;
    /** What found the field to write in, or null: a chat may be open to read only. */
    matchedComposer: string | null;
    /** Lines reported. */
    seen: number;
    /** Of the lines on screen: how many there are, have an id, prove their time, are marked as the bot's own. */
    onScreen: { lines: number; withId: number; withTime: number; own: number };
    /** How many elements each list selector matches now. */
    candidates: Array<{ sel: string; count: number }>;
    /** Tags and `data-tid`s of one message. */
    sample: string[];
  };
}

/** A list is taken as drawn when two looks in a row agree, or after this many looks. */
const MAX_LOOKS = 5;
/** A `data-tid` written in code, not one filled with a person's name. */
const CODE_NAME = /^[a-z]+(?:[A-Z-][a-z0-9]*)+$/;
/** How many ids are kept: more than a list can show again. */
const KEEP_IDS = 5000;

export function createTeamsChat(opts: TeamsChatOptions): TeamsChat {
  const log = opts.log || (() => {});
  const selfName = opts.selfName || '';
  const admittedAt = opts.admittedAt ?? Date.now();
  const patienceMs = opts.patienceMs ?? 30_000;

  /** What was decided about each line that has an id. */
  const byId = new Map<string, { text: string; counts: boolean }>();
  /** What an element was reported as, for a line that gets its id after it is drawn. */
  const reported = new WeakMap<Element, { id: string | null; text: string }>();
  let known: KnownLine[] = [];
  let looked = false;            // the first look is done: what comes below is new
  let newestMs = -Infinity;
  let seen = 0;

  let list: Element | null = null;
  let drawn = false;             // the list on the page is drawn whole
  let looks = 0;
  let lastLook = '';
  let strangeText: number | null = null;

  let barrier: TeamsChatBarrier | null = null;
  let readable = false;
  let goodAt = Date.now();
  let givenUp = false;

  const report = (line: TeamsChatLine): void => {
    const was = reported.get(line.node);
    reported.set(line.node, { id: line.id, text: line.text });
    if (was && was.text === line.text && (!was.id || !line.id || was.id === line.id)) return;
    if (isOwnLine(line, selfName)) return;
    seen++;
    log(`chat: a line of ${line.text.length} characters`);
    try { opts.onMessage({ sender: line.sender, text: line.text }); } catch { /* never break capture */ }
  };

  /** The clocks of the bot and of Teams disagree when the newest line of all, seen as it comes in, is "old". */
  const watchClock = (line: TeamsChatLine, when: 'before' | 'after' | null): void => {
    if (!line.time || line.time.ms <= newestMs) return;
    newestMs = line.time.ms;
    if (looked && when === 'before') {
      log(`chat: a new line says it was written ${Math.ceil((admittedAt - line.time.ms) / 1000)} s before the bot was let in — not counted; the clocks may disagree`);
    }
  };

  /** Lines whose id proves their time need no place in the list, so they are read while it is still being drawn. */
  const readProven = (lines: TeamsChatLine[]): void => {
    for (const line of lines) {
      const when = writtenWhen(line.time, admittedAt);
      if (line.id && when) judge(line, when === 'after', when);
    }
  };

  const judge = (line: TeamsChatLine, counts: boolean, when: 'before' | 'after' | null): void => {
    watchClock(line, when);
    if (!line.id) { if (counts) report(line); return; }
    const before = byId.get(line.id);
    if (before?.text === line.text) return;
    // An edited line is as old as the line was; when it counts, its new words are read like a new line.
    const now = { text: line.text, counts: before && !when ? before.counts : counts };
    byId.set(line.id, now);
    if (byId.size > KEEP_IDS) byId.delete(byId.keys().next().value!);
    if (now.counts) report(line);
  };

  const readPlaced = (lines: TeamsChatLine[]): void => {
    const placed = placeLines(known, lines, !list || isAtNewest(list));
    known = placed.known;
    let old = 0;
    for (const line of lines) {
      const when = writtenWhen(line.time, admittedAt);
      if (!line.id && !placed.unseen.has(line)) continue;       // read before
      if (!when && !looked) old++;
      judge(line, when === 'after' || (!when && looked && placed.below.has(line)), when);
    }
    if (looked) return;
    looked = true;
    log(`chat: first look: ${lines.length} line(s) on screen, ${old} with no proof of when they were written and not counted`);
    try { opts.onFirstLook?.(lines.length); } catch { /* never break capture */ }
  };

  const scan = (): void => {
    const lines = list ? readTeamsChatLines(list) : [];
    readProven(lines);
    if (drawn) readPlaced(lines);
  };

  const observer = new MutationObserver(() => { try { scan(); } catch { /* the next tick says so */ } });

  const follow = (pane: TeamsChatPane): void => {
    const found = pane.list?.el ?? null;
    if (found === list) return;
    observer.disconnect();
    list = found;
    drawn = false;
    looks = 0;
    lastLook = '';
    if (!found) return;
    observer.observe(found, { childList: true, subtree: true, characterData: true });
    log(`chat list matched: ${pane.list!.via}`);
  };

  /** Lines that stand there while the list is being drawn would pass for new ones. */
  const waitUntilDrawn = (): void => {
    if (drawn) return;
    const nodes = list ? messageNodes(list) : [];
    const loading = !!list && Array.from(document.querySelectorAll(teamsChatLoaderSelector)).some(isShown);
    const look = `${nodes.length} ${nodes[0]?.getAttribute('data-mid') ?? ''}`;
    // With a composer and no list, the list may still be on its way.
    drawn = ++looks >= MAX_LOOKS || (!!list && !loading && look === lastLook);
    lastLook = look;
  };

  /** Text came into the list since it was drawn, no notice of Teams' own, and no message was ever recognised. */
  const hasStrangeLines = (shown: number): boolean => {
    if (!list || known.length || shown) return false;
    const length = readText(list, teamsChatNoticeSelector).length;
    if (strangeText === null || length < strangeText) strangeText = length;
    return length > strangeText;
  };

  const barrierNow = (pane: TeamsChatPane): TeamsChatBarrier | null => {
    if (pane.barrier) return pane.barrier;
    if (!pane.list) return pane.composer ? 'no_list' : whyNoTeamsChat();
    if (!drawn) return 'loading';
    const shown = messageNodes(pane.list.el).length;
    if (hasStrangeLines(shown)) return 'unrecognised';
    return shown || pane.composer ? null : 'no_access';
  };

  const answer = (): void => {
    if (!barrier) {
      goodAt = Date.now();
      givenUp = false;
      if (readable) return;
      readable = true;
      log('chat readable');
      opts.onReadable?.(true, null);
      return;
    }
    if (givenUp || Date.now() - goodAt < patienceMs) return;
    givenUp = true;
    readable = false;
    log(`chat cannot be read: ${barrier}`);
    opts.onReadable?.(false, barrier);
  };

  const tick = (): void => {
    try {
      if (opts.openPanel && openTeamsChatPanel()) log('chat panel closed — opened it');
      const pane = findTeamsChatPane();
      follow(pane);
      if (list && opts.openPanel) showNewest(list);
      if (pane.list || pane.composer) {
        waitUntilDrawn();
        scan();
      }
      barrier = barrierNow(pane);
    } catch {
      barrier = 'unrecognised';        // a page the reader fails on is a chat it cannot read
    }
    answer();
  };
  tick();
  const poll = window.setInterval(tick, opts.pollMs ?? 1000);

  return {
    destroy() { window.clearInterval(poll); observer.disconnect(); },
    getState() {
      const lines = list ? readTeamsChatLines(list) : [];
      return {
        readable,
        barrier,
        matchedContainer: findTeamsChatPane().list?.via ?? null,
        matchedComposer: findTeamsChatPane().composer?.via ?? null,
        seen,
        onScreen: {
          lines: lines.length,
          withId: lines.filter((l) => l.id).length,
          withTime: lines.filter((l) => l.time).length,
          own: lines.filter((l) => l.drawnAs === 'own').length,
        },
        candidates: teamsChatListSelectors.map((sel) => ({ sel, count: document.querySelectorAll(sel).length })),
        sample: lines.length ? Array.from(lines[0].node.querySelectorAll('*')).slice(0, 25).map((e) => {
          const tid = e.getAttribute('data-tid');
          return `${e.tagName.toLowerCase()}${tid && CODE_NAME.test(tid) ? `[${tid}]` : ''}`;
        }) : [],
      };
    },
  };
}
