/**
 * Whether a person could see an element and type into it.
 *
 * Meet's in-call page carries reCAPTCHA's hidden text area, which is the page's only text field
 * while the chat panel is closed; without this test it is taken for the composer.
 */

export const isDisabled = (el: Element): boolean =>
  el.hasAttribute('disabled') || el.getAttribute('aria-disabled') === 'true';

/** True for reCAPTCHA's own elements (`g-recaptcha-response`, `.g-recaptcha`, `grecaptcha-*`) and
 *  anything inside them. */
export function isRecaptcha(el: Element): boolean {
  for (let cur: Element | null = el; cur; cur = cur.parentElement) {
    const id = `${cur.getAttribute('id') || ''} ${cur.getAttribute('name') || ''} ${cur.getAttribute('class') || ''}`;
    if (/recaptcha/i.test(id)) return true;
  }
  return false;
}

/** Whether the page has layout (a real browser does; a DOM without a renderer reports no boxes). */
const hasLayout = (): boolean => {
  const root = document.documentElement as Element | undefined;
  return typeof root?.getClientRects === 'function' && root.getClientRects().length > 0;
};

/** True when a person could see `el`: no `hidden` / `aria-hidden="true"` / `inert` on it or an
 *  ancestor, no `display:none` / `visibility:hidden` on the way up, and — where the page has
 *  layout — a box of non-zero size. */
export function isShown(el: Element): boolean {
  const style = typeof getComputedStyle === 'function' ? getComputedStyle : null;
  for (let cur: Element | null = el; cur; cur = cur.parentElement) {
    if (cur.hasAttribute('hidden') || cur.hasAttribute('inert') || cur.getAttribute('aria-hidden') === 'true') return false;
    if (style) {
      const cs = style(cur);
      if (cs.display === 'none' || (cur === el && (cs.visibility === 'hidden' || cs.visibility === 'collapse'))) return false;
    }
  }
  if (hasLayout()) {
    const r = el.getBoundingClientRect();
    if (!el.getClientRects().length || r.width <= 0 || r.height <= 0) return false;
  }
  return true;
}
