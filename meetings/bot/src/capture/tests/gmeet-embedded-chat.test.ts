/**
 * Google Meet's embedded Google Chat (continuous chat): the bot reads and writes it in its cross-origin frame.
 * The page and the frame are fakes: the frame answers with the lines it holds, and its send button adds the bot's line.
 */
process.env.VEXA_GMEET_EMBEDDED_CHAT_POLL_MS = '20';
const { startEmbeddedChatReader, sendEmbeddedChat, embeddedChatReading, usesEmbeddedChat } = await import('../gmeet-embedded-chat.js');
const { createChatSender } = await import('../chat-send.js');

let failed = 0;
const check = (name: string, ok: boolean): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface Line { id: string; user: string; sender: string; text: string }
const BOT = 'u-bot', PERSON = 'u-person';

/** A Meet page with or without the chat frame. `shows` is how the chat draws a sent text; `slowMs` holds the composer up. */
function fakePage(withFrame: boolean, { shows = (t: string) => t, slowMs = 0 } = {}) {
  const lines: Line[] = [
    { id: 'm1', user: PERSON, sender: 'Ana', text: 'written before the bot came' },
    { id: 'm2', user: PERSON, sender: '', text: 'also before' },
  ];
  let typed = '';
  let n = 0;
  const locator = (sel: string) => ({
    first: () => ({
      isVisible: async () => true,
      isEnabled: async () => sel.includes('GBTyxb'),
      click: async () => {
        if (!sel.includes('GBTyxb')) { if (slowMs) await sleep(slowMs); return; }
        if (typed) { lines.push({ id: `b${++n}`, user: BOT, sender: '', text: shows(typed) }); typed = ''; }
      },
      fill: async (t: string) => { typed = t; },
      press: async () => { /* the button is used */ },
    }),
  });
  const frame = { url: () => 'https://chat.google.com/u/0/embed/space/AAA?shell=12', evaluate: async () => lines.filter((l) => l.text).map((l) => ({ ...l })), locator };
  const main = { url: () => 'https://meet.google.com/abc-defg-hij' };
  const page: any = {
    frames: () => (withFrame ? [main, frame] : [main]),
    evaluate: async () => true,   // the chat toggle says the panel is open
    locator,
  };
  return { page, lines };
}

// Classic chat: nothing here takes over.
{
  const { page } = fakePage(false);
  check('without the frame the sender leaves the send to the page', await sendEmbeddedChat(page, 'hi', 200) === null);
  check('without the frame the reader does not answer', embeddedChatReading(page) === null);
  check('without the frame the meeting does not use it', usesEmbeddedChat(page) === false);
}

// Embedded chat: old lines stand, new lines from others are handed on once, the bot's own never.
{
  const { page, lines } = fakePage(true);
  const got: Array<[string, string]> = [];
  let firstLook = -1, pageReaderStopped = 0;
  const stop = startEmbeddedChatReader(page, {
    onLine: (s, t) => got.push([s, t]),
    onFirstLook: (n) => { firstLook = n; },
  }, async () => { pageReaderStopped++; });
  await sleep(2400);   // the list must look the same for a moment before the first look counts
  check('the first look counts the lines already there', firstLook === 2);
  check('the page-side reader is stopped once', pageReaderStopped === 1);
  check('the lines already there are not handed on', got.length === 0);
  check('the reader says it reads', embeddedChatReading(page) === true);

  lines.push({ id: 'm3', user: PERSON, sender: 'Ana', text: 'Pi, are you there?' });
  await sleep(100);
  check('a new line is handed on with its sender', got.length === 1 && got[0][0] === 'Ana' && got[0][1] === 'Pi, are you there?');

  const sent = await sendEmbeddedChat(page, 'Yes, I am here.', 1000);
  check('the bot line is sent and seen in the list', sent?.sent === true);
  await sleep(100);
  check('the bot line is not handed on', got.length === 1);

  lines.push({ id: 'm4', user: BOT, sender: '', text: 'another line of the bot' });
  lines.push({ id: 'm5', user: PERSON, sender: '', text: 'thanks' });
  await sleep(100);
  check('a line under the bot id is skipped, a person in a run keeps the name', got.length === 2 && got[1][0] === 'Ana' && got[1][1] === 'thanks');
  stop();
}

/** Starts a reader and waits until its first look is taken. */
async function reading(page: any): Promise<{ got: Array<[string, string]>; stop: () => void }> {
  const got: Array<[string, string]> = [];
  const stop = startEmbeddedChatReader(page, { onLine: (s, t) => got.push([s, t]) }, async () => {});
  await sleep(2400);
  return { got, stop };
}

// The chat draws the bot's words without their marks (*bold*): the line is still the bot's own.
{
  const { page, lines } = fakePage(true, { shows: (t) => t.replace(/[*_~`]/g, '') });
  const { got, stop } = await reading(page);
  const sent = await sendEmbeddedChat(page, 'I am *recording* this call', 600);
  await sleep(100);
  check('a line drawn without its marks counts as sent', sent?.sent === true);
  check('a line drawn without its marks is not handed on', got.length === 0);
  lines.push({ id: 'm3', user: PERSON, sender: 'Ana', text: 'I am recording this call' });
  await sleep(100);
  check('a person who writes the same words as the bot is heard', got.length === 1 && got[0][0] === 'Ana');
  stop();
}

// A line somebody else writes while the bot's own does not show is never taken for the bot's.
{
  const { page, lines } = fakePage(true, { shows: () => '' });
  const { got, stop } = await reading(page);
  const sending = sendEmbeddedChat(page, 'Yes, I am here.', 300);
  lines.push({ id: 'm3', user: PERSON, sender: 'Ana', text: 'hello' });
  const sent = await sending;
  lines.push({ id: 'm4', user: PERSON, sender: 'Ana', text: 'anybody?' });
  await sleep(100);
  check('a line that does not show is not sent', sent?.sent === false && sent.reason === 'not_landed');
  check('the person who wrote meanwhile is heard', got.map((x) => x[1]).join() === 'hello,anybody?');
  stop();
}

// A send given up while the composer was slow types and sends nothing later.
{
  const { page, lines } = fakePage(true, { slowMs: 200 });
  const { got, stop } = await reading(page);
  const before = lines.length;
  const sent = await createChatSender(page, { platform: 'google_meet' } as any, { landWaitMs: 50, lineLimitMs: 50 }).send('late line');
  await sleep(500);
  check('a slow send is given up', sent.sent === false && sent.reason === 'page_error');
  check('a send given up never goes out', lines.length === before);
  lines.push({ id: 'm3', user: PERSON, sender: 'Ana', text: 'late line' });
  await sleep(100);
  check('the same words from a person are heard after a send given up', got.length === 1);
  stop();
}

process.exit(failed ? 1 : 0);
