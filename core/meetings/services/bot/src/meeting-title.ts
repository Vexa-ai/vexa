/**
 * Extract the meeting's actual title from the live browser page (DOM selectors + document.title),
 * stripping platform chrome, notification badges, and generic placeholders.
 *
 * Pure sanitizer (`cleanMeetingTitle`) is separated from the Playwright reader (`extractMeetingTitle`)
 * so every platform's edge cases are unit-testable without a browser.
 */
import type { Page } from '@vexa/remote-browser';
import type { Platform as JoinPlatform } from '@vexa/join';

const MAX_TITLE_LEN = 200;

const GENERIC_PLACEHOLDERS = new Set([
  'meeting',
  'call',
  'untitled',
  'untitled meeting',
  'loading',
  'loading...',
  'sign in',
  'sign in to your account',
  'microsoft teams',
  'teams',
  'microsoft teams meeting',
  'join conversation',
  'meet',
  'calendar',
  'chat',
  'activity',
  'calls',
  'teams and channels',
  'google meet',
  'zoom',
  'zoom meeting',
  'zoom workplace',
  'join meeting',
  'launch meeting',
  'jitsi',
  'jitsi meet',
]);

const RAW_MEET_CODE = /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/i;
const RAW_NUMERIC_ID = /^\d{9,12}$/;
const RAW_URL = /^https?:\/\//i;

/** Sanitize a candidate title string for `platform`; returns `undefined` for chrome/placeholders/ids. */
export function cleanMeetingTitle(
  raw: string | null | undefined,
  platform: JoinPlatform,
): string | undefined {
  if (!raw) return undefined;
  let t = raw.replace(/\s+/g, ' ').trim();
  if (!t) return undefined;

  // Strip unread badge prefix e.g. "(1) Weekly Standup | Microsoft Teams"
  t = t.replace(/^\(\d+\)\s*/, '').trim();

  if (platform === 'teams') {
    // Teams web titles commonly look like:
    //   "Weekly Standup | Microsoft Teams"
    //   "Chat | Weekly Standup | Microsoft Teams"
    //   "Microsoft Teams - Weekly Standup"
    t = t.replace(/\s*[|\-–—]\s*Microsoft Teams(?:\s*\([^)]*\))?.*$/i, '').trim();
    t = t.replace(/^Microsoft Teams\s*[|\-–—:]\s*/i, '').trim();
    t = t.replace(/^(?:Chat|Calendar|Meet|Activity)\s*\|\s*/i, '').trim();
  } else if (platform === 'google_meet') {
    t = t.replace(/^(?:Google\s+)?Meet\s*[–—\-|:]\s*/i, '').trim();
    t = t.replace(/\s*[–—\-|]\s*Google\s+Meet.*$/i, '').trim();
    if (RAW_MEET_CODE.test(t)) return undefined;
  } else if (platform === 'zoom') {
    t = t.replace(/\s*[|\-–—]\s*Zoom(?:\s+Workplace)?.*$/i, '').trim();
    t = t.replace(/^Zoom(?:\s+Workplace)?\s*[|\-–—:]\s*/i, '').trim();
    if (RAW_NUMERIC_ID.test(t)) return undefined;
  } else if (platform === 'jitsi') {
    t = t.replace(/\s*[|\-–—]\s*Jitsi(?:\s+Meet)?.*$/i, '').trim();
    t = t.replace(/^Jitsi(?:\s+Meet)?\s*[|\-–—:]\s*/i, '').trim();
  }

  t = t.replace(/\s+/g, ' ').trim();
  if (!t || RAW_URL.test(t)) return undefined;
  if (GENERIC_PLACEHOLDERS.has(t.toLowerCase())) return undefined;
  return t.slice(0, MAX_TITLE_LEN);
}

interface TitleCandidateSpec {
  selectors: Array<{ css: string; attr?: string }>;
}

const PLATFORM_SELECTORS: Record<JoinPlatform, TitleCandidateSpec> = {
  teams: {
    selectors: [
      { css: '[data-tid="meeting-title"]' },
      { css: '[data-tid="call-title"]' },
      { css: '[data-tid="calling-meeting-title"]' },
      { css: '[data-tid="prejoin-meeting-title"]' },
      { css: '[data-tid="meeting-header-title"]' },
      { css: '[data-tid="call-header-title"]' },
      { css: '[aria-label^="Meeting title"]', attr: 'aria-label' },
    ],
  },
  google_meet: {
    selectors: [
      { css: '[data-meeting-title]', attr: 'data-meeting-title' },
      { css: '[data-meeting-title]' },
      { css: '[data-call-title]', attr: 'data-call-title' },
      { css: '[data-call-title]' },
    ],
  },
  zoom: {
    selectors: [
      { css: '.meeting-info-container__title' },
      { css: '[data-testid*="meeting-title"]' },
      { css: '[class*="meeting-title"]' },
    ],
  },
  jitsi: {
    selectors: [
      { css: '.subject-text' },
      { css: '[data-testid="meeting-subject"]' },
    ],
  },
};

/**
 * Best-effort extraction of the meeting's actual title from the live page.
 * Bounded by `timeoutMs` and never throws — a title-read fault must never disrupt joining or leaving.
 */
export async function extractMeetingTitle(
  page: Page,
  platform: JoinPlatform,
  timeoutMs = 2000,
): Promise<string | undefined> {
  const spec = PLATFORM_SELECTORS[platform];
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const candidates = await Promise.race<string[]>([
      page.evaluate((selectors: Array<{ css: string; attr?: string }>) => {
        const doc = (globalThis as {
          document?: {
            title?: string;
            querySelector: (s: string) => { getAttribute: (a: string) => string | null; textContent: string | null } | null;
          };
        }).document;
        if (!doc) return [];
        const out: string[] = [];
        for (const { css, attr } of selectors) {
          try {
            const el = doc.querySelector(css);
            if (!el) continue;
            const val = attr ? el.getAttribute(attr) : el.textContent;
            if (val && val.trim()) out.push(val.trim());
          } catch { /* ignore selector errors */ }
        }
        if (doc.title && doc.title.trim()) {
          out.push(doc.title.trim());
        }
        return out;
      }, spec.selectors),
      new Promise<string[]>((resolve) => {
        timer = setTimeout(() => resolve([]), timeoutMs);
      }),
    ]);

    for (const raw of candidates) {
      // Strip leading "Meeting title: " if it came from an aria-label
      const stripped = raw.replace(/^Meeting title\s*:\s*/i, '');
      const cleaned = cleanMeetingTitle(stripped, platform);
      if (cleaned) return cleaned;
    }
    return undefined;
  } catch {
    return undefined;
  } finally {
    if (timer) clearTimeout(timer);
  }
}
