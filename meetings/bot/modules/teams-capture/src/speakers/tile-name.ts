/**
 * The display name one tile carries, and whether the tile is the bot itself.
 *
 * Both questions read the same strings off the tile, collected once, so they cannot disagree:
 * a name the guard refuses is still enough to recognise the bot's own tile.
 */
import { isSelfDisplayName, type TeamsNameCandidateContext, isTeamsDisplayNameCandidate } from './name-guard.js';
import { STREAM_WRAPPER_SELECTOR, teamsNameSelectors, voiceOutlineOf } from './selectors.js';

/** The name carried by the stream wrapper around a voice-level outline, or '' when refused. */
export function teamsNameFromStream(element: HTMLElement, ctx?: TeamsNameCandidateContext): string {
  const name = rawTeamsNameFromStream(element);
  return name && isTeamsDisplayNameCandidate(name, ctx) ? name : '';
}

/** The stream wrapper's data-tid for this element, unguarded. */
function rawTeamsNameFromStream(element: HTMLElement): string {
  const streamEl = (voiceOutlineOf(element) as any)?.closest?.(STREAM_WRAPPER_SELECTOR)
    || (element as any).closest?.(STREAM_WRAPPER_SELECTOR)
    || element.querySelector(STREAM_WRAPPER_SELECTOR);
  if (!streamEl) return '';
  return ((streamEl as HTMLElement).getAttribute('data-tid') || '').trim();
}

/** The first string the tile offers that the name guard accepts, or '' when none does. */
export function extractTeamsSpeakerName(
  element: HTMLElement,
  opts?: { structuralFallback?: boolean; nameContext?: TeamsNameCandidateContext },
): string {
  for (const raw of teamsRawDisplayStrings(element, opts)) {
    // Control labels are rejected as whole normalized tokens. Substring
    // matching would erase real names such as Michael and Micah.
    if (isTeamsDisplayNameCandidate(raw, opts?.nameContext)) return raw;
  }
  return '';
}

/** Every string the tile offers as its name, in resolution order, before any guard: the stream
 *  wrapper's data-tid, the name selectors, title and aria-label, then (if asked) the leaves. */
function teamsRawDisplayStrings(
  element: HTMLElement,
  opts?: { structuralFallback?: boolean },
): string[] {
  const raw: string[] = [];
  const push = (value: string | null | undefined): void => {
    const text = (value || '').trim();
    if (text) raw.push(text);
  };
  // Primary: Teams' stable `data-tid`-on-`[data-stream-type]` name (survives Fluent
  // class-hash churn). The hashed-class selectors below are legacy fallbacks that rot.
  push(rawTeamsNameFromStream(element));
  for (const selector of teamsNameSelectors) {
    const nameElement = element.querySelector(selector) as HTMLElement | null;
    if (!nameElement) continue;
    push(nameElement.textContent ||
      (nameElement as any).innerText ||
      nameElement.getAttribute('title') ||
      nameElement.getAttribute('aria-label'));
  }
  const ariaLabel = element.getAttribute('aria-label');
  if (ariaLabel && ariaLabel.includes('name')) {
    const m = ariaLabel.match(/name[:\s]+([^,]+)/i);
    if (m && m[1]) push(m[1]);
  }
  if (opts?.structuralFallback === false) return raw;
  for (const text of teamsLeafTexts(element)) push(text);
  return raw;
}

/**
 * Is this tile the local participant?
 *
 * Asked of the raw strings, not the resolved name: the bot's generated name is exactly what the
 * guard refuses, and resolving first would count the bot's tile as an unnamed participant.
 */
export function isSelfParticipantSurface(
  element: HTMLElement,
  selfName: string | undefined,
  opts?: { structuralFallback?: boolean },
): boolean {
  if (!selfName) return false;
  for (const raw of teamsRawDisplayStrings(element, opts)) {
    if (isSelfDisplayName(raw, selfName)) return true;
  }
  return false;
}

/**
 * The first text-only leaf under `element` that the name guard accepts, or ''.
 *
 * Teams may render the name in an element whose only attribute is a hashed class that changes per
 * release, so the durable key is the structure (a leaf holding text), never the class.
 */
export function plausibleNameFromLeaves(element: HTMLElement, ctx?: TeamsNameCandidateContext): string {
  for (const text of teamsLeafTexts(element)) {
    if (isTeamsDisplayNameCandidate(text, ctx)) return text;
  }
  return '';   // name not resolvable yet — emit NO hint rather than a meaningless GUID
}

/** Text of each element that has no element children and contains a letter. */
function teamsLeafTexts(element: HTMLElement): string[] {
  const out: string[] = [];
  const leaves = element.querySelectorAll('*');
  for (let i = 0; i < leaves.length; i++) {
    const leaf = leaves[i] as HTMLElement;
    // Leaf test tolerates both shapes our fixtures use: the DOM's `childElementCount`
    // and a plain `children` array.
    const childCount = typeof (leaf as any).childElementCount === 'number'
      ? (leaf as any).childElementCount
      : ((leaf as any).children?.length ?? 0);
    if (childCount !== 0) continue;
    const text = (leaf.textContent || '').trim();
    if (text && text.toLocaleLowerCase() !== text.toLocaleUpperCase()) out.push(text);
  }
  return out;
}
