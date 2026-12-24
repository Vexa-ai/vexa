/**
 * Caption renderer, author and text selectors, most trusted first.
 *
 * Only the wrapper and the two leaf elements are the same for a host and a guest, so authors and
 * texts are looked up directly under the wrapper and paired in page order. The first report after
 * captions appear says which selectors matched, so a renamed one is visible from one meeting.
 */

/**
 * Caption renderer, author and text selectors, most trusted first.
 *
 * Only the wrapper and the two leaf elements are the same for a host and a guest, so authors and
 * texts are looked up directly under the wrapper and paired in page order. The first report after
 * captions appear says which selectors matched, so a renamed one is visible from one meeting.
 */
export const teamsCaptionSelectors = {
  /** The caption container. On the page only when captions are on and someone has spoken. */
  wrappers: [
    '[data-tid="closed-caption-renderer-wrapper"]',
    '[data-tid="closed-caption-v2-virtual-list-content"]',
    '[data-tid="closed-captions-renderer"]',
    '[data-tid*="closed-caption"]',
  ] as string[],
  /** Who spoke. Paired in page order with `texts`. */
  authors: [
    '[data-tid="author"]',
    '[data-tid="caption-author"]',
    '[data-tid*="author"]',
  ] as string[],
  /** What was said. Paired in page order with `authors`. */
  texts: [
    '[data-tid="closed-caption-text"]',
    '[data-tid*="caption-text"]',
  ] as string[],
};
