/**
 * Whether a person could see an element and type into it.
 */
const says = (el: Element, name: string, value: string): boolean => el.getAttribute(name) === value;

export const isDisabled = (el: Element): boolean =>
  el.getAttribute('disabled') !== null || says(el, 'aria-disabled', 'true');

/** A field that takes text: not disabled, not read-only. */
export const isEditable = (el: Element): boolean =>
  !isDisabled(el) && !says(el, 'aria-readonly', 'true') && !says(el, 'contenteditable', 'false')
  && el.getAttribute('readonly') === null;

/** Whether the page has layout: a browser does, a DOM without a renderer reports no boxes. */
const hasLayout = (): boolean => {
  const root = document.documentElement as Element | undefined;
  return typeof root?.getClientRects === 'function' && root.getClientRects().length > 0;
};

/** No `hidden`, `inert`, `aria-hidden` or `display:none` on the element or above it, and a box of its own. */
export function isShown(el: Element): boolean {
  const style = typeof getComputedStyle === 'function' ? getComputedStyle : null;
  for (let cur: Element | null = el; cur; cur = cur.parentElement) {
    if (cur.getAttribute('hidden') !== null || cur.getAttribute('inert') !== null || says(cur, 'aria-hidden', 'true')) return false;
    if (!style) continue;
    const cs = style(cur);
    if (cs.display === 'none' || (cur === el && cs.visibility !== 'visible')) return false;
  }
  if (!hasLayout()) return true;
  const box = el.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}
