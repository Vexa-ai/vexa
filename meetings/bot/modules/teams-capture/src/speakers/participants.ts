/**
 * One participant per canonical tile: its surface, its id, its cached name.
 *
 * Teams can show the same person as an outer tile, a list item and a nested stream wrapper at
 * once. Each match is collapsed onto one element, so a person is counted and observed once and
 * the name read on one subtree stays joined to the voice outline on another.
 */
import { STABLE_PARTICIPANT_ROOT_SELECTOR, STREAM_WRAPPER_SELECTOR, matchesSelector, voiceOutlineOf } from './selectors.js';
import { extractTeamsSpeakerName } from './tile-name.js';

/** What a hint names: a participant id stable for the session, and the display name. */
export interface TeamsSpeakerIdentity {
  id: string;
  name: string;
}

/** A participant the watcher knows: its identity and the element that stands for it. */
export interface Participant extends TeamsSpeakerIdentity {
  element: HTMLElement;
}

export interface Participants {
  /** The participant for a canonical surface, made on first sight. Its name is read again while it is still
   *  empty, because Teams often renders the name after the tile. */
  get(element: HTMLElement): Participant;
  /** The participant of this surface, if one was made. */
  known(element: HTMLElement): Participant | undefined;
  /** The first participant with this id, if known. */
  byId(id: string): Participant | undefined;
  all(): Iterable<Participant>;
  forget(element: HTMLElement): void;
  clear(): void;
}

export function createParticipants(): Participants {
  const cache = new Map<HTMLElement, Participant>();
  return {
    get(element) {
      let participant = cache.get(element);
      if (!participant) {
        participant = { id: extractId(element), name: extractTeamsSpeakerName(element), element };
        cache.set(element, participant);
      }
      readMissingName(participant);
      return participant;
    },
    known: (element) => cache.get(element),
    byId(id) {
      for (const participant of cache.values()) if (participant.id === id) return participant;
      return undefined;
    },
    all: () => cache.values(),
    forget(element) { cache.delete(element); },
    clear() { cache.clear(); },
  };
}

/** Read the name off the tile again while it is still empty. */
export function readMissingName(participant: Participant): void {
  if (!participant.name) participant.name = extractTeamsSpeakerName(participant.element);
}

/**
 * The element that stands for the participant this match belongs to: the stream wrapper, or the
 * ancestor carrying a stable participant id when there is one, so state survives a layout change.
 */
export function canonicalParticipantSurface(element: HTMLElement): HTMLElement {
  const outline = voiceOutlineOf(element) as any;
  const stream = (matchesSelector(element, STREAM_WRAPPER_SELECTOR) ? element : null)
    || outline?.closest?.(STREAM_WRAPPER_SELECTOR)
    || element.querySelector(STREAM_WRAPPER_SELECTOR);
  if (!(stream instanceof HTMLElement)) {
    const signalRoot = outline?.closest?.(STABLE_PARTICIPANT_ROOT_SELECTOR);
    return signalRoot instanceof HTMLElement ? signalRoot : element;
  }
  const stableRoot = (stream as any).closest?.(STABLE_PARTICIPANT_ROOT_SELECTOR);
  return stableRoot instanceof HTMLElement ? stableRoot : stream;
}

/**
 * An id for this surface: the first stable attribute Teams gives (on the element, then on a
 * child), else an id generated once and kept on the element. A stream wrapper's data-tid is
 * skipped: it holds the display name, and two people may share a name.
 */
export function extractId(element: HTMLElement): string {
  const own = element.getAttribute('data-acc-element-id')
    || element.getAttribute('data-participant-id')
    || element.getAttribute('data-user-id')
    || element.getAttribute('data-object-id')
    || (matchesSelector(element, STREAM_WRAPPER_SELECTOR) ? null : element.getAttribute('data-tid'))
    || element.getAttribute('id');
  if (own) return own;

  const child = element.querySelector(
    '[data-participant-id], [data-user-id], [data-object-id], [data-acc-element-id]');
  const inherited = child && (child.getAttribute('data-participant-id')
    || child.getAttribute('data-user-id')
    || child.getAttribute('data-object-id')
    || child.getAttribute('data-acc-element-id'));
  if (inherited) return inherited;

  const { dataset } = element;
  dataset.vexaGeneratedId ||= 'teams-id-' + Math.random().toString(36).slice(2, 11);
  return dataset.vexaGeneratedId;
}

/** The surface described without any page text ("stream=self stable-root=no"), for logs. */
export function participantSurfaceShape(element: HTMLElement): string {
  const stream = matchesSelector(element, STREAM_WRAPPER_SELECTOR)
    ? 'self'
    : element.querySelector(STREAM_WRAPPER_SELECTOR) ? 'descendant' : 'absent';
  const stableRoot = matchesSelector(element, STABLE_PARTICIPANT_ROOT_SELECTOR) ? 'yes' : 'no';
  return `stream=${stream} stable-root=${stableRoot}`;
}
