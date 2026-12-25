/** When sound may go out: a chat that stops answering counts as unread, and nothing is said after the end. */
import { Told } from '../told.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** A meeting whose page answers as the test says. */
function meeting(answer: () => Promise<boolean>) {
  const states: Array<string | null> = [];
  const told: Told = new Told(() => answer(), () => states.push(told.off), 10, 40);
  return { told, states };
}
{
  let answer = async () => true;
  const { told, states } = meeting(() => answer());
  check('nothing goes out before the notice', told.off === 'notice_pending');
  told.notice(true);
  await sleep(30);
  check('told and read: sound may go out, and it is said once', told.off === null && states.length === 1, states);
  answer = () => new Promise<boolean>(() => { /* the page hangs */ });
  await sleep(120);
  check('a page that does not answer is not reading', told.off === 'chat_unreadable' && states.length === 2, states);
  answer = async () => { throw new Error('the page is gone'); };
  await sleep(120);
  check('nor is one that fails', told.off === 'chat_unreadable' && states.length === 2, states);
  told.end();
  answer = async () => true;
  await sleep(60);
  check('after the end nothing changes', told.off === 'chat_unreadable' && states.length === 2, states);
}
{
  const { told, states } = meeting(async () => true);
  told.notice(false);
  told.notice(true);
  await sleep(30);
  check('a notice that could not be posted is final', told.off === 'notice_not_posted' && states.length === 1, states);
}
process.exit(failed ? 1 : 0);
