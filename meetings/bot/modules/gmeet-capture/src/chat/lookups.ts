/**
 * Find the four parts of Meet's chat (message list, composer, send button, panel toggle) without
 * relying on any language, and say which layer found each.
 */
import {
  gmeetChatToggleSelectors, gmeetChatContainerSelectors, gmeetChatMessageSelectors,
  gmeetChatComposerFieldSelectors, gmeetChatToggleIcons, gmeetChatSendIcons,
  gmeetChatToggleLabels, gmeetChatSendLabels,
} from './selectors.js';
import { fold } from './text.js';
import { isDisabled, isRecaptcha, isShown } from './visible.js';

/** A lookup's result: the element and the layer that found it. */
export interface GmeetChatHit { el: HTMLElement; via: string }

export const firstMatch = (root: ParentNode, selectors: string[]): Element | null => {
  for (const s of selectors) {
    const el = root.querySelector(s);
    if (el) return el;
  }
  return null;
};

/** An element's accessible label (aria-label, else Meet's tooltip attribute), case-folded. */
const labelOf = (el: Element): string =>
  fold(el.getAttribute('aria-label') || el.getAttribute('data-tooltip') || el.getAttribute('title') || '');

/** The material-icon ligature a button renders (`<i …>send</i>`), case-folded — or ''. */
export function iconOf(el: Element): string {
  for (const i of Array.from(el.querySelectorAll('i'))) {
    const t = fold(i.textContent || '');
    if (t && /^[a-z_]+$/.test(t)) return t;
  }
  return '';
}

const hasWord = (label: string, words: string[]): boolean => !!label && words.some((w) => label.includes(w));

/** The message list: a stable container selector, else the live region / list holding a message. */
export function findGmeetChatContainer(): { el: Element; via: string } | null {
  for (const sel of gmeetChatContainerSelectors) {
    const el = Array.from(document.querySelectorAll(sel)).find(isShown);
    if (el) return { el, via: sel };
  }
  const msg = Array.from(document.querySelectorAll(gmeetChatMessageSelectors.join(','))).find(isShown);
  for (let cur = msg?.parentElement ?? null, i = 0; cur && i < 8; cur = cur.parentElement, i++) {
    if (cur.hasAttribute('aria-live') || cur.getAttribute('role') === 'list') return { el: cur, via: 'structure:live-region-of-message' };
  }
  return null;
}

/** Fields a person could type a chat line into, inside `root`: in selector order, de-duplicated,
 *  enabled, shown, and never reCAPTCHA's. */
const fieldsIn = (root: ParentNode): Element[] => {
  const out: Element[] = [];
  for (const sel of gmeetChatComposerFieldSelectors) {
    for (const el of Array.from(root.querySelectorAll(sel))) {
      if (!out.includes(el) && !isDisabled(el) && !isRecaptcha(el) && isShown(el)) out.push(el);
    }
  }
  return out;
};

/** The chat toggle's own word on the panel: 'open' / 'closed' from its `aria-pressed`, or null
 *  when there is no toggle or it does not say. */
export function gmeetChatPanelState(): 'open' | 'closed' | null {
  // Older Meet says it with aria-pressed; the current one (2026-12) with aria-expanded.
  const el = findGmeetChatToggle()?.el;
  const pressed = el?.getAttribute('aria-pressed') ?? el?.getAttribute('aria-expanded');
  return pressed === 'true' ? 'open' : pressed === 'false' ? 'closed' : null;
}

/** The chat composer, by structure: the text field of the panel that holds the message list; else,
 *  while the chat toggle says the panel is open, the page's only text field; else a field whose label
 *  is a "send a message" label in a supported language. Only fields a person could type into count
 *  (fieldsIn) — never a hidden one, never reCAPTCHA's. */
export function findGmeetChatComposer(): GmeetChatHit | null {
  const list = findGmeetChatContainer()?.el ?? null;
  for (let cur = list?.parentElement ?? null, i = 0; cur && i < 8; cur = cur.parentElement, i++) {
    const f = fieldsIn(cur).filter((el) => !(list!.contains?.(el)));
    if (f.length) return { el: f[0] as HTMLElement, via: 'structure:panel-of-message-list' };
  }
  const all = fieldsIn(document);
  if (all.length === 1 && gmeetChatPanelState() === 'open') return { el: all[0] as HTMLElement, via: 'structure:only-text-field' };
  const labelled = all.find((el) => hasWord(labelOf(el), gmeetChatSendLabels));
  if (labelled) return { el: labelled as HTMLElement, via: 'label:multilingual' };
  return null;
}

/** The send button of `composer`'s own row: climb from the composer to the nearest ancestor that
 *  holds a button; of that row's buttons take the `send` icon, else a multilingual send label, else
 *  the row's only button. Searching outward from the composer keeps toolbar controls (e.g. the
 *  reactions button) out of reach; a row of several unidentifiable buttons yields null (Enter). */
export function findGmeetChatSendButton(composer: Element): GmeetChatHit | null {
  for (let cur: Element | null = composer.parentElement, i = 0; cur && i < 5; cur = cur.parentElement, i++) {
    const buttons = Array.from(cur.querySelectorAll('button, [role="button"]'));
    if (!buttons.length) continue;
    const byIcon = buttons.find((b) => gmeetChatSendIcons.includes(iconOf(b)));
    if (byIcon) return { el: byIcon as HTMLElement, via: 'icon:send' };
    const byLabel = buttons.find((b) => hasWord(labelOf(b), gmeetChatSendLabels));
    if (byLabel) return { el: byLabel as HTMLElement, via: 'label:multilingual' };
    if (buttons.length === 1) return { el: buttons[0] as HTMLElement, via: 'structure:only-button-of-row' };
    return null;
  }
  return null;
}

/** The chat panel toggle: `data-panel-id`, else a button showing a chat icon, else a toggle button
 *  whose label carries a chat word in a supported language. */
export function findGmeetChatToggle(): GmeetChatHit | null {
  const byAttr = firstMatch(document, gmeetChatToggleSelectors);
  if (byAttr) return { el: byAttr as HTMLElement, via: 'attr:data-panel-id' };
  const buttons = Array.from(document.querySelectorAll('button, [role="button"]'));
  const byIcon = buttons.find((b) => gmeetChatToggleIcons.includes(iconOf(b)));
  if (byIcon) return { el: byIcon as HTMLElement, via: 'icon:chat' };
  const byLabel = buttons.find((b) => b.hasAttribute('aria-pressed') && hasWord(labelOf(b), gmeetChatToggleLabels));
  if (byLabel) return { el: byLabel as HTMLElement, via: 'label:multilingual' };
  return null;
}

/** Open the chat panel when it is closed. Returns true when the panel is open or a toggle was
 *  clicked; false when no visible composer and no toggle is in the DOM. */
export function openGmeetChatPanel(): boolean {
  if (findGmeetChatComposer()) return true;
  const toggle = findGmeetChatToggle();
  if (!toggle) return false;
  // A pressed toggle means the panel is already open (and still mounting) — clicking would close it.
  if (toggle.el.getAttribute('aria-pressed') === 'true' || toggle.el.getAttribute('aria-expanded') === 'true') return true;
  toggle.el.click();
  return true;
}
