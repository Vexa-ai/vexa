/**
 * Every selector the speaker watcher uses; the one place they are written.
 *
 * Teams changes its page between releases, so each list is tried in order, the most exact first.
 * Other modules that need a Teams selector import it from here.
 */

/** Where a participant may be on the page. The voice-level outline and its stream wrapper come
 *  first: they join the speaking signal to the name without depending on the gallery layout. */
export const teamsParticipantSelectors: string[] = [
  '[data-tid="voice-level-stream-outline"]',
  '[data-stream-type][data-tid]',
  '[data-tid*="participant"]',
  '[aria-label*="participant"]',
  '[data-tid*="roster"]',
  '[data-tid*="roster-item"]',
  '[data-tid*="video-tile"]',
  '[data-tid*="videoTile"]',
  '[data-tid*="participant-tile"]',
  '[data-tid*="participantTile"]',
  '[role="listitem"]',
  '.participant-tile',
  '.video-tile',
  '.roster-item',
];

/** The participants panel: a different part of the page from the tiles, which still lists people
 *  when a layout shows no tiles. It is read only when someone has opened it. */
export const teamsRosterPanelSelectors: string[] = [
  '[data-tid="roster"]',
  '[data-tid="people-pane"]',
  '[data-tid="roster-section"]',
  '[data-tid*="participant-list"]',
  '[aria-label*="Participants"]',
  '[aria-label*="People"]',
  '[role="tree"][aria-label*="articipant"]',
  '#roster-container',
  '.ts-calling-roster',
];

/** One row of that panel. A row has no video and no voice outline, so it is not a tile. */
export const teamsRosterEntrySelectors: string[] = [
  '[data-tid="roster-participant"]',
  '[data-tid*="roster-item"]',
  '[data-tid*="participantRosterListItem"]',
  '[role="treeitem"]',
  '[role="listitem"]',
  '.roster-list-item',
  '.ts-calling-roster-item',
];

/** Where a tile may carry its display name. */
export const teamsNameSelectors: string[] = [
  'div[class*="___2u340f0"]',
  '[data-tid*="display-name"]',
  '[data-tid*="participant-name"]',
  '[data-tid*="user-name"]',
  '[aria-label*="name"]',
  '.participant-name',
  '.display-name',
  '.user-name',
  '.roster-item-name',
  '.video-tile-name',
  'span[title]',
];

/** Attributes that may identify a participant across re-renders. */
export const teamsParticipantIdSelectors: string[] = [
  '[data-tid]',
  '[data-participant-id]',
  '[data-user-id]',
];

/** What to watch for tiles appearing and leaving. */
export const teamsMeetingContainerSelectors: string[] = [
  '[role="main"]',
  'body',
];

/** The element Teams animates while a participant's microphone carries sound. A tile without it
 *  can never produce a hint. */
export const VOICE_LEVEL_SELECTOR = '[data-tid="voice-level-stream-outline"]';
/** The wrapper that holds one participant's stream; its data-tid carries the display name. */
export const STREAM_WRAPPER_SELECTOR = '[data-stream-type][data-tid]';
/** Ancestors stable enough to stand for one participant when there is no stream wrapper. */
export const STABLE_PARTICIPANT_ROOT_SELECTOR = [
  '[data-participant-id]',
  '[data-user-id]',
  '[data-object-id]',
  '[data-acc-element-id]',
  '[data-tid*="participant-tile"]',
  '[data-tid*="participantTile"]',
  '[data-tid*="video-tile"]',
  '[data-tid*="videoTile"]',
].join(', ');
/** element.matches that never throws on a selector the page's engine rejects. */
export function matchesSelector(element: HTMLElement, selector: string): boolean {
  try { return (element as any).matches?.(selector) === true; } catch { return false; }
}

/** The voice-level outline of a tile: the element itself or the first one inside it. */
export function voiceOutlineOf(element: HTMLElement): HTMLElement | null {
  return matchesSelector(element, VOICE_LEVEL_SELECTOR)
    ? element
    : element.querySelector(VOICE_LEVEL_SELECTOR) as HTMLElement | null;
}
