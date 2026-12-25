/** Deterministic proof for chat consent: the notice on admission and the chat stop (chat-consent.ts). */
import { createChatConsent, matchStopWord, normalizeChatLine, CHAT_STOP_REASON_PREFIX } from '../chat-consent.js';
import type { ChatSendResult } from '../ports.js';

let failed = 0;
const check = (name: string, condition: boolean, detail = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${detail}`}`);
  if (!condition) failed++;
};
const quiet = (): void => { /* no log */ };
const noSleep = async (): Promise<void> => { /* no wait */ };

async function main(): Promise<void> {
  console.log('chat-consent');

  check('normalize: case, punctuation and space', normalizeChatLine('  STOP!! ') === 'stop');
  check('normalize: Swedish letters kept', normalizeChatLine('Sluta spela in.') === 'sluta spela in');
  const words = ['stop', 'sluta', 'stop recording', 'sluta spela in', 'inga anteckningar'];
  check('match: a whole line', matchStopWord('Stop.', words) === 'stop');
  check('match: a phrase', matchStopWord('Sluta  spela in!', words) === 'sluta spela in');
  check('match: Swedish å/ä/ö phrase', matchStopWord('Inga anteckningar', words) === 'inga anteckningar');
  check('no match: a line that only contains the word', matchStopWord("don't stop now", words) === undefined);
  check('no match: no stop words', matchStopWord('stop', undefined) === undefined && matchStopWord('stop', []) === undefined);
  check('no match: empty or punctuation-only line', matchStopWord('', words) === undefined && matchStopWord('!!!', words) === undefined);

  // The notice goes out once, on the first successful send.
  {
    const sent: string[] = [];
    const c = createChatConsent({ notice: "Anna's notes is taking notes. Write stop to end it.", send: async (t) => { sent.push(t); return { sent: true, via: 'fake' }; }, stop: quiet, log: quiet, sleep: noSleep });
    check('announce: posted', await c.announce() === true);
    check('announce: idempotent', await c.announce() === true && sent.length === 1, `sent ${sent.length}`);
    check('announce: the exact notice', sent[0] === "Anna's notes is taking notes. Write stop to end it.");
  }
  // A panel that is not ready yet: retried, then posted.
  {
    let n = 0;
    const results: ChatSendResult[] = [{ sent: false, reason: 'no_composer' }, { sent: true, via: 'fake' }];
    const c = createChatConsent({ notice: 'hi', send: async () => results[n++], stop: quiet, log: quiet, sleep: noSleep, attempts: 3 });
    check('announce: retried after no_composer', await c.announce() === true && n === 2, `tries ${n}`);
  }
  // Every try fails: false after the bound, never a throw.
  {
    let n = 0;
    const c = createChatConsent({ notice: 'hi', send: async () => { n++; throw new Error('page gone'); }, stop: quiet, log: quiet, sleep: noSleep, attempts: 3 });
    check('announce: gives up after the bound, never throws', await c.announce() === false && n === 3, `tries ${n}`);
  }
  // A platform with no chat sender: one try, no retries.
  {
    let n = 0;
    const c = createChatConsent({ notice: 'hi', send: async () => { n++; return { sent: false, reason: 'unsupported_platform' }; }, stop: quiet, log: quiet, sleep: noSleep });
    check('announce: unsupported platform is not retried', await c.announce() === false && n === 1, `tries ${n}`);
  }
  // No notice configured: nothing is sent.
  {
    let n = 0;
    const c = createChatConsent({ notice: '  ', send: async () => { n++; return { sent: true, via: 'fake' }; }, stop: quiet, log: quiet, sleep: noSleep });
    check('announce: a blank notice sends nothing', await c.announce() === false && n === 0);
  }
  // The stop: once, with the word, and only for a whole stop line.
  {
    const stops: string[] = [];
    const c = createChatConsent({ stopWords: words, send: async () => ({ sent: true, via: 'fake' }), stop: (w) => stops.push(w), log: quiet });
    c.onChat('Erik', 'please do not stop');
    check('stop: an ordinary line does not stop', stops.length === 0 && c.stoppedBy === undefined);
    c.onChat('Erik', 'SLUTA!');
    check('stop: a stop line stops, with its word', stops.length === 1 && stops[0] === 'sluta' && c.stoppedBy === 'sluta', JSON.stringify(stops));
    c.onChat('Maria', 'stop');
    check('stop: called at most once', stops.length === 1);
  }
  // After a stop the notice is not posted any more.
  {
    let n = 0;
    const c = createChatConsent({ notice: 'hi', stopWords: ['stop'], send: async () => { n++; return { sent: false, reason: 'no_composer' }; }, stop: quiet, log: quiet, sleep: async () => { c.onChat('x', 'stop'); } });
    check('announce: stops retrying once the meeting was stopped', await c.announce() === false && n === 1, `tries ${n}`);
  }
  // No stop words: chat never stops the bot.
  {
    const stops: string[] = [];
    const c = createChatConsent({ send: async () => ({ sent: true, via: 'fake' }), stop: (w) => stops.push(w), log: quiet });
    c.onChat('Erik', 'stop');
    check('stop: off without stop words', stops.length === 0);
  }
  // A stop function that throws does not throw out of onChat.
  {
    const c = createChatConsent({ stopWords: ['stop'], send: async () => ({ sent: true, via: 'fake' }), stop: () => { throw new Error('boom'); }, log: quiet });
    let threw = false; try { c.onChat('Erik', 'stop'); } catch { threw = true; }
    check('stop: a throwing stop is contained', !threw && c.stoppedBy === 'stop');
  }
  // A notice that went out but was not seen stays not seen, however often it is asked.
  {
    let n = 0;
    const c = createChatConsent({ notice: 'hi', send: async () => { n++; return { sent: true, via: 'fake', unseen: true }; }, stop: () => {}, log: quiet, sleep: noSleep });
    const first = await c.announce(), second = await c.announce();
    check('announce: a notice not seen answers false again, and is not sent again', first === false && second === false && n === 1, `${first} ${second} sent ${n}`);
  }
  check('the reason prefix', CHAT_STOP_REASON_PREFIX === 'chat_stop:');

  if (failed) { console.log(`\n${failed} chat-consent check(s) failed`); process.exit(1); }
  console.log('\nchat-consent: all checks passed');
}
void main();
