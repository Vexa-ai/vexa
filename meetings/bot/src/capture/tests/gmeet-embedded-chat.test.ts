/**
 * Google Meet's embedded Google Chat (continuous chat): the bot reads and writes it in its cross-origin frame.
 * The page and the frame are fakes: the frame answers with the lines it holds, and its send button adds the bot's line.
 */
process.env.VEXA_GMEET_EMBEDDED_CHAT_POLL_MS = '20';
process.env.VEXA_GMEET_EMBEDDED_CHAT_SETTLE_MS = '200';
const { startEmbeddedChatReader, sendEmbeddedChat, embeddedChatReading, usesEmbeddedChat } = await import('../gmeet-embedded-chat.js');
const { createChatSender } = await import('../chat-send.js');

let failed = 0;
const check = (name: string, ok: boolean): void => { console.log(`  ${ok ? '✅' : '❌'} ${name}`); if (!ok) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface Line { id: string; user: string; sender: string; text: string }
const BOT = 'u-bot', PERSON = 'u-person';

const BEFORE: Line[] = [
  { id: 'm1', user: PERSON, sender: 'Ana', text: 'written before the bot came' },
  { id: 'm2', user: PERSON, sender: '', text: 'also before' },
];

/** A Meet page with or without the chat frame. `shows` is how the chat draws a sent text; `slowMs` holds the composer up;
 *  `stood` is what the list shows at first; `onSend` stands in for what the chat does with a sent text. */
function fakePage(withFrame: boolean, { shows = (t: string) => t, slowMs = 0, stood = BEFORE, readable = true, onSend = null as null | ((lines: Line[]) => void) } = {}) {
  const lines: Line[] = stood.map((l) => ({ ...l }));
  const panel = { shown: true };
  let typed = '';
  let n = 0;
  const locator = (sel: string) => ({
    first: () => ({
      isVisible: async () => panel.shown,
      isEnabled: async () => sel.includes('GBTyxb'),
      click: async () => {
        if (!sel.includes('GBTyxb')) { if (slowMs) await sleep(slowMs); return; }
        if (typed && onSend) { onSend(lines); typed = ''; }
        if (typed) { lines.push({ id: `b${++n}`, user: BOT, sender: '', text: shows(typed) }); typed = ''; }
      },
      fill: async (t: string) => { typed = t; },
      innerText: async () => typed,
      press: async () => { /* the button is used */ },
    }),
  });
  const frame = { url: () => 'https://chat.google.com/u/0/embed/space/AAA?shell=12', evaluate: async () => { if (!readable) throw new Error('not loaded'); return lines.filter((l) => l.text).map((l) => ({ ...l })); }, locator };
  const main = { url: () => 'https://meet.google.com/abc-defg-hij' };
  const page: any = {
    frames: () => (withFrame ? [main, frame] : [main]),
    evaluate: async () => true,   // the chat toggle says the panel is open
    locator,
  };
  return { page, lines, panel };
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
  await sleep(400);   // the list must look the same for a moment before the first look counts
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
async function reading(page: any): Promise<{ got: Array<[string, string]>; unkept: string[]; stop: () => void }> {
  const got: Array<[string, string]> = [];
  const unkept: string[] = [];   // heard, but not kept
  const stop = startEmbeddedChatReader(page, { onLine: (s, t, f) => { if (f?.unkept) unkept.push(t); else got.push([s, t]); } }, async () => {});
  await sleep(400);
  return { got, unkept, stop };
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

const NOTICE = 'This call is recorded. Write stop to end it.';
const OLD: Line[] = [
  { id: 'o1', user: BOT, sender: 'Pi', text: NOTICE },
  { id: 'o2', user: PERSON, sender: 'Ana', text: 'stop' },
];

// An earlier meeting's conversation that loads late is old, however long the list stood empty.
{
  const { page, lines, panel } = fakePage(true, { stood: [] });
  const { got, unkept, stop } = await reading(page);
  await sleep(900);
  check('an empty list is not a chat that is read', embeddedChatReading(page) === false);
  lines.push(...OLD);
  await sleep(400);
  check('lines that load late are not handed on', got.length === 0 && unkept.length === 0);
  check('it is read once lines stand in it', embeddedChatReading(page) === true);
  lines.unshift({ id: 'o0', user: PERSON, sender: 'Ana', text: 'stop' });
  await sleep(100);
  check('an older line that loads above is not handed on', got.length === 0);
  lines.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'new' });
  await sleep(100);
  check('a new line below them is', got.map((x) => x[1]).join() === 'new');
  lines.splice(0, lines.length, { id: 'oo', user: PERSON, sender: 'Ana', text: 'stop' });
  await sleep(100);
  check('a list with no line that was read hands nothing on', got.length === 1 && unkept.length === 0);
  check('nor is it read until a first look is taken again', embeddedChatReading(page) === false);
  await sleep(300);
  check('then it is read', embeddedChatReading(page) === true);
  lines.push({ id: 'n2', user: PERSON, sender: 'Ana', text: 'again' });
  await sleep(100);
  check('and a new line in it is heard', got.map((x) => x[1]).join() === 'new,again');
  panel.shown = false;
  await sleep(100);
  check('without a composer on screen the chat is not read', embeddedChatReading(page) === false);
  panel.shown = true;
  lines.length = 0;
  await sleep(100);
  check('a list that emptied is not read', embeddedChatReading(page) === false);
  stop();
}

// A chat that is really empty: the bot's own first line parts old from new.
{
  const { page, lines } = fakePage(true, { stood: [] });
  const { got, stop } = await reading(page);
  const sent = await sendEmbeddedChat(page, NOTICE, 1000);
  lines.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'stop' });
  await sleep(100);
  check('the first line of an empty chat is sent', sent?.sent === true);
  check('an answer right below it is heard', got.map((x) => x[1]).join() === 'stop');
  check('and the chat is read', embeddedChatReading(page) === true);
  stop();
}

// A chat that is really empty, and the bot writes nothing: what people write there first is heard, and not kept.
{
  const { page, lines } = fakePage(true, { stood: [] });
  const { got, unkept, stop } = await reading(page);
  await sleep(700);
  lines.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'stop' });
  await sleep(100);
  lines.push({ id: 'n2', user: PERSON, sender: 'Ana', text: 'please' });
  await sleep(400);
  check('the first lines of an empty chat are heard and not kept', unkept.join() === 'stop,please' && got.length === 0);
  lines.push({ id: 'n3', user: PERSON, sender: 'Ana', text: 'thanks' });
  await sleep(100);
  check('the next one is kept', got.map((x) => x[1]).join() === 'thanks' && unkept.length === 2);
  stop();
}

// Somebody's first line and the bot's own show in one look: the line is sent, and what stood above it is heard.
{
  const { page } = fakePage(true, { stood: [], onSend: (l) => { l.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'stop' }, { id: 'b1', user: BOT, sender: '', text: NOTICE }); } });
  const { got, unkept, stop } = await reading(page);
  const sent = await sendEmbeddedChat(page, NOTICE, 1000);
  await sleep(400);
  check('a line that shows together with somebody else\'s first one is sent', sent?.sent === true);
  check('and that first one is heard', unkept.join() === 'stop' && got.length === 0);
  stop();
}

// The history shows only together with the line that was sent: old and new are told apart by that line.
{
  const { page, lines } = fakePage(true, { stood: [], onSend: (l) => { l.push(...OLD, { id: 'b1', user: BOT, sender: '', text: NOTICE }); } });
  const { got, unkept, stop } = await reading(page);
  const sent = await sendEmbeddedChat(page, NOTICE, 1000);
  await sleep(400);
  check('the line below a history that loads with it is sent', sent?.sent === true);
  check('the history above it is not handed on', got.length === 0 && unkept.length === 0);
  lines.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'stop' });
  await sleep(100);
  check('an answer below it is', got.map((x) => x[1]).join() === 'stop');
  stop();
}

// Somebody else writes first in an empty chat while the bot sends: its own line below still counts.
{
  const { page } = fakePage(true, { stood: [], onSend: (l) => {
    l.push({ id: 'n1', user: PERSON, sender: 'Ana', text: 'hi' });
    setTimeout(() => l.push({ id: 'b1', user: BOT, sender: '', text: NOTICE }), 500);
  } });
  check('a line below somebody else\'s first one is sent', (await sendEmbeddedChat(page, NOTICE, 1500))?.sent === true);
}

// The same words from an earlier meeting never count as the line that was just sent.
{
  const late = fakePage(true, { stood: [], onSend: (l) => { l.push({ id: 'o9', user: PERSON, sender: 'Ana', text: 'bye' }, ...OLD); } });
  check('an old notice that loads after the send is not the new one', (await sendEmbeddedChat(late.page, NOTICE, 600))?.sent === false);
  const above = fakePage(true, { onSend: (l) => { l.unshift(...OLD); } });
  check('nor one that loads above the lines that stood there', (await sendEmbeddedChat(above.page, NOTICE, 600))?.sent === false);
  const slow = fakePage(true, { stood: [], onSend: () => {} });
  setTimeout(() => slow.lines.push(...OLD), 300);
  check('nor one that loads before the bot types', (await sendEmbeddedChat(slow.page, NOTICE, 600))?.sent === false);
  let pressed = 0;
  const blind = fakePage(true, { readable: false, onSend: () => { pressed++; } });
  const r = await sendEmbeddedChat(blind.page, NOTICE, 600);
  check('with a list that cannot be read nothing is sent', r?.sent === false && pressed === 0);
}

// A send that comes before the reader's first look stops the page-side reader too.
{
  const { page } = fakePage(true);
  let stops = 0, answers = false;
  const stop = startEmbeddedChatReader(page, {}, async () => { stops++; if (!answers) throw new Error('busy'); });
  const sending = sendEmbeddedChat(page, 'hello', 600);
  check('the send stops the page-side reader', stops === 1);
  answers = true;
  await sending;
  await sleep(100);
  check('a page that was busy is asked again, then no more', stops === 2);
  stop();
}

process.exit(failed ? 1 : 0);
