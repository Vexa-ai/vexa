/**
 * Whether somebody joined the Google Meet call since the last look. It counts joinings and names nobody.
 *
 * Meet shows tiles for only some of the people in a larger call, so the call's own head count, always on screen, is the
 * main sign. Two others are quicker or see what the count hides: a tile with a new id, and Meet's spoken announcement of
 * a joining. One joining may be counted more than once; none that any of the three shows is missed. Somebody who leaves
 * and comes back has a new id and is counted again.
 */
export interface GmeetPeopleState {
  /** How many times a joining was seen, or could have happened unseen. Only that it grew means something. */
  arrivals: number;
  /** Whether the head count can be read, and so a joining be seen. */
  readable: boolean;
}

export interface GmeetPeopleOptions {
  onChange: (state: GmeetPeopleState) => void;
  log?: (msg: string) => void;
  pollMs?: number;
  /** How long the head count may be gone, as while the page redraws, before joinings count as unseen. */
  unreadableMs?: number;
}

/** The avatar stack in the People button. The count stands beside it. */
const AVATARS = '[data-avatar-count]';
const PEOPLE_BUTTON = '[role="button"][aria-haspopup="dialog"], button[aria-haspopup="dialog"]';
/** Where Meet writes what a screen reader says: "Anna joined", "Anna and 2 others joined". The bot's page is in English. */
const ANNOUNCEMENTS = 'body > [aria-live="polite"]';
const JOINED = /\bjoined\b/i;

/** How many people the call says are in it, the bot included; null when it cannot be read. */
export function gmeetHeadCount(): number | null {
  for (const avatars of Array.from(document.querySelectorAll(AVATARS))) {
    const button = avatars.closest(PEOPLE_BUTTON);
    if (!button) continue;
    for (const el of Array.from(button.querySelectorAll('div, span'))) {
      const text = el.children.length ? '' : (el.textContent ?? '').trim();
      if (/^\d+$/.test(text) && !avatars.contains(el)) return Number(text);
    }
  }
  return null;
}

export function createGmeetPeople(opts: GmeetPeopleOptions): { destroy(): void } {
  const unreadableMs = opts.unreadableMs ?? 2_000;
  const ids = new Set<string>();
  let arrivals = 0;
  let readable = false;
  let count = 0;
  /** Whether the last look showed a tile of everybody, so that a new tile is a new person. */
  let everybodyShown = false;
  let goneSince: number | undefined;
  let announced = '';

  const look = (): void => {
    const before = `${arrivals} ${readable}`;
    const now = Date.now();
    const counted = gmeetHeadCount();
    const tiles = new Set(Array.from(document.querySelectorAll('[data-participant-id]'), (t) => t.getAttribute('data-participant-id') || ''));
    tiles.delete('');
    const fresh = Array.from(tiles).filter((id) => !ids.has(id));
    for (const id of fresh) ids.add(id);
    const said = Array.from(document.querySelectorAll(ANNOUNCEMENTS), (e) => (e.textContent ?? '').trim()).filter((t) => JOINED.test(t)).join('\n');

    if (counted === null) {
      goneSince ??= now;
      if (now - goneSince >= unreadableMs) readable = false;
    } else {
      goneSince = undefined;
      // Whoever came while the count could not be read was not seen.
      if (!readable) arrivals++;
      else if (counted > count) arrivals++;
      readable = true;
      count = counted;
    }
    if (readable && ((fresh.length && everybodyShown) || (said && said !== announced))) arrivals++;
    announced = said;
    everybodyShown = tiles.size >= count;

    if (`${arrivals} ${readable}` === before) return;
    opts.log?.(readable ? `people: ${count} in the call, ${tiles.size} shown, joinings seen: ${arrivals}` : 'people: the head count cannot be read');
    try { opts.onChange({ arrivals, readable }); } catch { /* never break capture */ }
  };

  /** A page that cannot be looked at shows no joining. */
  const lookSafely = (): void => {
    try { look(); } catch (e) {
      if (!readable) return;
      readable = false;
      opts.log?.(`people: the page cannot be looked at: ${String(e)}`);
      try { opts.onChange({ arrivals, readable }); } catch { /* never break capture */ }
    }
  };
  lookSafely();
  const timer = setInterval(lookSafely, opts.pollMs ?? 250);
  return { destroy() { clearInterval(timer); } };
}
