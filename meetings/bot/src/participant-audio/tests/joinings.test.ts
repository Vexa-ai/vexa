/** The pause when somebody joins, with the waiting times the bot runs with, on a clock the test moves. */
import { mock } from 'node:test';
import { Joinings } from '../joinings.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
mock.timers.enable({ apis: ['setInterval', 'setTimeout', 'Date'] });
const settle = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
/** Moves the clock. */
async function pass(ms: number): Promise<void> {
  for (let left = ms; left > 0; left -= 250) { mock.timers.tick(Math.min(250, left)); await settle(); }
}

/** A call whose first notice stands, with one person in it. Posting a notice takes two seconds. */
async function call(landed: () => boolean = () => true) {
  const notices: number[] = [], states: Array<[number, string | null]> = [];
  let readable = true, arrivals = 1;
  const start = Date.now();
  const at = () => Date.now() - start;
  const j: Joinings = new Joinings(async () => {
    await new Promise((r) => setTimeout(r, 2_000));
    notices.push(at());
    return landed();
  }, () => readable, () => states.push([at(), j.off]));
  j.saw({ arrivals, readable: true });
  j.firstNoticeBegins();
  j.firstNoticeStands();
  await settle();
  return {
    j, notices, states, at,
    chat: (is: boolean) => { readable = is; },
    join: () => j.saw({ arrivals: ++arrivals, readable: true }),
    blind: () => j.saw({ arrivals, readable: false }),
    /** For how long no sound went out until now. */
    silentMs() {
      let sum = 0, since: number | undefined;
      for (const [t, off] of states) { if (off && since === undefined) since = t; if (!off && since !== undefined) { sum += t - since; since = undefined; } }
      return sum + (since === undefined ? 0 : at() - since);
    },
  };
}

{
  const c = await call();
  check('the first notice told whoever was there', c.j.off === null);
  await pass(300_000);
  c.states.length = 0;
  c.join();
  check('somebody joins: no sound from that moment', c.j.off === 'somebody_joined');
  await pass(30_000);
  check('one notice, and the sound is back', c.notices.length === 1 && c.j.off === null, c.notices);
  check(`one person joining costs at most 11 s of sound (${c.silentMs() / 1000} s)`, c.silentMs() <= 11_000, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(5_000);
  c.join();
  await pass(12_000);
  check('somebody joins right after the first notice: they do not wait for a minute to be over', c.notices.length === 1 && c.j.off === null, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  const from = c.at();
  c.states.length = 0;
  for (let n = 0; n < 20; n++) { c.join(); await pass(6_000); }
  await pass(60_000);
  check(`twenty people within two minutes: at most two notices (${c.notices.length})`, c.notices.length <= 2, c.notices.map((t) => t - from));
  check(`and the sound comes back within 15 s after the last (${c.silentMs() / 1000} s without sound in all)`,
    c.j.off === null && c.states.at(-1)![0] - from <= 19 * 6_000 + 15_000, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  for (let n = 0; n < 40; n++) { c.join(); await pass(15_000); }
  check(`somebody every 15 s for ten minutes: no more than one notice a minute (${c.notices.length})`,
    c.notices.every((t, i) => i === 0 || t - c.notices[i - 1]! >= 58_000), c.notices);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  c.join();
  await pass(9_000);
  c.join();
  await pass(2_000);
  check('somebody joins while the notice is on its way: it did not tell them, and the sound waits on',
    c.notices.length === 1 && c.j.off === 'somebody_joined', c.states);
  await pass(90_000);
  check('they get one of their own', c.notices.length === 2 && c.j.off === null, c.notices);
  c.j.end();
}
{
  const c = await call(() => false);
  await pass(300_000);
  c.join();
  await pass(600_000);
  check('a notice that never shows in the chat: three tries, then no sound for the rest of the meeting, and why',
    c.notices.length === 3 && c.j.off === 'notice_not_posted', { n: c.notices, off: c.j.off });
  c.join();
  await pass(120_000);
  check('and no further tries', c.notices.length === 3 && c.j.off === 'notice_not_posted', c.notices);
  c.j.end();
}
{
  let lands = false;
  const c = await call(() => lands);
  await pass(300_000);
  c.join();
  await pass(11_000);
  lands = true;
  await pass(30_000);
  check('a second try that shows brings the sound back', c.notices.length === 2 && c.j.off === null, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  c.blind();
  check('the bot cannot see whether somebody joins: no sound, and why', c.j.off === 'joinings_unseen');
  await pass(60_000);
  check('nothing is posted while it cannot tell who that would reach', c.notices.length === 0 && c.j.off === 'joinings_unseen');
  c.join();
  await pass(30_000);
  check('it sees again: a notice first, then the sound', c.notices.length === 1 && c.j.off === null, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  c.chat(false);
  c.join();
  await pass(60_000);
  check('the notice waits while the chat cannot be read', c.notices.length === 0 && c.j.off === 'somebody_joined');
  c.chat(true);
  await pass(5_000);
  check('and goes out when it can', c.notices.length === 1 && c.j.off === null, c.states);
  c.j.end();
}
{
  const c = await call();
  await pass(300_000);
  for (let n = 0; n < 3; n++) c.join();
  await pass(30_000);
  c.j.saw({ arrivals: 1, readable: true });
  check('the page counts from the start again: somebody may have come, so no sound', c.j.off === 'somebody_joined', c.states);
  c.j.end();
}
{
  const posted: number[] = [];
  const j: Joinings = new Joinings(async () => { posted.push(1); return true; }, () => true, () => {});
  j.firstNoticeBegins();
  j.saw({ arrivals: 1, readable: true });
  j.firstNoticeStands();
  check('the page could not say who was there when the first notice was posted: nobody counts as told', j.off === 'somebody_joined');
  await pass(9_000);
  check('and it is posted once more', posted.length === 1 && j.off === null, posted);
  j.end();
}
process.exit(failed ? 1 : 0);
