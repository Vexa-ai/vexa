/**
 * browser — a launch whose page setup fails after Chromium started closes that Chromium: the caller
 * never receives the context, so nobody else could. Chromium's launch is replaced by a stand-in
 * context whose setup steps reject. Run: npx tsx src/tests/launch-setup-failure.test.ts
 */
import { chromium } from 'playwright-extra';
import { launchPersistentBrowser } from '../browser';

const fails: string[] = [];
const check = (cond: boolean, msg: string) => { if (!cond) fails.push(msg); };

let closed = 0;
const standIn = {
  addInitScript: async () => { throw new Error('init script refused'); },
  pages: () => [],
  newPage: async () => { throw new Error('new page refused'); },
  close: async () => { closed++; },
};
(chromium as any).launchPersistentContext = async () => standIn;

async function main(): Promise<void> {
  for (const hide of ['1', '0']) {
    process.env.BOT_HIDE_AUTOMATION = hide;
    closed = 0;
    let threw = false;
    try {
      await launchPersistentBrowser({ dataDir: '/nonexistent-profile', args: ['--no-sandbox'], headless: true });
    } catch {
      threw = true;
    }
    const step = hide === '1' ? 'the init script' : 'the blank page';
    check(threw, `${step} failing fails the launch`);
    check(closed === 1, `${step} failing closes the started browser once (closed ${closed})`);
  }
  if (fails.length) { console.error('FAIL\n  ' + fails.join('\n  ')); process.exit(1); }
  console.log('ok — a launch whose page setup fails closes the browser it started');
}
void main();
