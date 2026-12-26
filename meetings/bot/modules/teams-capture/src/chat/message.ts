/**
 * The lines the message list shows now, from the oldest to the newest: who wrote each, what, its id and its time.
 */
import { timeOfDatetime, timeOfId, type LineTime } from './line-time.js';
import {
  teamsChatAsideSelector, teamsChatFailedSelector, teamsChatMessageSelectors, teamsChatNoticeSelector,
  teamsChatOthersSelector, teamsChatOwnSelector, teamsChatQuoteSelector, teamsChatSenderSelectors, teamsChatTextSelectors,
} from './selectors.js';
import { normalize } from './text.js';

export const UNKNOWN_SENDER = 'Unknown';

export interface TeamsChatLine {
  node: Element;
  /** Teams' id of the message, or null. */
  id: string | null;
  time: LineTime | null;
  sender: string;
  text: string;
  /** Whose message the page draws it as; null when it does not say. */
  drawnAs: 'own' | 'others' | null;
  failed: boolean;
}

const ANY_SENDER = teamsChatSenderSelectors.join(',');
const NOT_TEXT = `${ANY_SENDER},${teamsChatAsideSelector},${teamsChatQuoteSelector}`;
const TIME = /^\d{1,2}:\d{2}(\s*(AM|PM))?$/i;
const BLOCK = /^(P|DIV|LI|BR|PRE|BLOCKQUOTE|TR|H[1-6])$/;

/** `el`'s text as a person reads it: an emoji is its name, a paragraph ends a word, what `skip` matches is left out. */
export function readText(el: Element, skip: string): string {
  let out = '';
  const walk = (node: Node): void => {
    if (node.nodeType === 3) { out += node.nodeValue ?? ''; return; }
    if (node.nodeType !== 1) return;
    const child = node as Element;
    if (child !== el && skip && child.matches(skip)) return;
    if (child.tagName === 'IMG') { out += child.getAttribute('alt') || ''; return; }
    const block = BLOCK.test(child.tagName);
    if (block) out += ' ';
    child.childNodes.forEach(walk);
    if (block) out += ' ';
  };
  walk(el);
  return normalize(out);
}

/** The pieces of text under `el`, in order, but for what `skip` matches. */
function textParts(el: Element, skip: string): string[] {
  return Array.from(el.childNodes).flatMap((node): string | string[] => {
    if (node.nodeType === 3) return normalize(node.nodeValue ?? '') || [];
    if (node.nodeType !== 1 || (node as Element).matches(skip)) return [];
    return textParts(node as Element, skip);
  });
}

/** The first match in `root` outside a quoted line. */
function find(root: Element, selectors: string[]): Element | null {
  for (const sel of selectors) {
    for (const el of Array.from(root.querySelectorAll(sel))) if (!el.closest(teamsChatQuoteSelector)) return el;
  }
  return null;
}

/** The time stands at the end of the sender's row in some layouts ("Name 10:42 AM"). */
const nameOf = (el: Element | null): string =>
  el ? readText(el, teamsChatAsideSelector).replace(/\s*\d{1,2}:\d{2}\s*(AM|PM)?\s*$/i, '').trim() : '';

/** Outermost matches of the first selector that has any. */
export function messageNodes(list: Element): Element[] {
  for (const sel of teamsChatMessageSelectors) {
    const nodes = Array.from(list.querySelectorAll(sel)).filter((n) =>
      !n.parentElement?.closest(sel) && !n.closest(teamsChatQuoteSelector) && !n.closest(teamsChatNoticeSelector));
    if (nodes.length) return nodes;
  }
  return [];
}

const midOf = (node: Element): string | null => {
  const own = node.getAttribute('data-mid') || find(node, ['[data-mid]'])?.getAttribute('data-mid');
  if (own) return own;
  const PREFIXED = /^(?:message-body|content|timestamp)-(\d+)$/;
  for (const el of [node, find(node, ['[id^="message-body-"]', '[id^="content-"]', '[id^="timestamp-"]'])]) {
    const m = (el?.getAttribute('id') || '').match(PREFIXED);
    if (m) return m[1];
  }
  return null;
};

const timeOf = (node: Element, id: string | null): LineTime | null =>
  (id ? timeOfId(id) : null)
  ?? timeOfDatetime(find(node, ['time[datetime]', '[id^="timestamp-"][datetime]'])?.getAttribute('datetime') || '');

/** The wrappers that hold `node` and no other message, up to the list. */
function wrappersOf(node: Element, list: Element, nodes: Element[]): Element[] {
  const out: Element[] = [];
  for (let cur = node.parentElement, i = 0; cur && cur !== list && i < 5; cur = cur.parentElement, i++) {
    const holder = cur;
    const isAbove = (n: Element): boolean => { for (let p: Element | null = n; p; p = p.parentElement) if (p === holder) return true; return false; };
    if (nodes.some((n) => n !== node && isAbove(n))) break;
    out.push(cur);
  }
  return out;
}

/** The author a header above a run of messages names: in the nearest wrapper, outside every message. */
function headerAbove(node: Element, list: Element, nodes: Element[]): string {
  for (let cur = node.parentElement, i = 0; cur && cur !== list && i < 5; cur = cur.parentElement, i++) {
    for (const sel of teamsChatSenderSelectors) {
      for (const el of Array.from(cur.querySelectorAll(sel))) {
        let inMessage = false;
        for (let p: Element | null = el; p && p !== cur; p = p.parentElement) if (nodes.includes(p)) { inMessage = true; break; }
        const name = inMessage ? '' : nameOf(el);
        if (name) return name;
      }
    }
  }
  return '';
}

/** A row labelled like "Barbara W, 10:42 AM, Hi there". */
function senderFromLabel(els: Element[]): string {
  for (const el of els) {
    const m = (el.getAttribute('aria-label') || '').match(/^(.+?)\s*,\s*\d{1,2}:\d{2}/);
    if (m && m[1].trim()) return m[1].trim();
  }
  return '';
}

/** Every line on screen that has a text. A message without one is a picture, or is not drawn yet. */
export function readTeamsChatLines(list: Element): TeamsChatLine[] {
  const nodes = messageNodes(list);
  const lines: TeamsChatLine[] = [];
  let above = '';     // Teams names the author once for a run of messages
  for (const node of nodes) {
    const wrappers = wrappersOf(node, list, nodes);
    const holds = (sel: string): boolean => [node, ...wrappers].some((el) => el.matches(sel)) || !!node.querySelector(sel);
    const drawnAs = holds(teamsChatOwnSelector) ? 'own' : holds(teamsChatOthersSelector) ? 'others' : null;

    let sender = nameOf(find(node, teamsChatSenderSelectors)) || headerAbove(node, list, nodes) || senderFromLabel([node, ...wrappers]);
    const body = find(node, teamsChatTextSelectors);
    let text = body ? readText(body, teamsChatQuoteSelector) : '';
    if (!body) {
      // No part is known by name: the name stands before the text, and a time is neither.
      const parts = textParts(node, NOT_TEXT).filter((p) => !TIME.test(p));
      if (!sender && parts.length > 1 && parts[0].length <= 40) sender = parts.shift()!;
      text = parts.join(' ');
    }
    sender = sender || (drawnAs === lines[lines.length - 1]?.drawnAs ? above : '');
    above = sender;
    if (!text) continue;
    const id = midOf(node);
    lines.push({ node, id, time: timeOf(node, id), sender: sender || UNKNOWN_SENDER, text, drawnAs, failed: holds(teamsChatFailedSelector) });
  }
  return newestLast(lines);
}

/** Some lists draw from the bottom up. Where every line has a time, that is the order; else the place on screen says. */
function newestLast(lines: TeamsChatLine[]): TeamsChatLine[] {
  if (lines.length < 2) return lines;
  const first = lines[0], last = lines[lines.length - 1];
  if (lines.every((l) => l.time)) return first.time!.ms > last.time!.ms ? lines.reverse() : lines;
  if (typeof first.node.getBoundingClientRect !== 'function') return lines;
  return first.node.getBoundingClientRect().top > last.node.getBoundingClientRect().top ? lines.reverse() : lines;
}
