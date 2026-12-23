/**
 * The browser policy is in the bot's image: no command-line warning bar over the meeting page.
 *
 * Run: npx tsx src/tests/browser-policy.test.ts
 */
import { readFileSync } from 'node:fs';

const BOT = new URL('../../', import.meta.url);
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const policy = readFileSync(new URL('browser-policy.json', BOT), 'utf8');
check('the policy turns off the command-line warnings and sets nothing else',
  JSON.stringify(JSON.parse(policy)) === '{"CommandLineFlagSecurityWarningsEnabled":false}', policy);

const dockerfile = readFileSync(new URL('Dockerfile', BOT), 'utf8');
const lastStage = dockerfile.slice(dockerfile.lastIndexOf('\nFROM '));
check('the image keeps it where Chromium reads managed policies',
  lastStage.includes('\nCOPY meetings/bot/browser-policy.json /etc/chromium/policies/managed/vexa.json\n'));

if (failed) { console.error(`\n❌ browser policy: ${failed} check(s) FAILED.`); process.exit(1); }
