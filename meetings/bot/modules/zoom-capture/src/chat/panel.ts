/**
 * Zoom's chat panel: whether it is open, by its button's own label, and opening it.
 */
import { zoomChatToggleSelector } from './selectors.js';

const toggleSaying = (word: RegExp): HTMLElement | undefined =>
  Array.from(document.querySelectorAll(zoomChatToggleSelector))
    .find((b) => word.test(b.getAttribute('aria-label') || '')) as HTMLElement | undefined;

/** `null` when no button says. */
export function zoomChatPanelState(): 'open' | 'closed' | null {
  if (toggleSaying(/\bclose\b/i)) return 'open';
  return toggleSaying(/\bopen\b/i) ? 'closed' : null;
}

/** Click the chat button when it offers to open the panel. Returns whether it was clicked: a button that says anything
 *  else is left alone, as a click could close the panel. */
export function openZoomChatPanel(): boolean {
  if (zoomChatPanelState() !== 'closed') return false;
  toggleSaying(/\bopen\b/i)?.click();
  return true;
}
