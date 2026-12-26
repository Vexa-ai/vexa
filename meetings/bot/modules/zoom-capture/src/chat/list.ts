/**
 * The lines Zoom's chat list has in the page now, from the oldest to the newest.
 */
import { readZoomChatMessage } from './message.js';
import {
  zoomChatContainerSelectors, zoomChatLooseMessageSelectors, zoomChatMessageSelector, zoomChatOwnLineSelector,
} from './selectors.js';
import { sameWords } from './words.js';

export interface ZoomChatRow {
  node: Element;
  /** The page's own id for the line, when it has one. */
  id: string | null;
  /** The line's place in the whole list, when the page numbers it. */
  index?: number;
  sender: string;
  text: string;
  /** The page marks the line as written from this seat. */
  own: boolean;
}

export function findZoomChatList(): { el: Element; via: string } | null {
  for (const via of zoomChatContainerSelectors) {
    const el = document.querySelector(via);
    if (el) return { el, via };
  }
  return null;
}

export function zoomChatMessageNodes(list: Element | null): Element[] {
  const known = Array.from(document.querySelectorAll(zoomChatMessageSelector));
  if (known.length || !list) return known;
  for (const sel of zoomChatLooseMessageSelectors) {
    const nodes = Array.from(list.querySelectorAll(sel));
    if (nodes.length) return nodes;
  }
  return [];
}

/** The nearest value of `attr` on the node or around it, inside the list. */
function attributeAround(node: Element, attr: string, list: Element | null): string | null {
  for (let cur: Element | null = node; cur && cur !== list; cur = cur.parentElement) {
    const value = cur.getAttribute(attr);
    if (value) return value;
  }
  return null;
}

/** Every line that holds a text. One that is still being drawn has none yet, and is there on a later look. */
export function readZoomChatRows(list: Element | null): ZoomChatRow[] {
  const perId = new Map<string, number>();
  const rows: ZoomChatRow[] = [];
  for (const node of zoomChatMessageNodes(list)) {
    const around = attributeAround(node, 'data-id', list);
    // A run of lines may share one marked element: the later ones are told apart by their number in it.
    const nth = around ? (perId.get(around) ?? 0) : 0;
    if (around) perId.set(around, nth + 1);
    const message = readZoomChatMessage(node, list);
    if (!message) continue;
    const index = Number(attributeAround(node, 'data-index', list) ?? NaN);
    rows.push({
      node,
      id: around ? (nth ? `${around}#${nth}` : around) : null,
      ...(Number.isInteger(index) ? { index } : {}),
      ...message,
      own: node.matches(zoomChatOwnLineSelector) || !!node.querySelector(zoomChatOwnLineSelector),
    });
  }
  return rows;
}

export const rowsReading = (text: string, rows: ZoomChatRow[]): ZoomChatRow[] => rows.filter((r) => sameWords(r.text, text));
