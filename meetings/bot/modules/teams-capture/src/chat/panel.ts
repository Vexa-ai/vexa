/**
 * Teams' chat panel: its button, its message list, its composer, and why the meeting chat cannot be read when it
 * cannot.
 *
 * One panel holds one chat. A list or a composer that belongs to another chat (a breakout room, the lobby, two
 * people) is never taken for the meeting's.
 */
import {
  teamsChatButtonLabel, teamsChatButtonSelectors, teamsChatComposerSelectors, teamsChatListSelectors,
  teamsChatLooseListSelector, teamsChatMessageSelectors, teamsChatNamedComposerSelectors, teamsChatSendSelectors,
  teamsChatThreadAttributes, teamsChatThreadId, teamsOtherChatName,
} from './selectors.js';
import { normalize } from './text.js';
import { isDisabled, isEditable, isShown } from './visible.js';

/** Why a line somebody writes now would not be read. */
export type TeamsChatBarrier =
  | 'no_button'        // no chat button and no chat on the page
  | 'button_disabled'  // the button is there and cannot be pressed
  | 'panel_closed'
  | 'nothing_shown'    // the panel is open with no list and no composer: chat off, closed to guests, or unknown markup
  | 'no_access'        // a list with no line in it and nothing to write in
  | 'no_list'          // a composer and no list yet: nobody wrote anything, or the list is not recognised
  | 'other_chat'
  | 'several_lists'    // more than one chat on the page, and nothing says which is the meeting's
  | 'loading'
  | 'unrecognised';    // text comes into the list and no message is recognised in it

export interface TeamsChatHit { el: HTMLElement; via: string }

const firstShown = (root: ParentNode, selectors: string[], fits: (el: Element) => boolean = () => true): TeamsChatHit[] => {
  for (const via of selectors) {
    const hits = Array.from(root.querySelectorAll(via)).filter((el) => isShown(el) && fits(el));
    if (hits.length) return hits.map((el) => ({ el: el as HTMLElement, via }));
  }
  return [];
};

const isInside = (el: Element, outer: Element): boolean => {
  for (let cur: Element | null = el; cur; cur = cur.parentElement) if (cur === outer) return true;
  return false;
};

/** The chat that was read first, by its id. A reader starts in the meeting, so that one is the meeting's. */
let meetingThread: string | null = null;

/** True when the page says that `el` belongs to another chat than the meeting's. */
function isOtherChat(el: Element): boolean {
  for (let cur: Element | null = el; cur; cur = cur.parentElement) {
    if (teamsOtherChatName.test(cur.getAttribute('data-tid') || '')) return true;
    for (const name of teamsChatThreadAttributes) {
      const thread = (cur.getAttribute(name) || '').match(teamsChatThreadId)?.[0].toLowerCase();
      if (!thread) continue;
      if (thread.endsWith('unq.gbl.spaces')) return true;
      meetingThread ??= thread;
      return thread !== meetingThread;
    }
  }
  return false;
}

export interface TeamsChatPane {
  list: TeamsChatHit | null;
  composer: TeamsChatHit | null;
  barrier: 'other_chat' | 'several_lists' | null;
}

const NOTHING: TeamsChatPane = { list: null, composer: null, barrier: null };

/** The meeting chat as it is on the page now. */
export function findTeamsChatPane(): TeamsChatPane {
  let lists = firstShown(document, teamsChatListSelectors);
  if (!lists.length) {
    lists = firstShown(document, [teamsChatLooseListSelector], (el) => !!el.querySelector(teamsChatMessageSelectors.join(',')));
  }
  if (!lists.length) {
    const named = firstShown(document, teamsChatNamedComposerSelectors, isEditable);
    if (named.length !== 1) return NOTHING;
    return isOtherChat(named[0].el) ? { ...NOTHING, barrier: 'other_chat' } : { ...NOTHING, composer: named[0] };
  }
  const main = lists.filter((l) => !isOtherChat(l.el));
  if (!main.length) return { ...NOTHING, barrier: 'other_chat' };
  if (main.length > 1) return { ...NOTHING, barrier: 'several_lists' };
  return { list: main[0], composer: composerBeside(main[0].el), barrier: null };
}

/** The field of the panel that holds `list`: climb from the list until something holds one, and stop where the meeting
 *  toolbar comes into view, as the panel ends below it. */
function composerBeside(list: Element): TeamsChatHit | null {
  const button = findTeamsChatButton();
  for (let cur = list.parentElement, i = 0; cur && i < 10; cur = cur.parentElement, i++) {
    if (button && isInside(button, cur)) return null;
    const [field] = firstShown(cur, teamsChatComposerSelectors, (el) => isEditable(el) && !isInside(el, list) && !isOtherChat(el));
    if (field) return field;
  }
  return null;
}

/** The send button of `composer`'s row. Null where none is known by name: the row has many buttons. */
export function findTeamsChatSendButton(composer: Element): TeamsChatHit | null {
  for (let cur = composer.parentElement, i = 0; cur && i < 10; cur = cur.parentElement, i++) {
    const [send] = firstShown(cur, teamsChatSendSelectors);
    if (send) return send;
  }
  return null;
}

/** The toolbar may hide while the pointer rests, so the button counts whether it is visible or not. */
export function findTeamsChatButton(): HTMLElement | null {
  for (const sel of teamsChatButtonSelectors) {
    const el = document.querySelector(sel);
    if (el) return el as HTMLElement;
  }
  return Array.from(document.querySelectorAll('button'))
    .find((b) => teamsChatButtonLabel.test(normalize(b.getAttribute('aria-label') || ''))) as HTMLElement | undefined ?? null;
}

const saysOpen = (button: Element): boolean =>
  button.getAttribute('aria-pressed') === 'true' || button.getAttribute('aria-expanded') === 'true';

/** A click is not repeated sooner than this: the panel takes time to draw, and a second click would close it. */
const CLICK_GAP_MS = 10_000;
let clickedAt = -Infinity;

/** Click the chat button when the panel is closed. Returns whether it was clicked. */
export function openTeamsChatPanel(): boolean {
  const pane = findTeamsChatPane();
  const button = findTeamsChatButton();
  if (pane.list || pane.composer || pane.barrier || !button || isDisabled(button) || saysOpen(button)) return false;
  if (performance.now() - clickedAt < CLICK_GAP_MS) return false;
  clickedAt = performance.now();
  button.click();
  return true;
}

/** Why there is neither a list nor a composer. */
export function whyNoTeamsChat(): TeamsChatBarrier {
  const button = findTeamsChatButton();
  if (!button) return 'no_button';
  if (isDisabled(button)) return 'button_disabled';
  return saysOpen(button) ? 'nothing_shown' : 'panel_closed';
}

/** The element that scrolls `list`, or null when the whole list is on screen. */
function scrollerOf(list: Element): Element | null {
  for (let cur: Element | null = list, i = 0; cur && i < 6; cur = cur.parentElement, i++) {
    if (cur.scrollHeight > cur.clientHeight + 1 && (cur.scrollTop !== 0 || scrolls(cur))) return cur;
  }
  return null;
}
const scrolls = (el: Element): boolean =>
  typeof getComputedStyle === 'function' && /auto|scroll|overlay/.test(getComputedStyle(el).overflowY);

/** A list that grows from the bottom has its end at zero. */
const growsUp = (el: Element): boolean =>
  typeof getComputedStyle === 'function' && getComputedStyle(el).flexDirection === 'column-reverse';

/** Whether the newest lines are the ones on screen. */
export function isAtNewest(list: Element): boolean {
  const s = scrollerOf(list);
  if (!s) return true;
  return (growsUp(s) ? Math.abs(s.scrollTop) : s.scrollHeight - s.clientHeight - s.scrollTop) < 50;
}

/** Teams draws only the lines near the ones on screen, so a list left scrolled up shows no new one. */
export function showNewest(list: Element): void {
  const s = scrollerOf(list);
  if (s && !isAtNewest(list)) s.scrollTop = growsUp(s) ? 0 : s.scrollHeight;
}
