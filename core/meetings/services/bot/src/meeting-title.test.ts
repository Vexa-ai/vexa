/**
 * meeting-title — extraction & sanitization of real meeting titles from Teams, Google Meet,
 * Zoom, and Jitsi pages so ad-hoc joins show the actual title instead of "Call with Vexa".
 *
 * Run: tsx src/meeting-title.test.ts
 */
import type { Page } from '@vexa/remote-browser';
import { cleanMeetingTitle, extractMeetingTitle } from './meeting-title.js';

let passed = 0, failed = 0;
const check = (name: string, cond: boolean, detail?: unknown) => {
  if (cond) { console.log(`  \x1b[32mPASS\x1b[0m  ${name}`); passed++; }
  else { console.log(`  \x1b[31mFAIL\x1b[0m  ${name}${detail !== undefined ? ` (got: ${JSON.stringify(detail)})` : ''}`); failed++; }
};

console.log('\n=== meeting-title: cleanMeetingTitle ===');

// Teams
check('teams: strips "| Microsoft Teams" suffix',
  cleanMeetingTitle('Q3 Architecture Review | Microsoft Teams', 'teams') === 'Q3 Architecture Review');
check('teams: strips unread badge + "Chat |" prefix + suffix',
  cleanMeetingTitle('(2) Chat | Sprint Planning | Microsoft Teams (work or school)', 'teams') === 'Sprint Planning');
check('teams: rejects generic "Microsoft Teams"',
  cleanMeetingTitle('Microsoft Teams', 'teams') === undefined);
check('teams: rejects "Join conversation | Microsoft Teams"',
  cleanMeetingTitle('Join conversation | Microsoft Teams', 'teams') === undefined);
check('teams: rejects "Microsoft Teams meeting"',
  cleanMeetingTitle('Microsoft Teams meeting', 'teams') === undefined);

// Google Meet
check('gmeet: strips "Meet – " prefix',
  cleanMeetingTitle('Meet – Design Sync', 'google_meet') === 'Design Sync');
check('gmeet: rejects raw meet code',
  cleanMeetingTitle('Meet – abc-defg-hij', 'google_meet') === undefined);
check('gmeet: rejects bare "Google Meet"',
  cleanMeetingTitle('Google Meet', 'google_meet') === undefined);

// Zoom
check('zoom: strips "- Zoom" suffix',
  cleanMeetingTitle('Customer Onboarding - Zoom', 'zoom') === 'Customer Onboarding');
check('zoom: rejects "Zoom Meeting" placeholder',
  cleanMeetingTitle('Zoom Meeting', 'zoom') === undefined);
check('zoom: rejects raw numeric meeting id',
  cleanMeetingTitle('88410021706 - Zoom', 'zoom') === undefined);

// Jitsi
check('jitsi: strips "| Jitsi Meet" suffix',
  cleanMeetingTitle('All Hands | Jitsi Meet', 'jitsi') === 'All Hands');
check('jitsi: rejects bare "Jitsi Meet"',
  cleanMeetingTitle('Jitsi Meet', 'jitsi') === undefined);

// General
check('rejects raw URLs',
  cleanMeetingTitle('https://teams.microsoft.com/meet/123', 'teams') === undefined);
check('caps length at 200 chars',
  cleanMeetingTitle('A'.repeat(250), 'teams')?.length === 200);

console.log('\n=== meeting-title: extractMeetingTitle ===');

async function main() {
  const fakePage = (candidates: string[]) => ({
    evaluate: async () => candidates,
  }) as unknown as Page;

  const fromDom = await extractMeetingTitle(fakePage(['Meeting title: Weekly Sync', 'Microsoft Teams']), 'teams');
  check('extractMeetingTitle prefers first valid candidate and strips aria prefix', fromDom === 'Weekly Sync', fromDom);

  const fallbackDoc = await extractMeetingTitle(fakePage(['Microsoft Teams', 'Quarterly Roadmap | Microsoft Teams']), 'teams');
  check('extractMeetingTitle skips placeholder and uses document.title', fallbackDoc === 'Quarterly Roadmap', fallbackDoc);

  const none = await extractMeetingTitle(fakePage(['Microsoft Teams', 'Join conversation | Microsoft Teams']), 'teams');
  check('extractMeetingTitle returns undefined when only placeholders exist', none === undefined, none);

  const throwingPage = {
    evaluate: async () => { throw new Error('page crashed'); },
  } as unknown as Page;
  const safe = await extractMeetingTitle(throwingPage, 'teams');
  check('extractMeetingTitle never throws on evaluate error', safe === undefined, safe);

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main();
